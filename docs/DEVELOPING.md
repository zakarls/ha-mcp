# Developing

## Test harness

Tests use the official `pytest-homeassistant` harness (pinned in `requirements_test.txt`) on
Python 3.14. **Home Assistant core is POSIX-only**, so the authoritative run is Linux CI
(`.github/workflows/test.yml`).

### Linux (CI, WSL, devcontainer)

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python pytest-homeassistant==2026.12.3
uv pip install --python .venv/bin/python -r requirements_test.txt \
  -c .venv/lib/python3.14/site-packages/homeassistant/package_constraints.txt
.venv/bin/python -m pytest
```

### Windows (local dev loop only)

HA imports `fcntl` and `resource` at startup and the harness blocks socket creation, which on
Windows also blocks asyncio's self-pipe. The dev loop works with three dev-only shims that are
**not part of the shipped code**:

1. `.venv/Lib/site-packages/fcntl.py` and `resource.py` — no-op stubs (venv is gitignored).
2. `tests/conftest.py` — neutralises the socket guard on `win32` only.

Install the harness the same way as on Linux (`.venv/Scripts/python.exe` paths), create the two
stub modules, and run `.venv\Scripts\python.exe -m pytest`. If a test passes on Windows but
fails in CI, CI is right.

### Why the second install pass

`pytest-homeassistant` monkeypatches some HA dependencies by exact attribute (e.g.
`habluetooth.util.recover_adapter`), so dependency versions must match HA's
`package_constraints.txt`. A plain install resolves newer versions and the harness fails at
fixture setup.
