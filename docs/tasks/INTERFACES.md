# Shared interfaces

These are the contracts between modules. Implement them exactly as written. Private helpers are up to you.

Package: `src/plumb/`.

## config.py

```python
class ConfigError(Exception): ...

class InstanceConfig(BaseModel):          # pydantic v2
    name: str
    url: str                              # https://... or http://... (needs allow_insecure_http)
    password: SecretStr                   # resolved from env var named by YAML `password_env`
    ca_cert: Path | None = None
    verify_tls: bool = True
    allow_insecure_http: bool = False
    auto_revert: bool = False             # Replicas only; ConfigError on the Primary

class NotificationEvents(BaseModel):
    drift_found: bool = True
    drift_cleared: bool = True
    instance_unreachable: bool = True
    login_failed: bool = True  # task 31
    instance_recovered: bool = True
    gravity_failed: bool = True
    auto_reverted: bool = True

class NotificationsConfig(BaseModel):
    urls: list[str] = []
    events: NotificationEvents = NotificationEvents()

class AppConfig(BaseModel):
    check_interval_seconds: int = 300
    bind: str = "127.0.0.1"               # env PLUMB_BIND overrides
    public_url: str | None = None
    auth: Literal["builtin", "none"] = "builtin"
    database: Path = Path("/data/plumb.db")
    primary: InstanceConfig
    replicas: list[InstanceConfig]        # at least 1
    notifications: NotificationsConfig = NotificationsConfig()
    secret_key: SecretStr                 # env PLUMB_SECRET_KEY
    admin_password: SecretStr | None      # env PLUMB_ADMIN_PASSWORD

    def instance(self, name: str) -> InstanceConfig: ...   # KeyError if unknown

def load_config(path: Path | None = None, env: Mapping[str, str] = os.environ) -> AppConfig
    # path defaults to env PLUMB_CONFIG, else /config/config.yml. Raises ConfigError.
def startup_warnings(cfg: AppConfig) -> list[str]
```

## items.py

```python
class Setting(StrEnum):
    BLOCKLISTS = "blocklists"
    DOMAINS = "domains"
    GROUPS = "groups"
    CLIENTS = "clients"
    LOCAL_DNS = "local_dns"
    CNAMES = "cnames"

Key = tuple[str, ...]

@dataclass(frozen=True)
class Item:
    setting: Setting
    key: Key
    fields: dict[str, Any]                # compared fields only; groups = sorted list of group NAMES

Snapshot = dict[Setting, dict[Key, Item]]  # every Setting present, possibly empty

def normalise(setting: Setting, raw: list[Any], group_names: dict[int, str]) -> dict[Key, Item]
def to_payload(item: Item, group_ids: dict[str, int]) -> dict[str, Any]   # body for create/update
def item_to_json(item: Item | None) -> str | None
def item_from_json(data: str | None) -> Item | None
```

## pihole.py

```python
class InstanceUnreachable(Exception): ...  # connection error, timeout, 5xx


class PiholeError(Exception): ...  # 4xx or unexpected response


class LoginFailed(PiholeError): ...  # task 31: answered, but rejected the app password


class PiholeClient:
    def __init__(self, cfg: InstanceConfig, transport: httpx.AsyncBaseTransport | None = None): ...
    async def __aenter__(self) -> "PiholeClient": ...  # logs in
    async def __aexit__(self, *exc) -> None: ...  # ALWAYS logs out
    async def snapshot(self) -> Snapshot: ...
    async def group_ids(self) -> dict[str, int]: ...  # name -> id on THIS instance
    async def blocklist_health(self) -> list[dict]: ...  # task 43
    async def create(self, item: Item) -> None: ...
    async def update(self, item: Item) -> None: ...
    async def delete(self, item: Item) -> None: ...
    async def run_gravity(self, timeout: float = 600) -> None: ...  # raises PiholeError on failure
    async def ftl_uptime(self) -> float: ...  # seconds since FTL started
    async def gravity_updated(self) -> int: ...  # gravity.last_update, changes on a new gravity


ClientFactory = Callable[[InstanceConfig], PiholeClient]
```

`create` and `update` convert group names to IDs using `group_ids()` themselves.

