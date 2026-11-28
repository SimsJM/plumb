import httpx

from plumb.updates import is_newer, latest_update


def test_is_newer_compares_numbers_not_text():
    assert is_newer("v0.10.0", "0.9.1")
    assert not is_newer("v0.1.0", "0.1.0")
    assert not is_newer("v0.0.9", "0.1.0")
    assert not is_newer("nightly", "0.1.0")


def _github(status=200, body=None):
    return httpx.MockTransport(lambda req: httpx.Response(status, json=body))


async def test_latest_update_reports_only_a_newer_release():
    newer = {"tag_name": "v99.0.0", "html_url": "https://github.com/SimsJM/plumb/releases/v99.0.0"}
    assert await latest_update(_github(body=newer)) == {
        "version": "99.0.0",
        "url": newer["html_url"],
    }
    assert await latest_update(_github(body={"tag_name": "v0.0.1", "html_url": "x"})) is None


async def test_latest_update_is_quiet_when_github_fails():
    assert await latest_update(_github(status=404, body={})) is None
    assert await latest_update(_github(body=["not", "a", "release"])) is None
