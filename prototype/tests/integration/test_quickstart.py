import os
import subprocess
import sys
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def test_python_module_demo_runs_offline_with_synthetic_data() -> None:
    environment = os.environ.copy()
    environment.pop("ANTHROPIC_API_KEY", None)
    environment["MATCHING_AGENT_MODEL"] = "deterministic"
    result = subprocess.run(
        [sys.executable, "-m", "prototype.demo"],
        cwd=REPOSITORY_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "rule_matched" in result.stdout
    assert "proposal_pending" in result.stdout
    assert "suspicious_text" in result.stdout
    assert "human confirmation required" in result.stdout
