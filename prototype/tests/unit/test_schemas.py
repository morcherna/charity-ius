from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from matching_agent.schemas import (
    LineState,
    ManualReviewItem,
    ManualReviewReason,
    MatchProposal,
    OpenDocument,
    ProposalDecision,
    Run,
    RunStatus,
    StatementLine,
)


def test_valid_entities_keep_exact_money_and_declared_states() -> None:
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
    assert run.status is RunStatus.RUNNING
    assert line.state is LineState.UNMATCHED
    assert line.date == date(2026, 1, 2)
    assert line.amount == Decimal("12.34")
    assert document.state.value == "open"


def test_rejects_unmasked_tax_id_float_money_and_unknown_fields() -> None:
    valid = {
        "run_id": "run-1",
        "line_id": "line-1",
        "date": "2026-01-02",
        "amount": "12.34",
        "masked_inn": "1234567890",
        "purpose": "Synthetic payment",
    }
    with pytest.raises(ValidationError):
        StatementLine.model_validate(valid)
    valid["masked_inn"] = "MASKED-1234"
    valid["amount"] = 12.34
    with pytest.raises(ValidationError):
        StatementLine.model_validate(valid)
    valid["amount"] = "12.34"
    valid["state"] = "rule_matched"
    with pytest.raises(ValidationError):
        StatementLine.model_validate(valid)
    valid["state"] = "unmatched"
    valid["matched_document_id"] = "doc-1"
    with pytest.raises(ValidationError):
        StatementLine.model_validate(valid)
    valid.pop("matched_document_id")
    valid["unexpected"] = True
    with pytest.raises(ValidationError):
        StatementLine.model_validate(valid)


def test_proposal_constraints_and_manual_reason_are_enforced() -> None:
    proposal = MatchProposal(
        proposal_id="proposal-1",
        run_id="run-1",
        line_id="line-1",
        document_id="doc-1",
        confidence="0.80",
        reasons=["Matching project code"],
        decision="pending",
    )
    assert proposal.confidence == Decimal("0.80")
    assert proposal.decision is ProposalDecision.PENDING

    with pytest.raises(ValidationError):
        MatchProposal(
            proposal_id="proposal-2",
            run_id="run-1",
            line_id="line-1",
            document_id="doc-1",
            confidence="1.01",
            reasons=[],
        )
    with pytest.raises(ValidationError):
        MatchProposal(
            proposal_id="proposal-3",
            run_id="run-1",
            line_id="line-1",
            document_id="doc-1",
            confidence="0.90",
            reasons=["one", "two", "three", "four"],
        )
    with pytest.raises(ValidationError):
        ManualReviewItem(run_id="run-1", line_id="line-1", reason="other")
    assert ManualReviewItem(
        run_id="run-1", line_id="line-1", reason=ManualReviewReason.NO_CANDIDATE
    ).reason is ManualReviewReason.NO_CANDIDATE
