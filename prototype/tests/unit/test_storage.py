import sqlite3
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from matching_agent.schemas import (
    LineState,
    MatchProposal,
    OpenDocument,
    ProposalDecision,
    Run,
    StatementLine,
)
from matching_agent.storage import Database


def _entities() -> tuple[Run, StatementLine, OpenDocument]:
    run = Run(run_id="run-1", started_at=datetime.now(timezone.utc), status="running")
    line = StatementLine(
        run_id="run-1",
        line_id="line-1",
        date="2026-01-02",
        amount="12.34",
        masked_inn="MASKED-1234",
        purpose="Synthetic payment",
    )
    document = OpenDocument(
        document_id="doc-1",
        document_type="invoice",
        number="INV-1",
        date="2026-01-01",
        amount="12.34",
        masked_counterparty_inn="MASKED-1234",
        state="open",
    )
    return run, line, document


def test_create_and_read_entities_and_enforce_valid_state_transitions(tmp_path) -> None:
    database = Database(tmp_path / "store.sqlite3")
    run, line, document = _entities()
    database.create_run(run)
    database.add_statement_line(line)
    database.add_open_document(document)

    assert database.get_run("run-1") == run
    assert database.get_statement_line("run-1", "line-1") == line
    assert database.get_open_document("doc-1") == document
    assert database.list_statement_lines("run-1", LineState.UNMATCHED) == [line]

    database.transition_statement_line(
        "run-1", "line-1", LineState.RULE_MATCHED, "doc-1"
    )
    matched = database.get_statement_line("run-1", "line-1")
    assert matched.state is LineState.RULE_MATCHED
    assert matched.matched_document_id == "doc-1"
    with pytest.raises(ValueError):
        database.transition_statement_line(
            "run-1", "line-1", LineState.PROPOSAL_CONFIRMED, "doc-1"
        )
    database.close()


def test_journal_tables_reject_update_and_delete(tmp_path) -> None:
    path = tmp_path / "journal.sqlite3"
    database = Database(path)
    database.append_tool_call_log(
        {
            "run_id": "run-1",
            "line_id": "line-1",
            "step": "read",
            "tool": "get_statement_line",
            "args_masked": "{}",
            "result_summary": "ok",
            "guardrail": "passed",
            "model": "not_used",
            "prompt_version": None,
            "rules_version": "rules-v1",
            "duration_ms": 1,
            "ts": datetime.now(timezone.utc).isoformat(),
        }
    )
    database.append_audit_log(
        {
            "run_id": "run-1",
            "line_id": "line-1",
            "step": "human_decision",
            "tool": None,
            "args_masked": "{}",
            "result_summary": "decision recorded",
            "guardrail": "human-only",
            "model": "not_used",
            "prompt_version": None,
            "rules_version": "rules-v1",
            "duration_ms": 0,
            "ts": datetime.now(timezone.utc).isoformat(),
            "actor": "synthetic-reviewer",
            "action": "confirmed",
            "proposal_id": "proposal-1",
            "reason": None,
            "before_state": "proposal_pending",
            "after_state": "proposal_confirmed",
            "approval_gate": "human",
        }
    )
    database.close()

    connection = sqlite3.connect(path)
    try:
        for operation in (
            "UPDATE tool_call_log SET result_summary = 'changed'",
            "DELETE FROM tool_call_log",
            "UPDATE audit_log SET action = 'changed'",
            "DELETE FROM audit_log",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(operation)
    finally:
        connection.close()


def test_exact_decimal_values_round_trip(tmp_path) -> None:
    database = Database(tmp_path / "decimal.sqlite3")
    _, line, _ = _entities()
    database.create_run(Run(run_id="run-1", started_at=datetime.now(timezone.utc)))
    database.add_statement_line(line)
    assert database.get_statement_line("run-1", "line-1").amount == Decimal("12.34")
    database.close()


def test_invalid_proposal_decision_does_not_partially_update_storage(tmp_path) -> None:
    database = Database(tmp_path / "atomic-decision.sqlite3")
    run, line, document = _entities()
    database.create_run(run)
    database.add_statement_line(line)
    database.add_open_document(document)
    proposal = MatchProposal(
        proposal_id="proposal-1",
        run_id="run-1",
        line_id="line-1",
        document_id="doc-1",
        confidence="0.90",
        reasons=[],
    )
    database.add_match_proposal(proposal)

    with pytest.raises(ValueError):
        database.decide_proposal(
            "proposal-1",
            ProposalDecision.CONFIRMED,
            "synthetic-reviewer",
            datetime.now(timezone.utc),
        )
    assert database.get_match_proposal("proposal-1").decision is ProposalDecision.PENDING
    assert database.get_statement_line("run-1", "line-1").state is LineState.UNMATCHED
    database.close()
