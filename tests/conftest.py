"""Shared test setup.

Windows dev loop only: Home Assistant core is POSIX-only and the harness blocks socket
creation, which on Windows also blocks the event loop's own self-pipe (socketpair is
AF_INET there, AF_UNIX on Linux). We neutralise the socket guard on Windows so tests can
run locally; the real guard applies on Linux, where CI is the gate. Together with the
fcntl/resource stub modules in the local .venv this is a development convenience, not
part of the shipped code.
"""

from __future__ import annotations

import sys

if sys.platform == "win32":  # pragma: no cover - Linux CI never takes this branch
    import pytest_socket

    pytest_socket.disable_socket = lambda allow_unix_socket=False: None  # type: ignore[assignment]
