from pathlib import Path

import pytest
import yaml

from plumb.config import ConfigError, load_config, startup_warnings

ENV = {
    "P1": "pw1",
    "P2": "pw2",
    "PLUMB_SECRET_KEY": "s3cret-key",
    "PLUMB_ADMIN_PASSWORD": "admin-pw",
}


def base() -> dict:
    return {
        "primary": {"name": "ph1", "url": "https://ph1.lan", "password_env": "P1"},
        "replicas": [{"name": "ph2", "url": "https://ph2.lan", "password_env": "P2"}],
    }


def write(tmp_path: Path, data) -> Path:
    p = tmp_path / "config.yml"
    p.write_text(data if isinstance(data, str) else yaml.safe_dump(data))
    return p


def load(tmp_path, data, env=None):
    return load_config(write(tmp_path, data), env=ENV if env is None else env)


def test_valid_config_loads(tmp_path):
    cfg = load(tmp_path, base())
    assert cfg.primary.password.get_secret_value() == "pw1"
    assert cfg.replicas[0].name == "ph2"
    assert cfg.instance("ph2").url == "https://ph2.lan"
    assert cfg.bind == "127.0.0.1"


@pytest.mark.parametrize("kind", ["missing", "empty", "directory"])
def test_no_config_file_means_defaults_and_setup(tmp_path, kind):
    path = tmp_path / "config.yml"
    if kind == "empty":
        path.write_text("")
    elif kind == "directory":
        path.mkdir()  # what Docker creates when the mounted file doesn't exist
    cfg = load_config(path, env=ENV)
    assert cfg.primary is None and cfg.replicas == [] and cfg.instances == []
    assert not hasattr(cfg, "port")


def test_replicas_without_primary(tmp_path):
    data = base()
    del data["primary"]
    with pytest.raises(ConfigError, match="primary: is required"):
        load(tmp_path, data)


def test_password_env_is_optional(tmp_path):
    data = base()
    del data["replicas"][0]["password_env"]  # a Pi-hole with no API password
    cfg = load(tmp_path, data)
    assert cfg.replicas[0].password is None
    assert cfg.primary.password.get_secret_value() == "pw1"


def test_invalid_yaml(tmp_path):
    with pytest.raises(ConfigError, match="not valid YAML"):
        load(tmp_path, "primary: [unclosed")


def test_missing_password_env(tmp_path):
    env = {k: v for k, v in ENV.items() if k != "P2"}
    with pytest.raises(ConfigError, match=r"replicas\[0\]\.password_env.*P2"):
        load(tmp_path, base(), env)


def test_missing_secret_key(tmp_path):
    env = {k: v for k, v in ENV.items() if k != "PLUMB_SECRET_KEY"}
    with pytest.raises(ConfigError, match="PLUMB_SECRET_KEY"):
        load(tmp_path, base(), env)


def test_http_needs_allow_insecure(tmp_path):
    data = base()
    data["replicas"][0]["url"] = "http://ph2.lan"
    with pytest.raises(ConfigError, match=r"replicas\[0\]\.url.*allow_insecure_http"):
        load(tmp_path, data)
    data["replicas"][0]["allow_insecure_http"] = True
    assert load(tmp_path, data).replicas[0].allow_insecure_http


def test_bad_scheme(tmp_path):
    data = base()
    data["primary"]["url"] = "ftp://ph1.lan"
    with pytest.raises(ConfigError, match=r"primary\.url"):
        load(tmp_path, data)


def test_duplicate_names(tmp_path):
    data = base()
    data["replicas"][0]["name"] = "ph1"
    with pytest.raises(ConfigError, match="unique.*ph1"):
        load(tmp_path, data)


def test_no_replicas(tmp_path):
    data = base()
    data["replicas"] = []
    with pytest.raises(ConfigError, match="replicas"):
        load(tmp_path, data)


def test_builtin_needs_admin_password(tmp_path):
    env = {k: v for k, v in ENV.items() if k != "PLUMB_ADMIN_PASSWORD"}
    with pytest.raises(ConfigError, match="PLUMB_ADMIN_PASSWORD"):
        load(tmp_path, base(), env)
    data = base()
    data["auth"] = "none"
    assert load(tmp_path, data, env).auth == "none"


def test_ca_cert_must_exist(tmp_path):
    data = base()
    data["primary"]["ca_cert"] = str(tmp_path / "missing.pem")
    with pytest.raises(ConfigError, match=r"primary\.ca_cert"):
        load(tmp_path, data)


def test_drift_bind_overrides(tmp_path):
    cfg = load(tmp_path, base(), {**ENV, "PLUMB_BIND": "0.0.0.0"})
    assert cfg.bind == "0.0.0.0"


def test_startup_warnings(tmp_path):
    data = base()
    data["auth"] = "none"
    data["bind"] = "0.0.0.0"
    data["replicas"][0]["verify_tls"] = False
    data["replicas"].append(
        {"name": "ph3", "url": "http://ph3", "password_env": "P2", "allow_insecure_http": True}
    )
    warnings = startup_warnings(load(tmp_path, data))
    assert len(warnings) == 4
    assert any("auth is none" in w for w in warnings)
    assert any("ph2" in w and "verify_tls" in w for w in warnings)
    assert any("ph3" in w and "http://" in w for w in warnings)
    assert any("0.0.0.0" in w for w in warnings)
    assert startup_warnings(load(tmp_path, base())) == []


def test_secrets_not_in_repr(tmp_path):
    text = repr(load(tmp_path, base()))
    for secret in ("pw1", "pw2", "s3cret-key", "admin-pw"):
        assert secret not in text


def test_example_config_loads(tmp_path):
    example = yaml.safe_load(Path("config.example.yml").read_text())
    example["primary"].pop("ca_cert")
    env = {**ENV, "PIHOLE1_PASSWORD": "a", "PIHOLE2_PASSWORD": "b"}
    cfg = load(tmp_path, example, env)
    assert cfg.notifications.urls
    assert cfg.notifications.events.drift_found


def test_auto_revert_is_for_replicas_only(tmp_path):
    data = base()
    data["replicas"][0]["auto_revert"] = True
    cfg = load(tmp_path, data)
    assert cfg.replicas[0].auto_revert and not cfg.primary.auto_revert
    assert cfg.notifications.events.auto_reverted
    data["primary"]["auto_revert"] = True
    with pytest.raises(ConfigError, match="primary.auto_revert"):
        load(tmp_path, data)


@pytest.mark.parametrize("char", list("/?#&%"))
def test_instance_name_rejects_link_breaking_characters(tmp_path, char):
    data = base()
    data["replicas"][0]["name"] = f"ph{char}2"
    with pytest.raises(ConfigError) as err:
        load(tmp_path, data)
    assert f'"ph{char}2"' in str(err.value) and char in str(err.value)


@pytest.mark.parametrize("name", ["pihole-1", "Pi-hole 2", "Pi-hole ünï 日本", "ph:8443"])
def test_instance_name_accepts_normal_names(tmp_path, name):
    data = base()
    data["replicas"][0]["name"] = name
    assert load(tmp_path, data).replicas[0].name == name


def test_removed_port_setting_says_what_to_do(tmp_path):
    data = base()
    data["port"] = 9090
    with pytest.raises(ConfigError, match="port was removed in 0.1.0.*host side of the compose"):
        load(tmp_path, data)
