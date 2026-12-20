from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from mcp.server import MCPServer

from matching_agent.guardrails import evaluate_response, validate_model_response
from matching_agent.mcp_servers._common import database_from_environment
from matching_agent.schemas import (
    ManualReviewItem,
    ManualReviewReason,
    MatchProposal,
    ProposalDecision,
)
from matching_agent.storage import Database


class ProposalTools:
    def __init__(self, database: Database) -> None:
        self._database = database

    def create_match_proposal(
        self,
        run_id: str,
        line_id: str,
        document_id: str,
        confidence: float,
        reasons: list[str],
    ) -> dict[str, str]:
        searched_ids = self._database.get_search_context(run_id, line_id)
        scored_candidates = self._database.get_scored_candidates(run_id, line_id)
        if searched_ids is None or scored_candidates is None:
            raise ValueError("proposal search or score context is missing or stale")
        if any(candidate["document_id"] not in searched_ids for candidate in scored_candidates):
            raise ValueError("scored candidate is not in the saved search context")

        line = self._database.get_statement_line(run_id, line_id)
        documents = [
            self._database.get_open_document(candidate_id)
            for candidate_id in searched_ids
        ]
        response = validate_model_response({"candidates": scored_candidates})
        decision = evaluate_response(line, documents, response)
        if not decision.accepted:
            reason = decision.manual_reason.value if decision.manual_reason else "unknown"
            raise ValueError(f"proposal rejected by guardrail: {reason}")
        candidate = decision.candidate
        if candidate is None:
            raise ValueError("proposal candidate was not available after validation")
        if candidate.document_id != document_id:
            raise ValueError("proposal document does not match the verified top candidate")
        if candidate.confidence != Decimal(str(confidence)):
            raise ValueError("proposal confidence does not match the verified score")
        if candidate.reasons != reasons:
            raise ValueError("proposal reasons do not match the verified score")

        proposal = MatchProposal(
            proposal_id=str(uuid4()),
            run_id=run_id,
            line_id=line_id,
            document_id=document_id,
            confidence=candidate.confidence,
            reasons=candidate.reasons,
            decision=ProposalDecision.PENDING,
        )
        self._database.add_pending_match_proposal(proposal)
        return {"proposal_id": proposal.proposal_id, "state": "pending"}

    def flag_for_manual_review(
        self, run_id: str, line_id: str, reason: ManualReviewReason
    ) -> dict[str, str]:
        item = ManualReviewItem(run_id=run_id, line_id=line_id, reason=reason)
        self._database.add_manual_review_and_transition(item)
        return {"line_id": line_id, "state": "manual_review", "reason": item.reason.value}


def build_server(database: Database) -> MCPServer:
    tools = ProposalTools(database)
    server = MCPServer(name="mcp-proposals", version="0.1.0")

    @server.tool(name="create_match_proposal")
    async def create_match_proposal(
        run_id: str,
        line_id: str,
        document_id: str,
        confidence: float,
        reasons: list[str],
    ) -> dict[str, str]:
        return tools.create_match_proposal(
            run_id, line_id, document_id, confidence, reasons
        )

    @server.tool(name="flag_for_manual_review")
    async def flag_for_manual_review(
        run_id: str, line_id: str, reason: ManualReviewReason
    ) -> dict[str, str]:
        return tools.flag_for_manual_review(run_id, line_id, reason)

    return server


def main() -> None:
    database = database_from_environment()
    server = build_server(database)
    try:
        server.run(transport="stdio")
    finally:
        database.close()


if __name__ == "__main__":
    main()
