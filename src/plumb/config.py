"""Load and validate the YAML config and the environment into an AppConfig."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

DEFAULT_CONFIG_PATH = Path("/config/config.yml")


BAD_NAME_CHARS = "/?#&%"


class ConfigError(Exception):
    """The config file or environment is invalid. The message names the field."""


class InstanceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    url: str
    password: SecretStr | None = None  # None: the Pi-hole has no API password
    ca_cert: Path | None = None
    verify_tls: bool = True
    allow_insecure_http: bool = False
    auto_revert: bool = False  # Replicas only: Revert plain Drift after each Check

    @field_validator("name")
    @classmethod
    def _name_is_url_safe(cls, name: str) -> str:
        # names go into links and query strings, where these characters break them
        bad = sorted({c for c in name if c in BAD_NAME_CHARS})
        if bad:
            raise ValueError(
                f'The Instance name "{name}" can\'t contain {" ".join(bad)} '
                "(these break links). Rename it without them."
            )
        return name


class NotificationEvents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drift_found: bool = True
    drift_cleared: bool = True
    instance_unreachable: bool = True
    login_failed: bool = True
    instance_recovered: bool = True
    gravity_failed: bool = True
    auto_reverted: bool = True


class NotificationsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    urls: list[str] = []
    events: NotificationEvents = NotificationEvents()


class McpConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_writes: bool = False  # Revert, Promote and Undo tools for agents


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_interval_seconds: int = 300
    bind: str = "127.0.0.1"
    public_url: str | None = None
    auth: Literal["builtin", "none"] = "builtin"
    database: Path = Path("/data/plumb.db")
    primary: InstanceConfig | None = None  # None until Setup is finished
    replicas: list[InstanceConfig] = []
    notifications: NotificationsConfig = NotificationsConfig()
    mcp: McpConfig = McpConfig()
    check_for_updates: bool = True  # asks GitHub once a day whether a newer release is out
    history_retention_days: int | None = Field(None, ge=1)  # task 42: None keeps History forever
    secret_key: SecretStr
    admin_password: SecretStr | None = None
    mcp_token: SecretStr | None = None  # /mcp is off unless this or mcp_read_token is set
    mcp_read_token: SecretStr | None = None  # task 44: read tools only, whatever allow_writes says

    @property
    def instances(self) -> list[InstanceConfig]:
        return [self.primary, *self.replicas] if self.primary else []

    def instance(self, name: str) -> InstanceConfig:
        for inst in self.instances:
            if inst.name == name:
                return inst
        raise KeyError(name)


def clean_url(url: str, allow_insecure_http: bool) -> str:
    """Strip a trailing slash and refuse anything but https://, or http:// when allowed."""
    url = url.strip().rstrip("/")
    if url.startswith("http://"):
        if not allow_insecure_http:
            raise ValueError(f"{url} uses http://; use https:// or set allow_insecure_http: true")
    elif not url.startswith("https://"):
        raise ValueError("must start with https:// or http://")
    return url


