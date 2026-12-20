import os
import subprocess
import sys
from pathlib import Path

import tomllib


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_project_metadata_and_module_entrypoint() -> None:
    config = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["requires-python"] == ">=3.12,<3.13"
    assert config["project"]["scripts"]["matching-agent"] == "matching_agent.__main__:main"

    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    result = subprocess.run(
        [sys.executable, "-m", "matching_agent", "--help"],
        cwd=PROJECT_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()
