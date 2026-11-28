import os

import pytest
from pihole_containers import PASSWORD, URLS, compose, wait_until_up

from plumb.config import AppConfig, InstanceConfig

if os.environ.get("PLUMB_INTEGRATION") != "1":
    collect_ignore_glob = ["test_*.py"]


@pytest.fixture(scope="session")
def piholes(request):
    compose("up", "-d")
    try:
        for url in URLS.values():
            wait_until_up(url)
        yield URLS
    finally:
        # Left running after a failure, so CI's next step can print their logs.
        if not request.session.testsfailed:
            compose("down", "-v")


@pytest.fixture
def cfg(piholes, tmp_path) -> AppConfig:
    def inst(name: str) -> InstanceConfig:
        return InstanceConfig(name=name, url=piholes[name], password=PASSWORD, verify_tls=False)

    return AppConfig(
        primary=inst("primary"),
        replicas=[inst("replica")],
        secret_key="integration",
        admin_password="x",
        database=tmp_path / "plumb.db",
    )