def _resolve_instance(raw: Any, where: str, env: Mapping[str, str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: must be a mapping")
    data = dict(raw)
    for field in ("name", "url"):
        if not data.get(field):
            raise ConfigError(f"{where}.{field}: is required")
    env_name = data.pop("password_env", None)  # left out: the Pi-hole has no API password
    if env_name:
        if env_name not in env:
            raise ConfigError(f"{where}.password_env: environment variable {env_name} is not set")
        data["password"] = env[env_name]

    try:
        data["url"] = clean_url(str(data["url"]), bool(data.get("allow_insecure_http")))
    except ValueError as err:
        raise ConfigError(f"{where}.url: {err}") from None

    if data.get("ca_cert") is not None and not Path(data["ca_cert"]).exists():
        raise ConfigError(f"{where}.ca_cert: file {data['ca_cert']} does not exist")
    return data


def load_config(path: Path | None = None, env: Mapping[str, str] = os.environ) -> AppConfig:
    path = Path(path or env.get("PLUMB_CONFIG") or DEFAULT_CONFIG_PATH)
    # Missing, empty or a directory (Docker creates one when the mounted file is missing):
    # all defaults, and the Instances come from Setup.
    raw: Any = None
    if path.is_file():
        try:
            raw = yaml.safe_load(path.read_text())
        except yaml.YAMLError as err:
            raise ConfigError(f"config file {path} is not valid YAML: {err}") from None
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError(f"config file {path} must contain a mapping")

    data = dict(raw)
    if "port" in data:
        raise ConfigError(
            "port was removed in 0.1.0: Plumb listens on 8080; "
            "change the host side of the compose port mapping instead."
        )
    if "primary" in data:
        data["primary"] = _resolve_instance(data["primary"], "primary", env)
        if data["primary"].get("auto_revert"):
            raise ConfigError("primary.auto_revert: Auto-revert is for Replicas only")
        replicas = data.get("replicas") or []
        if not isinstance(replicas, list) or not replicas:
            raise ConfigError("replicas: at least one Replica is required")
        data["replicas"] = [
            _resolve_instance(r, f"replicas[{i}]", env) for i, r in enumerate(replicas)
        ]
        names = [data["primary"]["name"], *(r["name"] for r in data["replicas"])]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ConfigError(
                f"name: Instance names must be unique, duplicated: {', '.join(dupes)}"
            )
    elif data.get("replicas"):
        raise ConfigError("primary: is required when replicas are set")

    if not env.get("PLUMB_SECRET_KEY"):
        raise ConfigError("PLUMB_SECRET_KEY: environment variable is not set")
    data["secret_key"] = env["PLUMB_SECRET_KEY"]
    if env.get("PLUMB_ADMIN_PASSWORD"):
        data["admin_password"] = env["PLUMB_ADMIN_PASSWORD"]
    if env.get("PLUMB_MCP_TOKEN"):
        if len(env["PLUMB_MCP_TOKEN"]) < 24:
            raise ConfigError("PLUMB_MCP_TOKEN: must be at least 24 characters")
        data["mcp_token"] = env["PLUMB_MCP_TOKEN"]
    if env.get("PLUMB_MCP_READ_TOKEN"):
        if len(env["PLUMB_MCP_READ_TOKEN"]) < 24:
            raise ConfigError("PLUMB_MCP_READ_TOKEN: must be at least 24 characters")
        if env["PLUMB_MCP_READ_TOKEN"] == env.get("PLUMB_MCP_TOKEN"):
            raise ConfigError("PLUMB_MCP_READ_TOKEN: must differ from PLUMB_MCP_TOKEN")
        data["mcp_read_token"] = env["PLUMB_MCP_READ_TOKEN"]
    if env.get("PLUMB_BIND"):
        data["bind"] = env["PLUMB_BIND"]
    if data.get("auth", "builtin") == "builtin" and not data.get("admin_password"):
        raise ConfigError("PLUMB_ADMIN_PASSWORD: required when auth is builtin")

    try:
        return AppConfig.model_validate(data)
    except ValidationError as err:
        first = err.errors()[0]
        loc = ".".join(str(p) for p in first["loc"])
        raise ConfigError(f"{loc}: {first['msg'].removeprefix('Value error, ')}") from None


def startup_warnings(cfg: AppConfig) -> list[str]:
    warnings = []
    if cfg.auth == "none":
        warnings.append(
            "auth is none: anyone who can reach Plumb controls your Pi-holes; "
            "only use this behind an authenticating reverse proxy"
        )
    for inst in cfg.instances:
        if not inst.verify_tls:
            warnings.append(f"{inst.name}: TLS certificate checking is off (verify_tls: false)")
        if inst.allow_insecure_http:
            warnings.append(f"{inst.name}: uses plain http://, so its app password is unencrypted")
    if cfg.mcp_token and cfg.mcp.allow_writes:
        warnings.append("MCP writes are on: agents with the token can Revert, Promote and Undo")
    if cfg.mcp.allow_writes and not cfg.mcp_token:
        warnings.append("mcp.allow_writes is set but PLUMB_MCP_TOKEN isn't, so no agent can write")
    if cfg.bind != "127.0.0.1":
        warnings.append(f"listening on {cfg.bind}, not only localhost")
    return warnings
