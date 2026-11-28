import sqlite3

import pytest

from plumb.config import InstanceConfig
from plumb.main import run
from plumb.setup import InstanceStore

KEY = "k" * 32


def inst(name, password="pw"):  # noqa: S107 - test fixture
    return InstanceConfig(name=name, url=f"https://{name}", password=password)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PLUMB_SECRET_KEY", KEY)
    monkeypatch.setenv("PLUMB_ADMIN_PASSWORD", "admin")
    monkeypatch.setenv("PLUMB_CONFIG", str(tmp_path / "config.yml"))
    (tmp_path / "config.yml").write_text(f"database: {tmp_path / 'plumb.db'}\n")
    return tmp_path


def test_check_ok_exits_zero(env, capsys):
    run(["--check"])
    assert "Plumb config OK" in capsys.readouterr().out


def test_check_with_removed_port_exits_2(env, capsys):
    (env / "config.yml").write_text(f"port: 9000\ndatabase: {env / 'plumb.db'}\n")
    with pytest.raises(SystemExit) as e:
        run(["--check"])
    assert e.value.code == 2
    assert "Plumb can't start: port was removed in 0.1.0" in capsys.readouterr().err


def test_check_with_a_bad_stored_instance_exits_2(env, capsys):
    InstanceStore(env / "plumb.db", KEY).save([inst("ph1"), inst("ph2")])
    with sqlite3.connect(env / "plumb.db") as db:
        db.execute("UPDATE instances SET data = replace(data, 'ph2', 'ph/2') WHERE pos = 1")
    with pytest.raises(SystemExit) as e:
        run(["--check"])
    assert e.value.code == 2
    assert "A stored Instance is invalid" in capsys.readouterr().err


def test_check_with_unreadable_passwords_warns_but_passes(env, capsys):
    store = InstanceStore(env / "plumb.db", "x" * 32)
    store.save([inst("ph1")])
    run(["--check"])
    out = capsys.readouterr()
    assert "Plumb config OK" in out.out and "can't be read" in out.err