## diff.py

```python
class DriftKind(StrEnum):
    MISSING = "missing"     # on Primary, not on Replica
    EXTRA = "extra"         # on Replica, not on Primary
    CHANGED = "changed"     # on both, fields differ

@dataclass(frozen=True)
class Drift:
    replica: str
    setting: Setting
    key: Key
    kind: DriftKind
    primary_state: Item | None
    replica_state: Item | None
    conflict: bool = False

    def same_as(self, other: "Drift | None") -> bool: ...  # same kind and states, ignores conflict

Status = Literal["ok", "drift", "unreachable", "login_failed", "stale", "rebuilding"]
DOWN = ("unreachable", "login_failed")  # no snapshot this Check

@dataclass
class CheckResult:
    at: datetime                         # UTC
    primary_reachable: bool
    statuses: dict[str, Status]          # every Instance name, including the Primary
    drift: dict[str, list[Drift]]        # Replica name -> Drift (empty list if none)

def compare(primary: Snapshot, replica_name: str, replica: Snapshot) -> list[Drift]
def mark_conflicts(drift: dict[str, list[Drift]]) -> dict[str, list[Drift]]
def fingerprint(drift: list[Drift]) -> str          # stable hash; "" for no Drift
```

## history.py

```python
@dataclass
class HistoryEntry:
    id: int | None
    at: datetime
    actor: str  # "admin", "anonymous", "agent", or "auto" (Auto-revert)
    action: Literal["revert", "promote", "undo"]
    instance: str  # Instance written to
    setting: Setting
    item_key: Key
    before: Item | None
    after: Item | None
    undo_of: int | None
    ok: bool
    error: str | None


@dataclass
class SettingChange:  # task 30: shown in History, nothing to Undo
    id: int | None
    at: datetime
    actor: str
    instance: str  # "" for a setting that isn't about one Instance (task 38)
    change: str  # "auto_revert_on", "auto_revert_off", or a setting's label (task 38)
    before: str | None = None
    after: str | None = None


@dataclass
class InstanceState:
    name: str
    status: Status
    drift_fingerprint: str
    last_check_at: datetime | None


class HistoryStore:
    def __init__(self, path: Path): ...  # creates tables if missing
    def record(self, entry: HistoryEntry) -> int: ...
    def get(self, entry_id: int) -> HistoryEntry | None: ...
    def list(
        self,
        *,
        instance: str | None = None,
        action: str | None = None,
        setting: Setting | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HistoryEntry]: ...
    def count(
        self,
        *,
        instance: str | None = None,
        action: str | None = None,
        setting: Setting | None = None,
    ) -> int: ...
    def record_change(self, change: SettingChange) -> None: ...
    # History's page: writes and setting changes newest first, plus the total. An action or
    # Shared setting filter matches writes only; action "settings" matches changes only.
    def timeline(
        self,
        *,
        instance: str | None = None,
        action: str | None = None,
        setting: Setting | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[HistoryEntry | SettingChange], int]: ...
    def get_state(self, name: str) -> InstanceState | None: ...
    def set_state(self, state: InstanceState) -> None: ...
    # Auto-revert's state (task 20b), JSON per (Instance, "primary" | "replica"); None deletes
    def older_than(self, cutoff: datetime) -> int: ...  # task 42: rows in both tables
    def prune(self, cutoff: datetime) -> int: ...  # task 42: deletes them, returns how many
    def load_auto_revert(self) -> dict[tuple[str, str], dict]: ...
    def save_auto_revert(self, instance: str, role: str, state: dict | None) -> None: ...
```

## apply.py

