"""Load and validate the YAML config and the environment into an AppConfig."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

DEFAULT_CONFIG_PATH = Path("/config/config.yml")


class ConfigError(Exception):
    """The config file or environment is invalid. The message names the field."""


class InstanceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    url: str
    password: SecretStr
    ca_cert: Path | None = None
    verify_tls: bool = True
    allow_insecure_http: bool = False


class NotificationEvents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drift_found: bool = True
    drift_cleared: bool = True
    instance_unreachable: bool = True
    instance_recovered: bool = True
    gravity_failed: bool = True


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
    port: int = 8080
    public_url: str | None = None
    auth: Literal["builtin", "none"] = "builtin"
    database: Path = Path("/data/plumb.db")
    primary: InstanceConfig
    replicas: list[InstanceConfig]
    notifications: NotificationsConfig = NotificationsConfig()
    mcp: McpConfig = McpConfig()
    secret_key: SecretStr
    admin_password: SecretStr | None = None
    mcp_token: SecretStr | None = None  # /mcp is off unless this is set

    @property
    def instances(self) -> list[InstanceConfig]:
        return [self.primary, *self.replicas]

    def instance(self, name: str) -> InstanceConfig:
        for inst in self.instances:
            if inst.name == name:
                return inst
        raise KeyError(name)


def _resolve_instance(raw: Any, where: str, env: Mapping[str, str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: must be a mapping")
    data = dict(raw)
    for field in ("name", "url", "password_env"):
        if not data.get(field):
            raise ConfigError(f"{where}.{field}: is required")
    env_name = data.pop("password_env")
    if env_name not in env:
        raise ConfigError(f"{where}.password_env: environment variable {env_name} is not set")
    data["password"] = env[env_name]

    url = str(data["url"]).strip().rstrip("/")
    data["url"] = url
    if url.startswith("http://"):
        if not data.get("allow_insecure_http"):
            raise ConfigError(
                f"{where}.url: {url} uses http://; use https:// or set allow_insecure_http: true"
            )
    elif not url.startswith("https://"):
        raise ConfigError(f"{where}.url: must start with https:// or http://")

    if data.get("ca_cert") is not None and not Path(data["ca_cert"]).exists():
        raise ConfigError(f"{where}.ca_cert: file {data['ca_cert']} does not exist")
    return data


def load_config(path: Path | None = None, env: Mapping[str, str] = os.environ) -> AppConfig:
    path = Path(path or env.get("PLUMB_CONFIG") or DEFAULT_CONFIG_PATH)
    try:
        raw = yaml.safe_load(path.read_text())
    except FileNotFoundError:
        raise ConfigError(f"config file {path} does not exist") from None
    except yaml.YAMLError as err:
        raise ConfigError(f"config file {path} is not valid YAML: {err}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"config file {path} must contain a mapping")

    data = dict(raw)
    if "primary" not in data:
        raise ConfigError("primary: is required")
    data["primary"] = _resolve_instance(data["primary"], "primary", env)
    replicas = data.get("replicas") or []
    if not isinstance(replicas, list) or not replicas:
        raise ConfigError("replicas: at least one Replica is required")
    data["replicas"] = [_resolve_instance(r, f"replicas[{i}]", env) for i, r in enumerate(replicas)]

    names = [data["primary"]["name"], *(r["name"] for r in data["replicas"])]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ConfigError(f"name: Instance names must be unique, duplicated: {', '.join(dupes)}")

    if not env.get("PLUMB_SECRET_KEY"):
        raise ConfigError("PLUMB_SECRET_KEY: environment variable is not set")
    data["secret_key"] = env["PLUMB_SECRET_KEY"]
    if env.get("PLUMB_ADMIN_PASSWORD"):
        data["admin_password"] = env["PLUMB_ADMIN_PASSWORD"]
    if env.get("PLUMB_MCP_TOKEN"):
        if len(env["PLUMB_MCP_TOKEN"]) < 24:
            raise ConfigError("PLUMB_MCP_TOKEN: must be at least 24 characters")
        data["mcp_token"] = env["PLUMB_MCP_TOKEN"]
    if env.get("PLUMB_BIND"):
        data["bind"] = env["PLUMB_BIND"]
    if data.get("auth", "builtin") == "builtin" and not data.get("admin_password"):
        raise ConfigError("PLUMB_ADMIN_PASSWORD: required when auth is builtin")

    try:
        return AppConfig.model_validate(data)
    except ValidationError as err:
        first = err.errors()[0]
        loc = ".".join(str(p) for p in first["loc"])
        raise ConfigError(f"{loc}: {first['msg']}") from None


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
        warnings.append("mcp.allow_writes is set but PLUMB_MCP_TOKEN isn't, so /mcp is off")
    if cfg.bind != "127.0.0.1":
        warnings.append(f"listening on {cfg.bind}, not only localhost")
    return warnings
