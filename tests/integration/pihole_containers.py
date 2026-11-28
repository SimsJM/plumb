"""Start, stop and wait for the two Pi-hole test containers."""

import subprocess
import time
from pathlib import Path

import httpx

HERE = Path(__file__).parent
COMPOSE = ["docker", "compose", "-f", str(HERE / "docker-compose.yml"), "-p", "plumb-it"]
URLS = {"primary": "https://127.0.0.1:18443", "replica": "https://127.0.0.1:28443"}
PASSWORD = "testpass"


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], check=True)  # noqa: S603


def wait_until_up(url: str, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = httpx.post(f"{url}/api/auth", json={"password": PASSWORD}, verify=False, timeout=5)
            if r.status_code == 200 and r.json()["session"]["valid"]:
                sid = r.json()["session"]["sid"]
                httpx.delete(f"{url}/api/auth", headers={"X-FTL-SID": sid}, verify=False)
                return
        except (httpx.HTTPError, KeyError, ValueError):
            pass
        time.sleep(2)
    raise TimeoutError(f"{url} did not come up")
