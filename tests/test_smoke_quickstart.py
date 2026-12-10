"""Smoke test: run README 60-second quickstart commands exactly."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

QUICKSTART = """\
pip install -e ".[dev]"
python scripts/create_demo_db.py
sqlprobe ask --db data/demo_store.sqlite --offline \\
  --clarify "sum of orders.total_amount" \\
  "Show top 3 customers"
"""


def test_readme_quickstart_script_matches_documentation() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert QUICKSTART.strip() in readme


def test_readme_quickstart_commands_exit_zero() -> None:
    env = os.environ.copy()
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["PATH"] = str(REPO_ROOT / ".venv" / "bin") + os.pathsep + env.get("PATH", "")

    proc_install = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-e", ".[dev]"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_install.returncode == 0, proc_install.stderr

    proc_db = subprocess.run(
        [sys.executable, "scripts/create_demo_db.py"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_db.returncode == 0, proc_db.stderr

    proc_ask = subprocess.run(
        [
            "sqlprobe",
            "ask",
            "--db",
            "data/demo_store.sqlite",
            "--offline",
            "--clarify",
            "sum of orders.total_amount",
            "Show top 3 customers",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ask.returncode == 0, proc_ask.stderr
    assert "Grace Hopper" in proc_ask.stdout
    assert "SUM(orders.total_amount)" in proc_ask.stdout
