"""Configuration loading and validation."""

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator


class InstanceConfig(BaseModel):
    """Configuration for a single Pi-hole instance."""

    name: str = Field(..., description="Unique identifier for this instance")
    url: str = Field(..., description="Pi-hole API URL (http:// or https://)")
    password_env: str = Field(..., description="Environment variable containing the app password")
    ca_cert: Path | None = Field(None, description="Optional CA cert path for self-signed certs")
    verify_tls: bool = Field(True, description="Whether to verify TLS certificates")
    allow_insecure_http: bool = Field(False, description="Allow insecure HTTP connections")

    @field_validator("url", mode="before")
    @classmethod
    def validate_url(cls, v: Any) -> str:
        if isinstance(v, str):
            return v.strip()
        raise ValueError("URL must be a string")


class NotificationEvent(BaseModel):
    """A single notification event toggle."""

    drift_found: bool = True
    drift_cleared: bool = True
    instance_unreachable: bool = True
    instance_recovered: bool = True
    gravity_failed: bool = True


class NotificationsConfig(BaseModel):
    """Notification configuration."""

    urls: list[str] = Field(default_factory=list, description="Apprise notification URLs")
    events: dict[str, bool] = Field(
        default_factory=dict,
        description="Per-event toggles",
    )


class DatabaseConfig(BaseModel):
    """Database configuration."""

    path: str = "/data/drift-catcher.db"


class AuthConfig(BaseModel):
    """Authentication configuration."""

    mode: str = Field(default="builtin", pattern="^(builtin|none)$")


class DriftCatcherConfig(BaseModel):
    """Main application configuration."""

    check_interval_seconds: int = 300
    bind: str = "127.0.0.1"
    port: int = 8080
    public_url: str | None = None
    auth: AuthConfig = Field(default_factory=AuthConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    primary: InstanceConfig
    replicas: list[InstanceConfig] = Field(min_length=1, description="At least one replica required")
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)

    model_config = {"arbitrary_types_allowed": True}


def load_config(config_path: Path | str) -> DriftCatcherConfig:
    """Load and validate configuration from YAML file."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Configuration file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    # Extract and validate nested configs
    auth_data = data.get("auth", {})
    db_data = data.get("database", {})
    notifications_data = data.get("notifications", {})

    return DriftCatcherConfig(
        check_interval_seconds=data.get("check_interval_seconds", 300),
        bind=data.get("bind", "127.0.0.1"),
        port=data.get("port", 8080),
        public_url=data.get("public_url"),
        auth=AuthConfig(**auth_data) if auth_data else AuthConfig(),
        database=DatabaseConfig(path=db_data.get("path")) if db_data else DatabaseConfig(),
        primary=InstanceConfig(**data["primary"]),
        replicas=[InstanceConfig(**r) for r in data.get("replicas", [])],
        notifications=NotificationsConfig(
            urls=notifications_data.get("urls", []),
            events=notifications_data.get("events", {}),
        ),
    )


def get_env_var(name: str, required: bool = True) -> str | None:
    """Get environment variable with optional requirement."""
    value = os.environ.get(name)
    if required and value is None:
        raise ValueError(f"Required environment variable not set: {name}")
    return value


def validate_config(config: DriftCatcherConfig, logger: Any) -> tuple[list[str], list[str]]:
    """Validate configuration and return (errors, warnings)."""
    errors = []
    warnings = []

    # Check for duplicate instance names
    all_names = [config.primary.name] + [r.name for r in config.replicas]
    if len(all_names) != len(set(all_names)):
        errors.append("Duplicate instance name detected")

    # Validate HTTP URLs require allow_insecure_http
    for inst in [config.primary, *config.replicas]:
        if inst.url.startswith("http://") and not inst.allow_insecure_http:
            errors.append(f"Instance '{inst.name}' uses http:// but allow_insecure_http is false")

    # Validate password env vars exist
    for inst in [config.primary, *config.replicas]:
        password = get_env_var(inst.password_env, required=False)
        if password is None:
            errors.append(f"Password environment variable not set: {inst.password_env}")

    # Check auth mode requirements
    if config.auth.mode == "builtin":
        admin_password = os.environ.get("DRIFT_ADMIN_PASSWORD")
        if admin_password is None:
            errors.append("auth: builtin requires DRIFT_ADMIN_PASSWORD to be set")
    elif config.auth.mode == "none":
        warnings.append("auth: none - no authentication required (use behind reverse proxy)")

    # Warn about TLS settings
    for inst in [config.primary, *config.replicas]:
        if not inst.verify_tls:
            warnings.append(f"Instance '{inst.name}' has verify_tls=false")
        if inst.allow_insecure_http:
            warnings.append(f"Instance '{inst.name}' allows insecure HTTP")

    # Warn about non-default bind address
    if config.bind != "127.0.0.1":
        warnings.append(f"bind is {config.bind} (default is 127.0.0.1)")

    return errors, warnings