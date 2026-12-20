from datetime import datetime, timezone

import pytest

from matching_agent.cli import review_pending_proposals
from matching_agent.schemas import (
    MatchProposal,
    OpenDocument,
    ProposalDecision,
    Run,
    StatementLine,
)
from matching_agent.storage import Database


def _seed_pending_proposals(database: Database) -> None:
    database.create_run(Run(run_id="review-run", started_at=datetime.now(timezone.utc)))
    for index in range(2):
        line_id = f"line-{index}"
        document_id = f"doc-{index}"
        database.add_statement_line(
            StatementLine(
                run_id="review-run",
                line_id=line_id,
                date="2026-01-02",
                amount="12.34",
                masked_inn=f"MASKED-{index}",
                purpose="Synthetic payment",
            )
        )
        database.add_open_document(
            OpenDocument(
                document_id=document_id,
                document_type="invoice",
                number=f"INV-{index}",
                date="2026-01-01",
                amount="12.34",
                masked_counterparty_inn=f"MASKED-{index}",
            )
        )
        database.add_pending_match_proposal(
            MatchProposal(
                proposal_id=f"proposal-{index}",
                run_id="review-run",
                line_id=line_id,
                document_id=document_id,
                confidence="0.91",
                reasons=["Synthetic matching reason"],
            )
        )


def test_console_reviews_each_proposal_separately_and_requires_rejection_reason(
    tmp_path,
) -> None:
    database = Database(tmp_path / "review.sqlite3")
    _seed_pending_proposals(database)
    answers = iter(["all", "c", "r", "", "duplicate document"])
    output: list[str] = []

    decisions = review_pending_proposals(
        database,
        "review-run",
        actor="test-accountant",
        input_fn=lambda _: next(answers),
        output_fn=output.append,
    )

    assert [proposal.decision.value for proposal in decisions] == [
        "confirmed",
        "rejected",
    ]
    assert database.get_statement_line("review-run", "line-0").state.value == "proposal_confirmed"
    assert database.get_statement_line("review-run", "line-1").state.value == "proposal_rejected"
    assert database.get_match_proposal("proposal-1").rejection_reason == "duplicate document"
    audit = database.list_audit_logs("review-run")
    assert len(audit) == 2
    assert [(event["action"], event["approval_gate"]) for event in audit] == [
        ("confirmed", "human"),
        ("rejected", "human"),
    ]
    assert audit[0]["before_state"] == "proposal_pending"
    assert audit[0]["after_state"] == "proposal_confirmed"
    assert audit[1]["reason"] == "duplicate document"
    assert any("proposal-0" in message for message in output)
    assert any("proposal-1" in message for message in output)


def test_review_does_not_change_document_amount_or_financial_state(tmp_path) -> None:
    database = Database(tmp_path / "review-no-financial-change.sqlite3")
    _seed_pending_proposals(database)
    before = database.get_open_document("doc-0")

    review_pending_proposals(
        database,
        "review-run",
        actor="test-accountant",
        input_fn=lambda _: "c",
        output_fn=lambda _: None,
    )

    after = database.get_open_document("doc-0")
    assert after == before
    assert after.amount == before.amount


def test_storage_refuses_human_decision_without_atomic_audit_event(tmp_path) -> None:
    database = Database(tmp_path / "review-audit-required.sqlite3")
    _seed_pending_proposals(database)

    with pytest.raises(ValueError, match="require an audit event"):
        database.decide_proposal(
            "proposal-0",
            ProposalDecision.CONFIRMED,
            "test-accountant",
            datetime.now(timezone.utc),
        )

    assert database.get_match_proposal("proposal-0").decision is ProposalDecision.PENDING
    assert database.list_audit_logs("review-run") == []
    database.close()
