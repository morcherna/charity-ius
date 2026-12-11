from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from matching_agent.schemas import (
    DocumentState,
    LineState,
    ManualReviewItem,
    MatchProposal,
    OpenDocument,
    ProposalDecision,
    Run,
    StatementLine,
)


_SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'stopped')),
    agent_enabled INTEGER NOT NULL CHECK (agent_enabled IN (0, 1))
);

CREATE TABLE IF NOT EXISTS statement_lines (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    line_id TEXT NOT NULL,
    date TEXT NOT NULL,
    amount TEXT NOT NULL,
    masked_inn TEXT NOT NULL,
    purpose TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN (
        'unmatched', 'rule_matched', 'proposal_pending', 'manual_review',
        'proposal_confirmed', 'proposal_rejected'
    )),
    matched_document_id TEXT,
    PRIMARY KEY (run_id, line_id)
);

CREATE TABLE IF NOT EXISTS open_documents (
    document_id TEXT PRIMARY KEY,
    document_type TEXT NOT NULL,
    number TEXT NOT NULL,
    date TEXT NOT NULL,
    amount TEXT NOT NULL,
    masked_counterparty_inn TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('open', 'closed'))
);

CREATE TABLE IF NOT EXISTS match_proposals (
    proposal_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    line_id TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES open_documents(document_id),
    confidence TEXT NOT NULL,
    reasons TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('pending', 'confirmed', 'rejected')),
    decision_actor TEXT,
    decision_at TEXT,
    rejection_reason TEXT,
    FOREIGN KEY (run_id, line_id) REFERENCES statement_lines(run_id, line_id)
);

CREATE TABLE IF NOT EXISTS search_context_runs (
    run_id TEXT NOT NULL,
    line_id TEXT NOT NULL,
    searched_at TEXT NOT NULL,
    PRIMARY KEY (run_id, line_id),
    FOREIGN KEY (run_id, line_id) REFERENCES statement_lines(run_id, line_id)
);

CREATE TABLE IF NOT EXISTS search_contexts (
    run_id TEXT NOT NULL,
    line_id TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES open_documents(document_id),
    PRIMARY KEY (run_id, line_id, document_id),
    FOREIGN KEY (run_id, line_id) REFERENCES search_context_runs(run_id, line_id)
);

CREATE TABLE IF NOT EXISTS score_context_runs (
    run_id TEXT NOT NULL,
    line_id TEXT NOT NULL,
    scored_at TEXT NOT NULL,
    PRIMARY KEY (run_id, line_id),
    FOREIGN KEY (run_id, line_id) REFERENCES statement_lines(run_id, line_id)
);

CREATE TABLE IF NOT EXISTS candidate_scores (
    run_id TEXT NOT NULL,
    line_id TEXT NOT NULL,
    rank INTEGER NOT NULL,
    document_id TEXT NOT NULL REFERENCES open_documents(document_id),
    confidence TEXT NOT NULL,
    reasons TEXT NOT NULL,
    PRIMARY KEY (run_id, line_id, document_id),
    FOREIGN KEY (run_id, line_id) REFERENCES score_context_runs(run_id, line_id)
);

CREATE TABLE IF NOT EXISTS manual_review_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    line_id TEXT NOT NULL,
    reason TEXT NOT NULL CHECK (reason IN (
        'ambiguous', 'no_candidate', 'low_confidence', 'suspicious_text', 'amount_mismatch'
    )),
    UNIQUE (run_id, line_id),
    FOREIGN KEY (run_id, line_id) REFERENCES statement_lines(run_id, line_id)
);

CREATE TABLE IF NOT EXISTS tool_call_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    line_id TEXT,
    step TEXT NOT NULL,
    tool TEXT NOT NULL,
    args_masked TEXT NOT NULL,
    result_summary TEXT NOT NULL,
    guardrail TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT,
    rules_version TEXT NOT NULL,
    duration_ms INTEGER NOT NULL CHECK (duration_ms >= 0),
    ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    line_id TEXT,
    step TEXT NOT NULL,
    tool TEXT,
    args_masked TEXT NOT NULL,
    result_summary TEXT NOT NULL,
    guardrail TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT,
    rules_version TEXT NOT NULL,
    duration_ms INTEGER NOT NULL CHECK (duration_ms >= 0),
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    proposal_id TEXT,
    reason TEXT,
    before_state TEXT,
    after_state TEXT,
    approval_gate TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS tool_call_log_no_update
