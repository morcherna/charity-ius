from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

from matching_agent.audit import AuditLogger
from matching_agent.schemas import ProposalDecision
from matching_agent.storage import Database


InputFunction = Callable[[str], str]
OutputFunction = Callable[[str], None]


def review_pending_proposals(
    database: Database,
    run_id: str,
    *,
    actor: str,
    input_fn: InputFunction = input,
    output_fn: OutputFunction = print,
) -> list:
    if not actor.strip():
        raise ValueError("accountant actor is required")
    audit = AuditLogger(database)
    decisions = []
    proposals = database.list_match_proposals(run_id, ProposalDecision.PENDING)
    for proposal in proposals:
        line = database.get_statement_line(run_id, proposal.line_id)
        document = database.get_open_document(proposal.document_id)
        output_fn(f"Предложение: {proposal.proposal_id}")
        output_fn(
            f"Строка {line.line_id}: {line.date.isoformat()}, {line.amount}, "
            f"ИНН {line.masked_inn}; {line.purpose}"
        )
        output_fn(
            f"Документ {document.document_id}: {document.document_type} "
            f"{document.number}, сумма {document.amount}; "
            f"уверенность {proposal.confidence}"
        )
        for reason in proposal.reasons:
            output_fn(f"Причина: {reason}")

        while True:
            choice = input_fn("Решение по этому предложению [c/r]: ").strip().casefold()
            if choice == "c":
                decision = ProposalDecision.CONFIRMED
                rejection_reason = None
                break
            if choice == "r":
                decision = ProposalDecision.REJECTED
                while True:
                    rejection_reason = input_fn("Причина отклонения: ").strip()
                    if rejection_reason:
                        break
                    output_fn("Для отклонения нужно указать причину.")
                break
            output_fn("Введите c или r; массовые действия недоступны.")

        decided_at = datetime.now(timezone.utc)
        after_state = (
            "proposal_confirmed"
            if decision is ProposalDecision.CONFIRMED
            else "proposal_rejected"
        )
        audit_event = audit.prepare_human_decision_event(
            run_id=run_id,
            line_id=proposal.line_id,
            proposal_id=proposal.proposal_id,
            actor=actor,
            action=decision.value,
            reason=rejection_reason,
            before_state=line.state.value,
            after_state=after_state,
            ts=decided_at,
        )
        updated = database.decide_proposal(
            proposal.proposal_id,
            decision,
            actor,
            decided_at,
            rejection_reason,
            audit_event=audit_event,
        )
        decisions.append(updated)
        output_fn(f"Решение сохранено: {proposal.proposal_id} — {decision.value}.")
    return decisions
