from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from matching_agent.storage import Database


_SENSITIVE_KEYS = {
    "api_key",
    "authorization",
    "inn",
    "masked_inn",
    "masked_counterparty_inn",
    "purpose",
    "secret",
    "token",
}
_SENSITIVE_TEXT = re.compile(
    r"sk-ant-[A-Za-z0-9_-]+|(?<!\d)\d{10}(?:\d{2})?(?!\d)|"
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    re.IGNORECASE,
)


def _mask_value(value: Any, key: str | None = None) -> Any:
    if key and any(sensitive in key.lower() for sensitive in _SENSITIVE_KEYS):
        return "[MASKED]"
    if isinstance(value, dict):
        return {str(k): _mask_value(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask_value(item) for item in value]
    if isinstance(value, str):
        return _SENSITIVE_TEXT.sub("[MASKED]", value)
    return value


def _masked_json(value: dict[str, Any]) -> str:
    return json.dumps(_mask_value(value), sort_keys=True, ensure_ascii=True)


def _masked_summary(summary: str) -> str:
    return _SENSITIVE_TEXT.sub("[MASKED]", summary)[:500]


def _timestamp(value: datetime | None) -> str:
    return (value or datetime.now(timezone.utc)).isoformat()


class AuditLogger:
    def __init__(self, database: Database) -> None:
        self._database = database

    def log_tool_call(
        self,
        *,
        run_id: str,
        line_id: str | None,
        step: str,
        tool: str,
        args: dict[str, Any],
        result_summary: str,
        guardrail: str,
        duration_ms: int,
        model: str = "not_used",
        prompt_version: str | None = None,
        rules_version: str = "rules-v1",
        ts: datetime | None = None,
    ) -> int:
        if not run_id or not step or not tool or not result_summary or not guardrail:
            raise ValueError("tool-call log requires run, step, tool, result, and guardrail")
        if duration_ms < 0:
            raise ValueError("duration_ms cannot be negative")
        event = {
            "run_id": run_id,
            "line_id": line_id,
            "step": step,
            "tool": tool,
            "args_masked": _masked_json(args),
            "result_summary": _masked_summary(result_summary),
            "guardrail": guardrail,
            "model": model,
            "prompt_version": prompt_version,
            "rules_version": rules_version,
            "duration_ms": duration_ms,
            "ts": _timestamp(ts),
        }
        return self._database.append_tool_call_log(event)

    def log_human_decision(
        self,
        *,
        run_id: str,
        line_id: str,
        proposal_id: str,
        actor: str,
        action: str,
        reason: str | None,
        before_state: str,
        after_state: str,
        ts: datetime | None = None,
    ) -> int:
        event = self.prepare_human_decision_event(
            run_id=run_id,
            line_id=line_id,
            proposal_id=proposal_id,
            actor=actor,
            action=action,
            reason=reason,
            before_state=before_state,
            after_state=after_state,
            ts=ts,
        )
        return self._database.append_audit_log(event)

    def prepare_human_decision_event(
        self,
        *,
        run_id: str,
        line_id: str,
        proposal_id: str,
        actor: str,
        action: str,
        reason: str | None,
        before_state: str,
        after_state: str,
        ts: datetime | None = None,
    ) -> dict[str, Any]:
        if action not in {"confirmed", "rejected"}:
            raise ValueError("human decision action must be confirmed or rejected")
        if action == "rejected" and not reason:
            raise ValueError("rejected human decisions require a reason")
        if not all((run_id, line_id, proposal_id, actor, before_state, after_state)):
            raise ValueError("human decision log is missing a required field")
        event = {
            "run_id": run_id,
            "line_id": line_id,
            "step": "human_decision",
            "tool": None,
            "args_masked": _masked_json({"proposal_id": proposal_id, "reason": reason}),
            "result_summary": f"Proposal {action}",
            "guardrail": "human-only",
            "model": "not_used",
            "prompt_version": None,
            "rules_version": "rules-v1",
            "duration_ms": 0,
            "ts": _timestamp(ts),
            "actor": actor,
            "action": action,
            "proposal_id": proposal_id,
            "reason": _masked_summary(reason or ""),
            "before_state": before_state,
            "after_state": after_state,
            "approval_gate": "human",
        }
        return event
