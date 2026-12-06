"""Shared stdlib bootstrap for yourself's repository tests and CI, not the installed runtime."""
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_vendored(name, relpath):
    """relpath under the repository as name, through the locked cli_args (which loads and checks itself)."""
    source = ROOT / "vendor/cli_args.py"
    load = getattr(sys.modules.get("yourself_cli_args"), "load_vendored", None) or runpy.run_path(str(source))["load_vendored"]
    return load("yourself_cli_args", source).load_vendored(name, ROOT / relpath)
