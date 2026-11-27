"""Setup in the UI against two real Pi-hole v6 containers. Run with PLUMB_INTEGRATION=1."""

import re

import pytest
from fastapi.testclient import TestClient
from pihole_containers import PASSWORD

from plumb.config import AppConfig
from plumb.main import create_app
from plumb.setup import InstanceStore

pytestmark = pytest.mark.integration


def section(i, url, password):
    # The containers use Pi-hole's self-signed certificate.
    return {f"url-{i}": url, f"name-{i}": "", f"password-{i}": password, f"skip_verify-{i}": "1"}


def test_setup_against_real_piholes(piholes, tmp_path):
    cfg = AppConfig(secret_key="integration", auth="none", database=tmp_path / "plumb.db")
    client = TestClient(create_app(cfg, start_scheduler=False))
    page = client.get("/").text  # redirected to Setup
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    primary, replica = piholes["primary"], piholes["replica"]

    wrong = client.post(
        "/setup/test", data={"csrf_token": token, "test": "0", **section(0, primary, "nope")}
    )
    assert "rejected the password" in wrong.text

    ok = client.post(
        "/setup/test", data={"csrf_token": token, "test": "0", **section(0, primary, PASSWORD)}
    )
    assert "data-passed" in ok.text and "Groups" in ok.text

    data = {"csrf_token": token, **section(0, primary, PASSWORD), **section(1, replica, PASSWORD)}
    r = client.post("/setup", data=data, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert [i.name for i in cfg.instances] == ["127.0.0.1:18443", "127.0.0.1:28443"]
    latest = client.app.state.runner.latest
    assert latest is not None and latest.primary_reachable
    assert latest.statuses[cfg.replicas[0].name] in ("ok", "drift")
    assert len(InstanceStore(cfg.database, "integration").load()) == 2
