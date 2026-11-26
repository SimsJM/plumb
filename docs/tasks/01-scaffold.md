# Task 01: Project scaffold

## Goal
Set up an empty, installable package with linting, tests and CI. No app logic yet.

## Files
Create:
- `pyproject.toml`, `LICENSE` (MIT), `.gitignore`, `.python-version` (3.12)
- `src/plumb/__init__.py` with `__version__ = "0.1.0"`
- empty modules in `src/plumb/`: `config.py`, `items.py`, `pihole.py`, `diff.py`, `history.py`, `apply.py`, `notify.py`, `runner.py`, `auth.py`, `main.py`
- `src/plumb/web/__init__.py`, `src/plumb/web/templates/.gitkeep`, `src/plumb/web/static/.gitkeep`
- `tests/unit/test_smoke.py`: asserts that `plumb.__version__ == "0.1.0"`
- `.github/workflows/ci.yml`

## Requirements
- **Build:** use the hatchling build backend with a src layout.
- **Runtime dependencies:** `fastapi`, `uvicorn[standard]`, `jinja2`, `python-multipart`, `httpx`, `pydantic>=2`, `pyyaml`, `apprise`, `itsdangerous`.
- **Dev dependency group:** `pytest`, `pytest-asyncio`, `respx`, `ruff`.
- **pytest:** `asyncio_mode = "auto"`, `testpaths = ["tests/unit"]`.
- **ruff:** line length 100. Enable rule sets `E, F, I, UP, B, SIM, S`. Ignore `S101` in `tests/`.
- **Entry point:** `plumb = "plumb.main:run"`. Add a stub `run()` in `main.py` that raises `NotImplementedError`.
- **CI:** on push and pull request, on `ubuntu-latest`, use `astral-sh/setup-uv`, then run `uv sync`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run pytest`.
- **`.gitignore`:** must include `.venv/`, `__pycache__/`, `*.db`, `.env`, `config.yml` (but **not** `config.example.yml`).

## Done when
```
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest
```
all pass.