BEFORE UPDATE ON tool_call_log
BEGIN
    SELECT RAISE(ABORT, 'tool_call_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS tool_call_log_no_delete
BEFORE DELETE ON tool_call_log
BEGIN
    SELECT RAISE(ABORT, 'tool_call_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;
"""

_LINE_TRANSITIONS = {
    LineState.UNMATCHED: {
        LineState.RULE_MATCHED,
        LineState.PROPOSAL_PENDING,
        LineState.MANUAL_REVIEW,
    },
    LineState.PROPOSAL_PENDING: {
        LineState.PROPOSAL_CONFIRMED,
        LineState.PROPOSAL_REJECTED,
    },
}


def _model_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


class Database:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.executescript(_SCHEMA)

    def close(self) -> None:
        self._connection.close()

    def create_run(self, run: Run) -> None:
        self._connection.execute(
            "INSERT INTO runs (run_id, started_at, status, agent_enabled) VALUES (?, ?, ?, ?)",
            (run.run_id, run.started_at.isoformat(), run.status.value, int(run.agent_enabled)),
        )
        self._connection.commit()

    def get_run(self, run_id: str) -> Run:
        row = self._connection.execute(
            "SELECT * FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown run_id: {run_id}")
        return Run(
            run_id=row["run_id"],
            started_at=datetime.fromisoformat(row["started_at"]),
            status=row["status"],
            agent_enabled=bool(row["agent_enabled"]),
        )

    def update_run_status(self, run_id: str, status: str) -> None:
        if status not in {"running", "completed", "stopped"}:
            raise ValueError(f"invalid run status: {status}")
        cursor = self._connection.execute(
            "UPDATE runs SET status = ? WHERE run_id = ?", (status, run_id)
        )
        if cursor.rowcount != 1:
            raise KeyError(f"unknown run_id: {run_id}")
        self._connection.commit()

    def add_statement_line(self, line: StatementLine) -> None:
        self._connection.execute(
            """INSERT INTO statement_lines
               (run_id, line_id, date, amount, masked_inn, purpose, state, matched_document_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                line.run_id,
                line.line_id,
                line.date.isoformat(),
                str(line.amount),
                line.masked_inn,
                line.purpose,
                line.state.value,
                line.matched_document_id,
            ),
        )
        self._connection.commit()

    def get_statement_line(self, run_id: str, line_id: str) -> StatementLine:
        row = self._connection.execute(
            "SELECT * FROM statement_lines WHERE run_id = ? AND line_id = ?",
            (run_id, line_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown statement line: {run_id}/{line_id}")
        return StatementLine(
            run_id=row["run_id"],
            line_id=row["line_id"],
            date=row["date"],
            amount=Decimal(row["amount"]),
            masked_inn=row["masked_inn"],
            purpose=row["purpose"],
            state=row["state"],
            matched_document_id=row["matched_document_id"],
        )

    def list_statement_lines(
        self, run_id: str, state: LineState | None = None
    ) -> list[StatementLine]:
        if state is None:
            rows = self._connection.execute(
                "SELECT * FROM statement_lines WHERE run_id = ? ORDER BY line_id",
                (run_id,),
            ).fetchall()
        else:
            rows = self._connection.execute(
                "SELECT * FROM statement_lines WHERE run_id = ? AND state = ? ORDER BY line_id",
                (run_id, state.value),
            ).fetchall()
        return [
            self.get_statement_line(row["run_id"], row["line_id"]) for row in rows
        ]

    def transition_statement_line(
        self,
        run_id: str,
        line_id: str,
        new_state: LineState,
        matched_document_id: str | None = None,
    ) -> None:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._transition_statement_line_in_transaction(
                run_id, line_id, new_state, matched_document_id
            )
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

    def _transition_statement_line_in_transaction(
        self,
        run_id: str,
        line_id: str,
        new_state: LineState,
        matched_document_id: str | None = None,
    ) -> None:
        line = self.get_statement_line(run_id, line_id)
        if new_state not in _LINE_TRANSITIONS.get(line.state, set()):
            raise ValueError(f"invalid statement-line transition: {line.state} -> {new_state}")
        if new_state in {LineState.RULE_MATCHED, LineState.PROPOSAL_CONFIRMED}:
            if not matched_document_id:
                raise ValueError(f"{new_state.value} requires a matched document")
            document = self.get_open_document(matched_document_id)
            if document.state is not DocumentState.OPEN:
                raise ValueError("only open documents can be matched")
        elif matched_document_id is not None:
            raise ValueError(f"{new_state.value} cannot set a matched document")
        self._connection.execute(
            """UPDATE statement_lines
               SET state = ?, matched_document_id = ?
               WHERE run_id = ? AND line_id = ?""",
            (new_state.value, matched_document_id, run_id, line_id),
        )

    def add_open_document(self, document: OpenDocument) -> None:
        self._connection.execute(
            """INSERT INTO open_documents
               (document_id, document_type, number, date, amount, masked_counterparty_inn, state)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                document.document_id,
                document.document_type,
                document.number,
                document.date.isoformat(),
                str(document.amount),
                document.masked_counterparty_inn,
                document.state.value,
            ),
        )
        self._connection.commit()

    def get_open_document(self, document_id: str) -> OpenDocument:
        row = self._connection.execute(
            "SELECT * FROM open_documents WHERE document_id = ?", (document_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown document_id: {document_id}")
        return OpenDocument(
            document_id=row["document_id"],
            document_type=row["document_type"],
            number=row["number"],
            date=row["date"],
            amount=Decimal(row["amount"]),
            masked_counterparty_inn=row["masked_counterparty_inn"],
            state=row["state"],
        )

    def list_open_documents(self) -> list[OpenDocument]:
        rows = self._connection.execute(
            "SELECT document_id FROM open_documents WHERE state = 'open' ORDER BY document_id"
        ).fetchall()
        return [self.get_open_document(row["document_id"]) for row in rows]

    def add_match_proposal(self, proposal: MatchProposal) -> None:
        self._connection.execute(
            """INSERT INTO match_proposals
               (proposal_id, run_id, line_id, document_id, confidence, reasons, decision,
                decision_actor, decision_at, rejection_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                proposal.proposal_id,
                proposal.run_id,
                proposal.line_id,
                proposal.document_id,
                str(proposal.confidence),
                json.dumps(proposal.reasons),
                proposal.decision.value,
                proposal.decision_actor,
                proposal.decision_at.isoformat() if proposal.decision_at else None,
                proposal.rejection_reason,
            ),
        )
        self._connection.commit()

    def add_pending_match_proposal(self, proposal: MatchProposal) -> None:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            line = self.get_statement_line(proposal.run_id, proposal.line_id)
            if line.state is not LineState.UNMATCHED:
                raise ValueError("only unmatched lines can receive a proposal")
            self._connection.execute(
                """INSERT INTO match_proposals
                   (proposal_id, run_id, line_id, document_id, confidence, reasons, decision,
                    decision_actor, decision_at, rejection_reason)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, NULL)""",
                (
                    proposal.proposal_id,
                    proposal.run_id,
                    proposal.line_id,
                    proposal.document_id,
                    str(proposal.confidence),
                    json.dumps(proposal.reasons),
                ),
            )
            self._connection.execute(
                """UPDATE statement_lines SET state = 'proposal_pending'
                   WHERE run_id = ? AND line_id = ?""",
                (proposal.run_id, proposal.line_id),
            )
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

    def save_search_context(
        self, run_id: str, line_id: str, document_ids: list[str]
    ) -> None:
        now = datetime.now().astimezone().isoformat()
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                "DELETE FROM candidate_scores WHERE run_id = ? AND line_id = ?",
                (run_id, line_id),
            )
            self._connection.execute(
                "DELETE FROM score_context_runs WHERE run_id = ? AND line_id = ?",
                (run_id, line_id),
            )
            self._connection.execute(
                "DELETE FROM search_contexts WHERE run_id = ? AND line_id = ?",
                (run_id, line_id),
            )
            self._connection.execute(
                "INSERT OR REPLACE INTO search_context_runs (run_id, line_id, searched_at) VALUES (?, ?, ?)",
                (run_id, line_id, now),
            )
            self._connection.executemany(
                "INSERT INTO search_contexts (run_id, line_id, document_id) VALUES (?, ?, ?)",
                [(run_id, line_id, document_id) for document_id in document_ids],
            )
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

    def get_search_context(self, run_id: str, line_id: str) -> list[str] | None:
        marker = self._connection.execute(
            "SELECT 1 FROM search_context_runs WHERE run_id = ? AND line_id = ?",
            (run_id, line_id),
        ).fetchone()
        if marker is None:
            return None
        rows = self._connection.execute(
            """SELECT document_id FROM search_contexts
               WHERE run_id = ? AND line_id = ? ORDER BY document_id""",
            (run_id, line_id),
        ).fetchall()
        return [row["document_id"] for row in rows]

    def save_scored_candidates(
        self, run_id: str, line_id: str, candidates: list[dict[str, Any]]
    ) -> None:
        now = datetime.now().astimezone().isoformat()
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                "DELETE FROM candidate_scores WHERE run_id = ? AND line_id = ?",
                (run_id, line_id),
            )
            self._connection.execute(
                "INSERT OR REPLACE INTO score_context_runs (run_id, line_id, scored_at) VALUES (?, ?, ?)",
                (run_id, line_id, now),
            )
            self._connection.executemany(
                """INSERT INTO candidate_scores
                   (run_id, line_id, rank, document_id, confidence, reasons)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [
                    (
                        run_id,
                        line_id,
                        rank,
                        candidate["document_id"],
                        str(candidate["confidence"]),
                        json.dumps(candidate["reasons"]),
                    )
                    for rank, candidate in enumerate(candidates)
                ],
            )
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

    def get_scored_candidates(
        self, run_id: str, line_id: str
    ) -> list[dict[str, Any]] | None:
        marker = self._connection.execute(
            "SELECT 1 FROM score_context_runs WHERE run_id = ? AND line_id = ?",
            (run_id, line_id),
        ).fetchone()
        if marker is None:
            return None
        rows = self._connection.execute(
            """SELECT document_id, confidence, reasons FROM candidate_scores
               WHERE run_id = ? AND line_id = ? ORDER BY rank""",
            (run_id, line_id),
        ).fetchall()
        return [
            {
                "document_id": row["document_id"],
                "confidence": Decimal(row["confidence"]),
                "reasons": json.loads(row["reasons"]),
            }
            for row in rows
        ]

    def get_match_proposal(self, proposal_id: str) -> MatchProposal:
        row = self._connection.execute(
            "SELECT * FROM match_proposals WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown proposal_id: {proposal_id}")
        return MatchProposal(
            proposal_id=row["proposal_id"],
            run_id=row["run_id"],
            line_id=row["line_id"],
            document_id=row["document_id"],
            confidence=Decimal(row["confidence"]),
            reasons=json.loads(row["reasons"]),
            decision=row["decision"],
            decision_actor=row["decision_actor"],
            decision_at=row["decision_at"],
            rejection_reason=row["rejection_reason"],
        )

    def list_match_proposals(self, run_id: str, decision: ProposalDecision | None = None) -> list[MatchProposal]:
        if decision is None:
            rows = self._connection.execute(
                "SELECT proposal_id FROM match_proposals WHERE run_id = ? ORDER BY proposal_id",
                (run_id,),
            ).fetchall()
        else:
            rows = self._connection.execute(
                "SELECT proposal_id FROM match_proposals WHERE run_id = ? AND decision = ? ORDER BY proposal_id",
                (run_id, decision.value),
            ).fetchall()
        return [self.get_match_proposal(row["proposal_id"]) for row in rows]

    def decide_proposal(
        self,
        proposal_id: str,
        decision: ProposalDecision,
        actor: str,
        decided_at: datetime,
        rejection_reason: str | None = None,
        *,
        audit_event: dict[str, Any] | None = None,
    ) -> MatchProposal:
        if decision is ProposalDecision.PENDING:
            raise ValueError("a pending proposal cannot be a new decision")
        if audit_event is None:
            raise ValueError("human proposal decisions require an audit event")
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            proposal = self.get_match_proposal(proposal_id)
            if proposal.decision is not ProposalDecision.PENDING:
                raise ValueError("proposal already has a decision")
            updated = proposal.model_copy(
                update={
                    "decision": decision,
                    "decision_actor": actor,
                    "decision_at": decided_at,
                    "rejection_reason": rejection_reason,
                }
            )
            updated = MatchProposal.model_validate(updated.model_dump())
            line_state = (
                LineState.PROPOSAL_CONFIRMED
                if decision is ProposalDecision.CONFIRMED
                else LineState.PROPOSAL_REJECTED
            )
            self._transition_statement_line_in_transaction(
                proposal.run_id,
                proposal.line_id,
                line_state,
                proposal.document_id if decision is ProposalDecision.CONFIRMED else None,
            )
            expected_audit_fields = {
                "run_id": proposal.run_id,
                "line_id": proposal.line_id,
                "proposal_id": proposal.proposal_id,
                "actor": actor,
                "action": decision.value,
                "before_state": "proposal_pending",
                "after_state": line_state.value,
                "approval_gate": "human",
            }
            if any(
                audit_event.get(field) != value
                for field, value in expected_audit_fields.items()
            ):
                raise ValueError("audit event does not describe this proposal decision")
            self._connection.execute(
                """UPDATE match_proposals
                   SET decision = ?, decision_actor = ?, decision_at = ?, rejection_reason = ?
                   WHERE proposal_id = ? AND decision = 'pending'""",
                (
                    updated.decision.value,
                    updated.decision_actor,
                    updated.decision_at.isoformat(),
                    updated.rejection_reason,
                    proposal_id,
                ),
            )
            self._insert_audit_log(audit_event)
            self._connection.commit()
            return updated
        except Exception:
            self._connection.rollback()
            raise

    def add_manual_review_item(self, item: ManualReviewItem) -> None:
        self._connection.execute(
            "INSERT INTO manual_review_items (run_id, line_id, reason) VALUES (?, ?, ?)",
            (item.run_id, item.line_id, item.reason.value),
        )
        self._connection.commit()

    def add_manual_review_and_transition(self, item: ManualReviewItem) -> None:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            line = self.get_statement_line(item.run_id, item.line_id)
            if line.state is not LineState.UNMATCHED:
                raise ValueError("only unmatched lines can enter manual review")
            self._connection.execute(
                "INSERT INTO manual_review_items (run_id, line_id, reason) VALUES (?, ?, ?)",
                (item.run_id, item.line_id, item.reason.value),
            )
            self._connection.execute(
                """UPDATE statement_lines SET state = 'manual_review'
                   WHERE run_id = ? AND line_id = ?""",
                (item.run_id, item.line_id),
            )
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

    def list_manual_review_items(self, run_id: str) -> list[ManualReviewItem]:
        rows = self._connection.execute(
            "SELECT run_id, line_id, reason FROM manual_review_items WHERE run_id = ? ORDER BY item_id",
            (run_id,),
        ).fetchall()
        return [ManualReviewItem(**_model_dict(row)) for row in rows]

    def append_tool_call_log(self, event: dict[str, Any]) -> int:
        cursor = self._connection.execute(
            """INSERT INTO tool_call_log
               (run_id, line_id, step, tool, args_masked, result_summary, guardrail, model,
                prompt_version, rules_version, duration_ms, ts)
               VALUES (:run_id, :line_id, :step, :tool, :args_masked, :result_summary,
                :guardrail, :model, :prompt_version, :rules_version, :duration_ms, :ts)""",
            event,
        )
        self._connection.commit()
        return int(cursor.lastrowid)

    def append_audit_log(self, event: dict[str, Any]) -> int:
        record_id = self._insert_audit_log(event)
        self._connection.commit()
        return record_id

    def _insert_audit_log(self, event: dict[str, Any]) -> int:
        cursor = self._connection.execute(
            """INSERT INTO audit_log
               (run_id, line_id, step, tool, args_masked, result_summary, guardrail, model,
                prompt_version, rules_version, duration_ms, ts, actor, action, proposal_id,
                reason, before_state, after_state, approval_gate)
               VALUES (:run_id, :line_id, :step, :tool, :args_masked, :result_summary,
                :guardrail, :model, :prompt_version, :rules_version, :duration_ms, :ts,
                :actor, :action, :proposal_id, :reason, :before_state, :after_state,
                :approval_gate)""",
            event,
        )
        return int(cursor.lastrowid)

    def list_tool_call_logs(self, run_id: str) -> list[dict[str, Any]]:
        return self._list_events("tool_call_log", run_id)

    def list_audit_logs(self, run_id: str) -> list[dict[str, Any]]:
        return self._list_events("audit_log", run_id)

    def _list_events(self, table: str, run_id: str) -> list[dict[str, Any]]:
        if table not in {"tool_call_log", "audit_log"}:
            raise ValueError("unsupported event table")
        rows = self._connection.execute(
            f"SELECT * FROM {table} WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
        return [dict(row) for row in rows]
