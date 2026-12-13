"""Ensure scripts can import project modules without relying on the CWD."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = sorted((ROOT / "scripts").glob("*.py"))


def test_scripts_import_from_another_working_directory(tmp_path: Path) -> None:
    """Import every script without invoking its command-line entry point."""
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    code = (
        "import runpy, sys; "
        "[runpy.run_path(path, run_name='script_import_test') for path in sys.argv[1:]]"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, *(str(path) for path in SCRIPTS)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"Script import subprocess failed with exit {result.returncode}."
