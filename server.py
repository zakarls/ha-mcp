"""Shim for running the stdio server from the repo root: python server.py  (real code lives in ha_mcp/server.py)."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).parent / "ha_mcp" / "server.py"), run_name="__main__")
