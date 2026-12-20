from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"


class LineState(str, Enum):
    UNMATCHED = "unmatched"
    RULE_MATCHED = "rule_matched"
    PROPOSAL_PENDING = "proposal_pending"
    MANUAL_REVIEW = "manual_review"
    PROPOSAL_CONFIRMED = "proposal_confirmed"
    PROPOSAL_REJECTED = "proposal_rejected"


class DocumentState(str, Enum):
    OPEN = "open"
    CLOSED = "closed"


class ProposalDecision(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class ManualReviewReason(str, Enum):
    AMBIGUOUS = "ambiguous"
    NO_CANDIDATE = "no_candidate"
    LOW_CONFIDENCE = "low_confidence"
    SUSPICIOUS_TEXT = "suspicious_text"
    AMOUNT_MISMATCH = "amount_mismatch"


def _reject_binary_float(value: Any) -> Any:
    if isinstance(value, float):
        raise ValueError("money must be supplied as an exact decimal string or Decimal")
    return value


ExactMoney = Annotated[Decimal, BeforeValidator(_reject_binary_float)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Run(StrictModel):
    run_id: str = Field(min_length=1)
    started_at: datetime
    status: RunStatus = RunStatus.RUNNING
    agent_enabled: bool = True


class StatementLine(StrictModel):
    run_id: str = Field(min_length=1)
    line_id: str = Field(min_length=1)
    date: date
    amount: ExactMoney
    masked_inn: str = Field(min_length=1)
    purpose: str
    state: LineState = LineState.UNMATCHED
    matched_document_id: str | None = None

    @model_validator(mode="after")
    def fields_are_consistent(self) -> StatementLine:
        if re.fullmatch(r"\d{10}|\d{12}", self.masked_inn):
            raise ValueError("masked_inn must not contain a complete numeric tax identifier")
        is_matched = self.state in {LineState.RULE_MATCHED, LineState.PROPOSAL_CONFIRMED}
        if is_matched != (self.matched_document_id is not None):
            raise ValueError("matched_document_id must agree with the statement-line state")
        return self


class OpenDocument(StrictModel):
    document_id: str = Field(min_length=1)
    document_type: str = Field(min_length=1)
    number: str = Field(min_length=1)
    date: date
    amount: ExactMoney
    masked_counterparty_inn: str = Field(min_length=1)
    state: DocumentState = DocumentState.OPEN

    @model_validator(mode="after")
    def inn_is_masked(self) -> OpenDocument:
        if re.fullmatch(r"\d{10}|\d{12}", self.masked_counterparty_inn):
            raise ValueError(
                "masked_counterparty_inn must not contain a complete numeric tax identifier"
            )
        return self


class MatchProposal(StrictModel):
    proposal_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    line_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    reasons: list[str] = Field(max_length=3)
    decision: ProposalDecision = ProposalDecision.PENDING
    decision_actor: str | None = None
    decision_at: datetime | None = None
    rejection_reason: str | None = None

    @model_validator(mode="after")
    def decision_metadata_is_consistent(self) -> MatchProposal:
        if self.decision is ProposalDecision.PENDING:
            if any((self.decision_actor, self.decision_at, self.rejection_reason)):
                raise ValueError("pending proposals cannot contain decision metadata")
        elif not self.decision_actor or not self.decision_at:
            raise ValueError("decided proposals require an actor and decision time")
        if self.decision is ProposalDecision.REJECTED and not self.rejection_reason:
            raise ValueError("rejected proposals require a rejection reason")
        if self.decision is ProposalDecision.CONFIRMED and self.rejection_reason:
            raise ValueError("confirmed proposals cannot have a rejection reason")
        return self


class ManualReviewItem(StrictModel):
    run_id: str = Field(min_length=1)
    line_id: str = Field(min_length=1)
    reason: ManualReviewReason
