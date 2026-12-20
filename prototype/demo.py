from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

from matching_agent.model_client import DeterministicModelClient
from matching_agent.orchestrator import run_matching


def main() -> None:
    sample_dir = Path(__file__).resolve().parent / "data" / "samples"
    statement = json.loads(
        (sample_dir / "statement.json").read_text(encoding="utf-8")
    )
    documents_data = json.loads(
        (sample_dir / "open_documents.json").read_text(encoding="utf-8")
    )
    documents = documents_data["documents"]

    with tempfile.TemporaryDirectory(prefix="matching-agent-demo-") as directory:
        result = asyncio.run(
            run_matching(
                statement,
                documents,
                Path(directory) / "demo.sqlite3",
                model_client=DeterministicModelClient(),
            )
        )

    print(f"run_id: {result['run_id']}")
    print(f"rule_matched: {len(result['rule_matches'])}")
    print(f"proposal_pending: {len(result['proposals'])}")
    for item in result["manual_review"]:
        print(f"manual_review: {item['line_id']} ({item['reason']})")
    if result["proposals"]:
        print("human confirmation required; no proposal was auto-approved.")


if __name__ == "__main__":
    main()
