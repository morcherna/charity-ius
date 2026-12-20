import asyncio
from datetime import datetime, timezone

import pytest

from matching_agent.mcp_servers.proposals import ProposalTools, build_server
from matching_agent.schemas import OpenDocument, Run, StatementLine
from matching_agent.storage import Database


def _seed(database: Database) -> None:
    database.create_run(Run(run_id="run-1", started_at=datetime.now(timezone.utc)))
    database.add_statement_line(
        StatementLine(
            run_id="run-1",
            line_id="line-1",
            date="2026-01-02",
            amount="12.34",
            masked_inn="MASKED-1234",
            purpose="Synthetic payment",
        )
    )
    database.add_open_document(
        OpenDocument(
            document_id="doc-1",
            document_type="invoice",
            number="INV-1",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-1234",
            state="open",
        )
    )


def test_proposal_requires_saved_search_and_verified_score_context(tmp_path) -> None:
    database = Database(tmp_path / "proposal.sqlite3")
    _seed(database)
    tools = ProposalTools(database)
    database.save_search_context("run-1", "line-1", ["doc-1"])
    database.save_scored_candidates(
        "run-1", "line-1", [{"document_id": "doc-1", "confidence": "0.91", "reasons": ["Exact project code"]}]
    )
    response = tools.create_match_proposal(
        "run-1", "line-1", "doc-1", 0.91, ["Exact project code"]
    )
    assert response["state"] == "pending"
    proposal = database.get_match_proposal(response["proposal_id"])
    assert proposal.decision.value == "pending"
    assert database.get_statement_line("run-1", "line-1").state.value == "proposal_pending"


def test_proposal_rejects_missing_or_invalid_context_and_manual_reason_is_enum(tmp_path) -> None:
    database = Database(tmp_path / "proposal-invalid.sqlite3")
    _seed(database)
    tools = ProposalTools(database)
    with pytest.raises(ValueError):
        tools.create_match_proposal("run-1", "line-1", "doc-1", 0.91, [])

    database.save_search_context("run-1", "line-1", ["doc-1"])
    database.save_scored_candidates(
        "run-1", "line-1", [{"document_id": "doc-1", "confidence": "0.91", "reasons": []}]
    )
    with pytest.raises(ValueError):
        tools.create_match_proposal("run-1", "line-1", "doc-1", 0.70, [])

    assert tools.flag_for_manual_review("run-1", "line-1", "no_candidate")["reason"] == "no_candidate"
    names = {tool.name for tool in asyncio.run(build_server(database).list_tools())}
    assert names == {"create_match_proposal", "flag_for_manual_review"}


def test_refreshed_search_invalidates_previous_candidate_scores(tmp_path) -> None:
    database = Database(tmp_path / "proposal-stale.sqlite3")
    _seed(database)
    database.save_search_context("run-1", "line-1", ["doc-1"])
    database.save_scored_candidates(
        "run-1",
        "line-1",
        [{"document_id": "doc-1", "confidence": "0.91", "reasons": []}],
    )

    database.save_search_context("run-1", "line-1", ["doc-1"])
    assert database.get_scored_candidates("run-1", "line-1") is None
    with pytest.raises(ValueError):
        ProposalTools(database).create_match_proposal(
            "run-1", "line-1", "doc-1", 0.91, []
        )
