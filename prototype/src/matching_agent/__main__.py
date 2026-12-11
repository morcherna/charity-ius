from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

from matching_agent.cli import review_pending_proposals
from matching_agent.orchestrator import run_matching
from matching_agent.storage import Database


def _read_documents(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    documents = data.get("documents") if isinstance(data, dict) else data
    if not isinstance(documents, list):
        raise ValueError("documents file must contain a list or a documents array")
    return documents


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Synthetic-data statement matching prototype"
    )
    parser.add_argument("--statement", type=Path)
    parser.add_argument("--documents", type=Path)
    parser.add_argument(
        "--database", type=Path, default=Path("data/runtime/matching-agent.sqlite3")
    )
    parser.add_argument("--agent", choices=("on", "off"), default="on")
    parser.add_argument("--model", choices=("deterministic", "anthropic"))
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--actor", help="accountant identity for individual review")
    args = parser.parse_args()
    if (args.statement is None) != (args.documents is None):
        parser.error("--statement and --documents must be supplied together")
    if args.statement is None:
        parser.error("--statement and --documents are required")
    if args.model is not None:
        os.environ["MATCHING_AGENT_MODEL"] = args.model

    statement = json.loads(args.statement.read_text(encoding="utf-8"))
    documents = _read_documents(args.documents)
    result = asyncio.run(
        run_matching(
            statement,
            documents,
            args.database,
            agent_enabled=args.agent == "on",
        )
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.review and result["proposals"]:
        actor = args.actor
        if actor is None:
            actor = input("Идентификатор бухгалтера: ").strip()
        database = Database(args.database)
        try:
            review_pending_proposals(database, result["run_id"], actor=actor)
        finally:
            database.close()
    elif result["proposals"]:
        print("Предложения ожидают индивидуального подтверждения бухгалтера.")


if __name__ == "__main__":
    main()
