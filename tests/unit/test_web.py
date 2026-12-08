import asyncio
import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from fakes import FakePihole, bl, dom, fake_factory, make_config
from fastapi.testclient import TestClient

from plumb.config import NotificationsConfig
from plumb.history import HistoryStore
from plumb.items import Item, Setting
from plumb.main import create_app
from plumb.notify import Notifier
from plumb.runner import Runner


def build(tmp_path, auth="none", replicas=("ph2", "ph3")):
    cfg = make_config(tmp_path, replicas=replicas, auth=auth)
    fakes = {n: FakePihole(n) for n in ("ph1", *replicas)}
    runner = Runner(
        cfg,
        HistoryStore(tmp_path / "h.db"),
        Notifier(NotificationsConfig(), None),
        fake_factory(fakes),
    )
    client = TestClient(create_app(cfg, runner=runner, start_scheduler=False))
    return client, runner, fakes


def csrf(client, path="/"):
    page = client.get(path).text
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def check(runner):
    asyncio.run(runner.check())


# -- auth --------------------------------------------------------------------------


def test_builtin_auth_flow(tmp_path):
    client, _, _ = build(tmp_path, auth="builtin")
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    r = client.get("/", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.status_code == 401 and r.headers["HX-Redirect"] == "/login"
    assert client.get("/login").status_code == 200
    assert client.post("/login", data={"password": "wrong"}).status_code == 401
    r = client.post("/login", data={"password": "admin"}, follow_redirects=False)
    assert r.status_code == 303
    assert client.get("/").status_code == 200
    assert client.get("/login", follow_redirects=False).status_code == 303


def test_wrong_password_shows_message(tmp_path):
    client, _, _ = build(tmp_path, auth="builtin")
    r = client.post("/login", data={"password": "nope"})
    assert "Wrong password" in r.text


def test_csrf_required_on_posts(tmp_path):
    client, _, _ = build(tmp_path, auth="builtin")
    client.post("/login", data={"password": "admin"})
    assert client.post("/check").status_code == 403
    token = csrf(client)
    assert client.post("/check", data={"csrf_token": token}).status_code == 200
    assert client.post("/check", headers={"X-CSRF-Token": token}).status_code == 200
    assert client.post("/check", headers={"X-CSRF-Token": "forged"}).status_code == 403


def test_no_auth_mode(tmp_path):
    client, _, _ = build(tmp_path)
    assert client.get("/").status_code == 200
    assert client.post("/check").status_code == 403
    assert client.get("/login", follow_redirects=False).status_code == 303


def test_healthz_and_static_need_no_auth(tmp_path):
    client, _, _ = build(tmp_path, auth="builtin")
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/static/style.css").status_code == 200


def test_logout_clears_session(tmp_path):
    client, _, _ = build(tmp_path, auth="builtin")
    client.post("/login", data={"password": "admin"})
    client.post("/logout", data={"csrf_token": csrf(client)})
    assert client.get("/", follow_redirects=False).status_code == 303


def test_session_cookie_is_strict_and_httponly(tmp_path):
    client, _, _ = build(tmp_path, auth="builtin")
    r = client.post("/login", data={"password": "admin"}, follow_redirects=False)
    cookie = r.headers["set-cookie"].lower()
    assert "plumb_session=" in cookie and "httponly" in cookie and "samesite=strict" in cookie


# -- dashboard and Drift view ----------------------------------------------------------


def test_dashboard_before_and_after_check(tmp_path):
    client, runner, fakes = build(tmp_path)
    assert "No Check has run yet" in client.get("/").text
    fakes["ph1"].put(bl("https://a.example/l.txt"))
    fakes["ph3"].put(bl("https://a.example/l.txt"))
    check(runner)
    page = client.get("/").text
    for name in ("ph1", "ph2", "ph3"):
        assert name in page
    assert "In step" in page and ">Drift<" in page and "1 / 2" in page


def test_check_now_returns_instances_fragment(tmp_path):
    client, _, _ = build(tmp_path)
    r = client.post(
        "/check",
        headers={"X-CSRF-Token": csrf(client), "HX-Request": "true", "HX-Target": "instances"},
    )
    assert r.status_code == 200 and r.text.lstrip().startswith('<div id="instances"')


def test_rail_shows_replica_status_and_check_refreshes_it(tmp_path):
    client, runner, fakes = build(tmp_path)
    rail = r'<span class="rail-name">{}</span>\s*<span class="badge badge-[\w-]+">([^<]+)<'
    assert re.search(rail.format("ph2"), client.get("/history").text).group(1) == "Not checked"
    fakes["ph2"].put(dom("x.com"))
    r = client.post(
        "/check",
        headers={"X-CSRF-Token": csrf(client), "HX-Request": "true", "HX-Target": "instances"},
    )
    assert 'id="rail-replicas-group" hx-swap-oob="true"' in r.text
    assert re.search(rail.format("ph2"), r.text).group(1) == "Drift"
    assert re.search(rail.format("ph3"), r.text).group(1) == "In step"


def test_drift_view_groups_and_marks_conflicts(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph2"].put(dom("x.com"), bl("https://a.example/l.txt"))
    fakes["ph3"].put(dom("x.com", comment="other"))
    check(runner)
    page = client.get("/replicas/ph2").text
    assert "Blocklists" in page and "Domain rules" in page
    assert "Conflict" in page and "revert only" in page
    assert 'data-conflict="1"' in page
    assert "Revert selected on ph2" in page and "Promote selected to ph1" in page
    assert "Extra" in page
    assert "data-revert='" in page and "data-promote='" in page


def test_write_plan_names_the_real_write(tmp_path):
    from plumb.diff import Drift, DriftKind
    from plumb.web.routes import write_plan

    extra = Drift(
        "ph2",
        Setting.BLOCKLISTS,
        ("https://a/l", "block"),
        DriftKind.EXTRA,
        None,
        bl("https://a/l"),
    )
    assert write_plan(extra, "revert", "ph1") == {
        "verb": "Delete",
        "item": "https://a/l · block",
        "rest": "from ph2",
    }
    assert write_plan(extra, "promote", "ph1")["verb"] == "Add"
    changed = Drift(
        "ph2",
        Setting.BLOCKLISTS,
        ("https://a/l", "block"),
        DriftKind.CHANGED,
        bl("https://a/l", "big"),
        bl("https://a/l", "", enabled=False),
    )
    assert write_plan(changed, "revert", "ph1")["rest"] == (
        "on ph2: enabled: disabled → enabled; comment: empty → big"
    )
    assert write_plan(changed, "promote", "ph1")["rest"] == (
        "on ph1: enabled: enabled → disabled; comment: big → empty"
    )


def test_results_and_undo_name_the_write(with_history):
    client, _, _ = with_history
    page = client.get("/history?setting=domains").text
    # Undo opens a review of the write it will make, not a browser confirm
    assert "Undo will make this write on ph2" in page and "data-confirm" not in page
    assert 'class="verb verb-delete">Delete</strong>' in page and "Undo 1 Item on ph2" in page


def test_in_step_replica(tmp_path):
    client, runner, _ = build(tmp_path)
    check(runner)
    assert "ph2 is in step with the Primary" in client.get("/replicas/ph2").text


def test_unknown_replica_404(tmp_path):
    client, _, _ = build(tmp_path)
    r = client.get("/replicas/nope")
    assert r.status_code == 404 and "no Replica called nope" in r.text
    assert 'class="rail"' in r.text  # an error page stays inside the app
    assert client.get("/replicas/ph1").status_code == 404
    r = client.get("/replicas/ph2/apply")
    assert r.status_code == 405 and "use the button on the page" in r.text
    assert client.get("/healthz/nope").headers["content-type"].startswith("application/json")


def test_unreachable_replica_shows_last_answered(tmp_path):
    client, runner, fakes = build(tmp_path)
    check(runner)
    fakes["ph3"].unreachable = True
    check(runner)
    page = client.get("/").text
    assert "ph3 didn't answer" in page and "last answered" in page
    assert "badge-unreachable" in page and "1 not Checked" in page


def test_rejected_password_says_so_not_didnt_answer(tmp_path):
    client, runner, fakes = build(tmp_path)
    check(runner)
    fakes["ph3"].login_fails = True
    check(runner)
    page = client.get("/").text
    assert "ph3 rejected Plumb's app password" in page and "Login failed" in page
    assert "ph3 didn't answer" not in page
    assert "rejected Plumb's app password" in client.get("/replicas/ph3").text
    fakes["ph1"].login_fails = True
    check(runner)
    assert "ph1 rejected Plumb's app password, so the Check was skipped" in client.get("/").text


def test_card_says_when_app_sudo_is_off(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph1"].app_sudo = False
    check(runner)
    page = client.get("/").text
    assert "app_sudo is off, so Plumb can't write Local DNS or CNAME records to ph1" in page
    assert "records to ph2" not in page
    fakes["ph1"].app_sudo = True
    check(runner)
    assert "app_sudo is off" not in client.get("/").text


def test_select_all_drift_counts_items_across_settings(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph1"].put(dom("x.com"), bl("https://a.example/list.txt"))
    check(runner)
    page = client.get("/replicas/ph2").text
    assert 'class="select-all-drift"' in page and "Select all 2 Drift</label>" in page


def test_revert_via_form(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph1"].put(dom("x.com"))
    check(runner)
    value = f"domains|{json.dumps(['x.com', 'deny', 'exact'])}"
    r = client.post(
        "/replicas/ph2/apply",
        data={"csrf_token": csrf(client), "action": "revert", "item": [value]},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/replicas/ph2"
    r = client.get("/replicas/ph2")
    assert '<strong class="verb">Added</strong>' in r.text and "/undo" in r.text
    assert "Revert results" not in client.get("/replicas/ph2").text  # shown once
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) is not None
    assert "ph2 is in step" in r.text


def test_promote_conflict_rejected_by_server(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph2"].put(dom("x.com"))
    fakes["ph3"].put(dom("x.com", comment="other"))
    check(runner)
    value = f"domains|{json.dumps(['x.com', 'deny', 'exact'])}"
    r = client.post("/replicas/ph2/promote", data={"csrf_token": csrf(client), "item": [value]})
    assert "Conflict: revert only" in r.text
    assert fakes["ph1"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) is None


def test_empty_and_bad_selection(tmp_path):
    client, runner, _ = build(tmp_path)
    check(runner)
    token = csrf(client)
    r = client.post("/replicas/ph2/revert", data={"csrf_token": token})
    assert r.status_code == 400 and "Nothing selected" in r.text
    r = client.post("/replicas/ph2/revert", data={"csrf_token": token, "item": ["garbage"]})
    assert r.status_code == 400
    assert (
        client.post("/replicas/ph2/delete-everything", data={"csrf_token": token}).status_code
        == 404
    )


# -- History ---------------------------------------------------------------------------


@pytest.fixture
def with_history(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph1"].put(dom("x.com"), bl("https://a.example/l.txt"))
    check(runner)
    sel = [
        (Setting.DOMAINS, ("x.com", "deny", "exact")),
        (Setting.BLOCKLISTS, ("https://a.example/l.txt", "block")),
    ]
    asyncio.run(runner.apply("revert", "ph2", sel, "anonymous"))
    return client, runner, fakes


def test_history_lists_and_filters(with_history):
    client, _, _ = with_history
    page = client.get("/history").text
    assert page.count('class="btn btn-small"') == 2
    assert "x.com" in page and "a.example" in page
    filtered = client.get("/history?setting=domains").text
    assert "x.com" in filtered and "a.example" not in filtered
    assert "No History matches these filters" in client.get("/history?instance=ph3").text
    assert "Page 1 of 1" in page


def test_undo_from_history(with_history):
    client, _, fakes = with_history
    entry_id = int(
        re.search(r"/history/(\d+)/undo", client.get("/history?setting=domains").text).group(1)
    )
    r = client.post(
        f"/history/{entry_id}/undo",
        data={"csrf_token": csrf(client, "/history")},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/history"
    r = client.get("/history")
    assert "Undone on ph2" in r.text and "x.com · deny exact" in r.text
    assert fakes["ph2"].get(Setting.DOMAINS, ("x.com", "deny", "exact")) is None
    r = client.post(f"/history/{entry_id}/undo", data={"csrf_token": csrf(client, "/history")})
    assert "It changed after this History entry" in r.text
    assert 'href="/replicas/ph2"' in r.text
    page = client.get("/history").text
    assert "Superseded" in page and f'href="#entry-{entry_id}"' in page


def test_undo_from_results_returns_to_the_replica(with_history):
    client, _, _ = with_history
    entry_id = int(re.search(r"/history/(\d+)/undo", client.get("/history").text).group(1))
    r = client.post(
        f"/history/{entry_id}/undo",
        data={"csrf_token": csrf(client)},
        headers={"referer": "http://testserver/replicas/ph2"},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/replicas/ph2"
    assert "Undone on ph2" in client.get("/replicas/ph2").text
    assert client.post(f"/history/{entry_id}/undo").status_code == 403


def test_history_pagination_keeps_filters(tmp_path):
    client, runner, fakes = build(tmp_path, replicas=("ph2",))
    fakes["ph1"].put(*(dom(f"d{i}.com") for i in range(55)))
    check(runner)
    sel = [(Setting.DOMAINS, (f"d{i}.com", "deny", "exact")) for i in range(55)]
    asyncio.run(runner.apply("revert", "ph2", sel, "anonymous"))
    page = client.get("/history?setting=domains").text
    assert "Page 1 of 2" in page
    assert "setting=domains&amp;" in page and "until=&page=2" in page
    assert "Page 2 of 2" in client.get("/history?setting=domains&page=2").text


def test_history_filters_by_actor_result_and_date(tmp_path):
    client, runner, fakes = build(tmp_path, replicas=("ph2",))
    fakes["ph1"].put(dom("a.com"), dom("b.com"), dom("c.com"))
    fakes["ph2"].fail_on = {("c.com", "deny", "exact")}
    check(runner)
    key = lambda d: (Setting.DOMAINS, (d, "deny", "exact"))  # noqa: E731
    asyncio.run(runner.apply("revert", "ph2", [key("a.com")], "admin"))
    asyncio.run(runner.apply("revert", "ph2", [key("b.com")], "agent"))
    asyncio.run(runner.apply("revert", "ph2", [key("c.com")], "admin"))
    count = lambda **f: runner.history.timeline(**f)[1]  # noqa: E731
    assert count(actor="you") == 2 and count(actor="agent") == 1 and count(actor="auto") == 0
    assert count(failed=True) == 1
    today = datetime.now(UTC).date()
    assert count(since=today.isoformat(), until=today.isoformat()) == 3
    assert count(until=(today - timedelta(days=1)).isoformat()) == 0
    page = client.get("/history?by=agent").text
    assert "b.com" in page and "a.com" not in page
    assert "c.com" in client.get("/history?result=failed").text
    assert client.get("/history?since=nonsense").status_code == 200  # a bad date is ignored


def test_auto_revert_links_to_its_history(tmp_path):
    client, runner, fakes = build(tmp_path)
    check(runner)
    assert 'href="/history?instance=ph2&by=auto"' in client.get("/replicas/ph2").text


def cname(domain: str, target: str) -> Item:
    return Item(Setting.CNAMES, (domain,), {"target": target, "ttl": None})


def test_reviews_say_cname_writes_restart_dns(tmp_path):
    client, runner, fakes = build(tmp_path, replicas=("ph2",))
    fakes["ph1"].put(cname("nas.lan", "storage.lan"), dom("x.com"))
    check(runner)
    page = client.get("/replicas/ph2").text
    assert page.count('data-cname="1"') == 1  # the CNAME row only, so the note shows only for it
    asyncio.run(runner.apply("revert", "ph2", [(Setting.CNAMES, ("nas.lan",))], "admin"))
    assert "CNAME writes restart ph2&#39;s DNS" in client.get("/history").text  # in its Undo


def test_results_lost_to_a_restart_say_so(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph1"].put(dom("x.com"))
    check(runner)
    value = f"domains|{json.dumps(['x.com', 'deny', 'exact'])}"
    token = csrf(client)
    r = client.post(
        "/replicas/ph2/apply",
        data={"csrf_token": token, "action": "revert", "item": value},
        follow_redirects=False,
    )
    client.app.state.flashes.clear()  # what a restart between the POST and the GET does
    page = client.get(r.headers["location"]).text
    assert "Plumb restarted before showing the results" in page
    assert "Plumb restarted" not in client.get("/replicas/ph2").text  # once only


def test_favicon(tmp_path):
    client, _, _ = build(tmp_path)
    r = client.get("/favicon.ico", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/static/favicon.svg"
    svg = client.get("/static/favicon.svg")
    assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg+xml")
    assert 'rel="icon" href="/static/favicon.svg"' in client.get("/").text


def test_rail_shows_an_available_update(tmp_path):
    client, _, _ = build(tmp_path)
    assert "is available" not in client.get("/").text
    client.app.state.update = {
        "version": "9.9.9",
        "url": "https://github.com/SimsJM/plumb/releases/v9.9.9",
    }
    page = client.get("/").text
    assert (
        "Plumb 9.9.9 is available" in page
        and 'href="https://github.com/SimsJM/plumb/releases/v9.9.9"' in page
    )


def test_tab_from_an_older_deploy_reloads_on_its_next_page_change(tmp_path):
    from plumb.web.routes import BUILD

    client, _, _ = build(tmp_path)
    assert f"/static/style.css?v={BUILD}" in client.get("/").text
    boosted = {"HX-Request": "true", "HX-Boosted": "true"}
    r = client.get("/history?page=2", headers={**boosted, "X-Plumb-Build": "old"})
    assert r.headers["HX-Redirect"] == "/history?page=2"
    assert (
        "HX-Redirect"
        not in client.get("/history", headers={**boosted, "X-Plumb-Build": BUILD}).headers
    )


# -- Empty-Primary guard -------------------------------------------------------------------


def _mass(tmp_path, n=5):
    client, runner, fakes = build(tmp_path)
    fakes["ph2"].put(*[bl(f"x{i}") for i in range(n)])
    check(runner)
    items = [f"blocklists|{json.dumps([f'x{i}', 'block'])}" for i in range(n)]
    return client, fakes, items


def test_mass_delete_revert_needs_confirmation(tmp_path):
    client, fakes, items = _mass(tmp_path)
    data = {"csrf_token": csrf(client, "/replicas/ph2"), "action": "revert", "item": items}
    r = client.post("/replicas/ph2/apply", data=data, follow_redirects=False)
    assert r.status_code == 400 and "would delete 5 blocklists from ph2" in r.text
    assert len(fakes["ph2"].state[Setting.BLOCKLISTS]) == 5
    r = client.post(
        "/replicas/ph2/apply", data={**data, "confirm_mass_delete": "1"}, follow_redirects=False
    )
    assert r.status_code == 303 and not fakes["ph2"].state[Setting.BLOCKLISTS]


def test_mass_delete_banner_only_when_rule_met(tmp_path):
    client, _, _ = _mass(tmp_path)
    page = client.get("/replicas/ph2").text
    assert "The Primary has almost no blocklists" in page and "Warning:" in page
    client, _, _ = _mass(tmp_path / "small", n=4)
    page = client.get("/replicas/ph2").text
    assert "The Primary has almost no" not in page


def _both(tmp_path, n=1):
    client, runner, fakes = build(tmp_path)
    fakes["ph1"].put(*[dom(f"x{i}.com") for i in range(n)])
    check(runner)
    items = [f"domains|{json.dumps([f'x{i}.com', 'deny', 'exact'])}" for i in range(n)]
    return client, runner, fakes, items


def test_revert_all_view_lists_each_item_once_with_its_replicas(tmp_path):
    client, runner, fakes, _ = _both(tmp_path)
    fakes["ph2"].put(dom("only2.com"))
    check(runner)
    page = client.get("/revert-all").text
    assert page.count("x0.com") >= 1 and "only2.com" not in page  # needs two Replicas
    assert "ph2" in page and "ph3" in page and "Promote isn't offered" in page
    assert "Review Drift on every Replica" in client.get("/").text


def test_revert_all_via_form(tmp_path):
    client, runner, fakes, items = _both(tmp_path)
    r = client.post(
        "/revert-all",
        data={"csrf_token": csrf(client, "/revert-all"), "item": items},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/revert-all"
    page = client.get("/revert-all").text
    assert "Revert results" in page and "<h3>ph2</h3>" in page and "<h3>ph3</h3>" in page
    assert page.count("/undo") >= 2
    assert all(fakes[n].get(Setting.DOMAINS, ("x0.com", "deny", "exact")) for n in ("ph2", "ph3"))
    assert "No Item has Drift on two or more Replicas" in page


def test_revert_all_empty_and_bad_selection(tmp_path):
    client, _, _, _ = _both(tmp_path)
    token = csrf(client, "/revert-all")
    r = client.post("/revert-all", data={"csrf_token": token})
    assert r.status_code == 400 and "Nothing selected" in r.text
    r = client.post("/revert-all", data={"csrf_token": token, "item": ["nope"]})
    assert r.status_code == 400


def test_revert_all_mass_delete_needs_confirmation(tmp_path):
    client, runner, fakes = build(tmp_path)
    fakes["ph2"].put(*[bl(f"x{i}") for i in range(5)])
    fakes["ph3"].put(*[bl(f"x{i}") for i in range(5)])
    check(runner)
    items = [f"blocklists|{json.dumps([f'x{i}', 'block'])}" for i in range(5)]
    assert "The Primary has almost no blocklists" in client.get("/revert-all").text
    data = {"csrf_token": csrf(client, "/revert-all"), "item": items}
    client.post("/revert-all", data=data, follow_redirects=False)
    assert len(fakes["ph2"].state[Setting.BLOCKLISTS]) == 5  # refused, nothing deleted
    assert "would delete 5 blocklists from ph2" in client.get("/revert-all").text
    r = client.post(
        "/revert-all", data={**data, "confirm_mass_delete": "1"}, follow_redirects=False
    )
    assert r.status_code == 303
    assert not fakes["ph2"].state[Setting.BLOCKLISTS] and not fakes["ph3"].state[Setting.BLOCKLISTS]
