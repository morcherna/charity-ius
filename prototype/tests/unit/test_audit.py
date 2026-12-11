import json
import sqlite3
from datetime import datetime, timezone

import pytest

from matching_agent.audit import AuditLogger
from matching_agent.storage import Database


def test_logs_successful_and_failed_tool_calls_with_masking(tmp_path) -> None:
    database = Database(tmp_path / "audit.sqlite3")
    audit = AuditLogger(database)
    audit.log_tool_call(
        run_id="run-1",
        line_id="line-1",
        step="read",
        tool="get_statement_line",
        args={"line_id": "line-1", "purpose": "sensitive synthetic purpose"},
        result_summary="ok",
        guardrail="passed",
        duration_ms=4,
    )
    audit.log_tool_call(
        run_id="run-1",
        line_id="line-1",
        step="read",
        tool="get_document",
        args={"document_id": "doc-1", "api_key": "test-not-a-real-key"},
        result_summary="validation failed",
        guardrail="blocked",
        duration_ms=2,
    )
    rows = database.list_tool_call_logs("run-1")
    assert len(rows) == 2
    assert rows[0]["tool"] == "get_statement_line"
    assert rows[1]["result_summary"] == "validation failed"
    assert "[MASKED]" in rows[0]["args_masked"]
    assert "[MASKED]" in rows[1]["args_masked"]
    for field in (
        "run_id",
        "line_id",
        "step",
        "tool",
        "args_masked",
        "result_summary",
        "guardrail",
        "model",
        "prompt_version",
        "rules_version",
        "duration_ms",
        "ts",
    ):
        assert field in rows[0]


def test_human_decisions_are_append_only_audit_events(tmp_path) -> None:
    path = tmp_path / "audit-decisions.sqlite3"
    database = Database(path)
    audit = AuditLogger(database)
    audit.log_human_decision(
        run_id="run-1",
        line_id="line-1",
        proposal_id="proposal-1",
        actor="synthetic-reviewer",
        action="rejected",
        reason="Test rejection",
        before_state="proposal_pending",
        after_state="proposal_rejected",
    )
    rows = database.list_audit_logs("run-1")
    assert rows[0]["approval_gate"] == "human"
    assert rows[0]["actor"] == "synthetic-reviewer"
    assert rows[0]["reason"] == "Test rejection"
    database.close()

    connection = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE audit_log SET action = 'confirmed'")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM audit_log")
    finally:
        connection.close()


def test_missing_required_tool_log_fields_are_rejected(tmp_path) -> None:
    audit = AuditLogger(Database(tmp_path / "required.sqlite3"))
    with pytest.raises(ValueError):
        audit.log_tool_call(
            run_id="run-1",
            line_id=None,
            step="",
            tool="get_document",
            args={},
            result_summary="ok",
            guardrail="passed",
            duration_ms=0,
        )