```python
Selection = list[tuple[Setting, Key]]

@dataclass
class ItemResult:
    setting: Setting
    key: Key
    ok: bool
    message: str

async def apply_action(action: Literal["revert", "promote"], replica: str, selected: Selection,
                       seen: dict[tuple[Setting, Key], Drift], cfg: AppConfig,
                       history: HistoryStore, client_factory: ClientFactory,
                       actor: str, allow_mass_delete: bool = False
                       ) -> tuple[list[ItemResult], set[str]]
    # returns (results, names of Instances whose BLOCKLISTS changed -> need gravity)
    # raises MassDelete before any write for a mass-delete Revert unless allow_mass_delete

class MassDelete(Exception): ...         # message explains the rule
def item_counts(snapshot: Snapshot) -> dict[Setting, int]       # leaves out the Default group
def mass_delete(counts: Mapping[Setting, int], drift: Iterable[Drift]) -> dict[Setting, int]
    # Settings where the Extra Items are over half of counts[setting] and at least 5

async def undo_entry(entry_id: int, cfg: AppConfig, history: HistoryStore,
                     client_factory: ClientFactory, actor: str) -> tuple[ItemResult, set[str]]
```

## notify.py

```python
Event = Literal["drift_found", "drift_cleared", "instance_unreachable", "login_failed",
                "instance_recovered", "gravity_failed", "auto_reverted"]

def transitions(prev: InstanceState | None, new: InstanceState) -> list[Event]

class Notifier:
    def __init__(self, cfg: NotificationsConfig, public_url: str | None,
                 send: Callable[[str, str], None] | None = None): ...   # send(title, body); default uses apprise
    def reconfigure(self, cfg: NotificationsConfig, public_url: str | None) -> None: ...  # task 38
    def emit(self, event: Event, instance: str, body: str) -> None: ...  # respects cfg.events; never raises
    def emit_grouped(self, event: Event, items: list[tuple[str, str]]) -> None: ...  # one message, (replica, text) each
    def send_test(self) -> tuple[bool, str]: ...  # task 41
```

## runner.py

```python
class Runner:
    def __init__(
        self,
        cfg: AppConfig,
        history: HistoryStore,
        notifier: Notifier,
        client_factory: ClientFactory = PiholeClient,
    ): ...

    latest: CheckResult | None
    rebuilding: set[str]  # Instances currently running gravity
    item_counts: dict[str, dict[Setting, int]]  # Replica -> item_counts() from its last Check

    async def check(self) -> CheckResult: ...  # under the global lock
    # Auto-revert: then Reverts plain Drift (actor "auto") on Replicas with auto_revert, and
    # Checks again; skips mass-deletes, stale Checks, and Drift reverted twice already.
    # Task 20b: its state is kept in the HistoryStore; it holds Extra deletions after a drop in
    # the Primary's Items, waits while the Primary's FTL uptime is under 120 s, stops after 2
    # failed writes, and a return after a gravity Plumb didn't start isn't a try.
    async def apply(
        self,
        action,
        replica: str,
        selected: Selection,
        actor: str,
        allow_mass_delete: bool = False,
    ) -> list[ItemResult]: ...  # MassDelete propagates
    async def apply_all(
        self, selected: Selection, actor: str, allow_mass_delete: bool = False
    ) -> dict[str, list[ItemResult]]: ...
    # Revert on every Replica (config order) that has an Item as Drift; Replica -> results.
    # An unreachable Replica, or one the empty-Primary guard blocks, fails alone (MassDelete is
    # caught per Replica); one Check at the end.
    async def replace_instances(self, change, save) -> CheckResult: ...
    # Managing Instances: under the lock, new Instances (Primary first) = change(current), then
    # save(new), update cfg in place, and Check. Callers pass a change function, not a list, so
    # two edits at once both apply.
    async def undo(self, entry_id: int, actor: str) -> ItemResult: ...
    async def run_forever(self) -> None: ...  # check at start, then every interval
    async def wait_for_gravity(self) -> None: ...  # tests: wait for background gravity runs
```

## mcp_server.py

```python
def build_mcp(cfg: AppConfig, runner: Runner, writes: bool = True) -> MCPServer  # write tools only if writes and cfg.mcp.allow_writes
def mcp_asgi_app(servers: dict[str, MCPServer]) -> ASGIApp  # task 44: bearer token -> its server; stateless streamable HTTP
```

`create_app` mounts it at `/mcp` only when `cfg.mcp_token` or `cfg.mcp_read_token` is set. The read token reaches a server built with `writes=False`.

## main.py

```python
def create_app(cfg: AppConfig | None = None, runner: Runner | None = None,
               start_scheduler: bool = True) -> FastAPI   # tests pass start_scheduler=False
```
