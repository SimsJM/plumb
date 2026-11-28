import json
from pathlib import Path

import pytest

from plumb.items import (
    Item,
    Setting,
    item_from_json,
    item_to_json,
    normalise,
    to_payload,
)

RAW = json.loads((Path(__file__).parent / "fixtures" / "primary.json").read_text())
NAMES = {g["id"]: g["name"] for g in RAW["groups"]}


def test_blocklists():
    items = normalise(Setting.BLOCKLISTS, RAW["lists"], NAMES)
    item = items[("https://big.oisd.nl/", "block")]
    assert item.fields == {"enabled": True, "comment": "", "groups": ["Default", "kids"]}


def test_domains_keep_case_and_map_unknown_group():
    items = normalise(Setting.DOMAINS, RAW["domains"], NAMES)
    assert ("(^|\\.)Ads\\.example\\.com$", "deny", "regex") in items
    exact = items[("tracker.example.com", "deny", "exact")]
    assert exact.fields == {"enabled": False, "comment": "noisy", "groups": ["#99", "Default"]}


def test_groups_and_comment_normalisation():
    items = normalise(Setting.GROUPS, RAW["groups"], NAMES)
    assert items[("kids",)].fields == {"enabled": True, "comment": ""}
    assert items[("Default",)].fields["comment"] == "The default group"


def test_clients():
    items = normalise(Setting.CLIENTS, RAW["clients"], NAMES)
    assert items[("192.168.50.0/24",)].fields == {"comment": "kids devices", "groups": ["kids"]}


def test_local_dns_trimmed_and_lowercased():
    items = normalise(Setting.LOCAL_DNS, RAW["hosts"], NAMES)
    assert list(items) == [("192.168.50.10", "nas.lan")]
    assert items[("192.168.50.10", "nas.lan")].fields == {}


def test_cnames():
    items = normalise(Setting.CNAMES, RAW["cnameRecords"], NAMES)
    assert items[("files.lan",)].fields == {"target": "nas.lan", "ttl": None}
    assert items[("web.lan",)].fields == {"target": "nas.lan", "ttl": 300}


def test_ignored_fields_do_not_matter():
    a = dict(RAW["lists"][0])
    b = {**a, "id": 42, "date_updated": 1, "number": 0, "groups": [0, 3]}
    assert normalise(Setting.BLOCKLISTS, [a], NAMES) == normalise(Setting.BLOCKLISTS, [b], NAMES)


def test_to_payload_maps_names_to_ids():
    item = Item(
        Setting.BLOCKLISTS,
        ("u", "block"),
        {"enabled": True, "comment": "", "groups": ["Default", "kids"]},
    )
    payload = to_payload(item, {"Default": 0, "kids": 5})
    assert payload == {"enabled": True, "comment": "", "groups": [0, 5]}
    with pytest.raises(KeyError):
        to_payload(item, {"Default": 0})


def test_to_payload_dns_values():
    host = Item(Setting.LOCAL_DNS, ("10.0.0.1", "a.lan"), {})
    assert to_payload(host, {}) == {"value": "10.0.0.1 a.lan"}
    cname = Item(Setting.CNAMES, ("x.lan",), {"target": "a.lan", "ttl": 60})
    assert to_payload(cname, {}) == {"value": "x.lan,a.lan,60"}


@pytest.mark.parametrize(
    "setting,raw",
    [
        (Setting.BLOCKLISTS, RAW["lists"]),
        (Setting.DOMAINS, RAW["domains"]),
        (Setting.GROUPS, RAW["groups"]),
        (Setting.CLIENTS, RAW["clients"]),
        (Setting.LOCAL_DNS, RAW["hosts"]),
        (Setting.CNAMES, RAW["cnameRecords"]),
    ],
)
def test_json_round_trip(setting, raw):
    for item in normalise(setting, raw, NAMES).values():
        back = item_from_json(item_to_json(item))
        assert back == item
        assert isinstance(back.key, tuple)
    assert item_to_json(None) is None
    assert item_from_json(None) is None
