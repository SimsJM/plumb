# Task 06: History store

## Goal
SQLite storage for History and for each Instance's last-known state (see INTERFACES.md → history.py). Use the `sqlite3` stdlib module only, with no ORM.

## Files
- `src/drift_catcher/history.py`
- `tests/unit/test_history.py`
- Read only: `items.py`, `diff.py` (for the `Status` type)

## Schema
```sql
CREATE TABLE IF NOT EXISTS history (
  id                INTEGER PRIMARY KEY,
  at                TEXT NOT NULL,          -- ISO 8601 UTC
  actor             TEXT NOT NULL,
  action            TEXT NOT NULL CHECK (action IN ('revert','promote','undo')),
  instance          TEXT NOT NULL,
  setting           TEXT NOT NULL,
  item_key          TEXT NOT NULL,          -- JSON array
  before            TEXT,                   -- items.item_to_json
  after             TEXT,
  undo_of           INTEGER REFERENCES history(id),
  ok                INTEGER NOT NULL,
  error             TEXT
);
CREATE INDEX IF NOT EXISTS history_at ON history(at DESC);
CREATE TABLE IF NOT EXISTS instance_state (
  name              TEXT PRIMARY KEY,
  status            TEXT NOT NULL,
  drift_fingerprint TEXT NOT NULL DEFAULT '',
  last_check_at     TEXT
);
```

## Rules
- **Startup:** `HistoryStore(path)` creates the parent directory if it's missing, opens the database with `check_same_thread=False`, enables WAL mode, and creates the tables.
- **Thread safety:** guard writes with a `threading.Lock`.
- **`list()`:** newest first (`ORDER BY at DESC, id DESC`). The filters combine with AND.
- **Round-tripping:** `before` and `after` round-trip through `item_to_json` / `item_from_json`. `item_key` round-trips as a tuple.
- **`set_state`:** upserts.
- **Retention:** add this comment above the class: `# shortcut: no retention, History is kept forever; add retention_days (ROADMAP v0.2)`.

## Tests (use `tmp_path`)
- `record` → `get` round-trip, including `None` before/after and `undo_of`.
- `list` order, each filter, pagination, and `count`.
- `set_state` insert, then update.
- Reopening the same file keeps the data.

## Done when
`uv run ruff check . && uv run ruff format --check . && uv run pytest` pass.
