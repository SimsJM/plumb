# Task 02: Config loading

## Goal
Load and validate the YAML config and environment variables into `AppConfig` (see INTERFACES.md → config.py).

## Files
- `src/drift_catcher/config.py`
- `config.example.yml` (repo root)
- `tests/unit/test_config.py`

## YAML format
```yaml
check_interval_seconds: 300
bind: 127.0.0.1
port: 8080
public_url: https://drift.lan
auth: builtin            # builtin | none
database: /data/drift-catcher.db
primary:
  name: pihole1
  url: https://192.168.1.2
  password_env: PIHOLE1_PASSWORD
  ca_cert: /certs/pihole1.pem
replicas:
  - name: pihole2
    url: https://192.168.1.3
    password_env: PIHOLE2_PASSWORD
    verify_tls: false
  - name: pihole3
    url: http://192.168.1.4
    password_env: PIHOLE3_PASSWORD
    allow_insecure_http: true
notifications:
  urls: [gotify://gotify.lan/TOKEN]
  events: {drift_found: true, drift_cleared: true, instance_unreachable: true, instance_recovered: true, gravity_failed: true}
```

## Rules
- **Config path:** the `path` argument, else env `DRIFT_CONFIG`, else `/config/config.yml`.
- **Instance passwords:** each Instance's `password_env` names the env var that holds its password. Resolve it into `InstanceConfig.password`. The YAML key `password_env` is not stored on the model.
- **Other env vars:**
  - `DRIFT_SECRET_KEY` → `secret_key` (required)
  - `DRIFT_ADMIN_PASSWORD` → `admin_password`
  - `DRIFT_BIND`, if set, overrides `bind`.
- **Failures:** raise `ConfigError` with a message naming the field for each of these:
  1. the file is missing, or isn't valid YAML
  2. a `password_env` names an env var that isn't set
  3. `DRIFT_SECRET_KEY` isn't set
  4. a URL starts with `http://` without `allow_insecure_http: true`
  5. a URL isn't `http://` or `https://`
  6. two Instances share a name, including the Primary
  7. `replicas` is empty
  8. `auth: builtin` without `DRIFT_ADMIN_PASSWORD`
  9. `ca_cert` is set to a path that doesn't exist
- **`startup_warnings(cfg)`** returns one string for each of:
  - `auth: none`
  - each Instance with `verify_tls: false`
  - each Instance with `allow_insecure_http: true`
  - a `bind` other than `127.0.0.1`
- **Secrets:** must never appear in `repr()`, so use `SecretStr`.

## Tests
- One test per failure rule above (9). Pass `env` explicitly; never touch the real `os.environ`.
- A valid config loads.
- `DRIFT_BIND` overrides `bind`.
- `startup_warnings` returns the expected list.
- The secrets don't appear in `repr(cfg)`.
- `config.example.yml` loads when its env vars are provided and `ca_cert` is removed (write a temp copy).

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
