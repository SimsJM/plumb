"""Test connection's app_sudo answer against a real Pi-hole. PLUMB_INTEGRATION=1."""

import httpx
import pytest
from pihole_containers import PASSWORD

from plumb.config import InstanceConfig
from plumb.pihole import PiholeClient

pytestmark = pytest.mark.integration


def patch_api(url: str, api: dict) -> None:
    """Set webserver.api.* with the main password, as the Pi-hole UI does."""
    auth = httpx.post(f"{url}/api/auth", json={"password": PASSWORD}, verify=False).json()
    headers = {"X-FTL-SID": auth["session"]["sid"]}
    try:
        r = httpx.patch(
            f"{url}/api/config",
            json={"config": {"webserver": {"api": api}}},
            headers=headers,
            verify=False,
        )
        assert r.status_code < 300, r.text
    finally:
        httpx.delete(f"{url}/api/auth", headers=headers, verify=False)


def new_app_password(url: str) -> str:
    auth = httpx.post(f"{url}/api/auth", json={"password": PASSWORD}, verify=False).json()
    headers = {"X-FTL-SID": auth["session"]["sid"]}
    try:
        app = httpx.get(f"{url}/api/auth/app", headers=headers, verify=False).json()["app"]
    finally:
        httpx.delete(f"{url}/api/auth", headers=headers, verify=False)
    patch_api(url, {"app_pwhash": app["hash"]})  # "Enable new app password"
    return app["password"]


async def test_app_password_needs_app_sudo_for_config_writes(piholes):
    url = piholes["replica"]
    main = InstanceConfig(name="replica", url=url, password=PASSWORD, verify_tls=False)
    async with PiholeClient(main) as ph:
        assert await ph.config_writes_allowed() is True

    app = InstanceConfig(name="replica", url=url, password=new_app_password(url), verify_tls=False)
    try:
        patch_api(url, {"app_sudo": False})
        async with PiholeClient(app) as ph:
            assert await ph.config_writes_allowed() is False
        patch_api(url, {"app_sudo": True})
        async with PiholeClient(app) as ph:
            assert await ph.config_writes_allowed() is True
    finally:
        patch_api(url, {"app_sudo": False, "app_pwhash": ""})
