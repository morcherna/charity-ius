from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.client import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from matching_agent.audit import AuditLogger
from matching_agent.guardrails import (
    evaluate_response,
    is_suspicious_text,
    validate_model_response,
    validate_tool_arguments,
)
from matching_agent.model_client import AnthropicModelClient, DeterministicModelClient
from matching_agent.rules import match_deterministically
from matching_agent.schemas import (
    DocumentState,
    LineState,
    ManualReviewReason,
    OpenDocument,
    Run,
    StatementLine,
)
from matching_agent.storage import Database


class RunBudget:
    def __init__(
        self,
        *,
        calls_per_line: int,
        lines_per_run: int,
        run_timeout_seconds: float,
        clock=time.monotonic,
    ) -> None:
        if calls_per_line < 1 or lines_per_run < 1 or run_timeout_seconds <= 0:
            raise ValueError("run budget limits must be positive")
        self.calls_per_line = calls_per_line
        self.lines_per_run = lines_per_run
        self.run_timeout_seconds = run_timeout_seconds
        self._clock = clock
        self._started_at = clock()
        self._registered_lines: set[str] = set()
        self._calls_by_line: dict[str, int] = {}
        self.exhaustion_reason: str | None = None

    @property
    def remaining_seconds(self) -> float:
        return max(
            0.0,
            self.run_timeout_seconds - (self._clock() - self._started_at),
        )

    def register_line(self, line_id: str) -> bool:
        if line_id in self._registered_lines:
            return True
        if self.remaining_seconds <= 0:
            self.exhaustion_reason = "run_timeout"
            return False
        if len(self._registered_lines) >= self.lines_per_run:
            self.exhaustion_reason = "line_limit"
            return False
        self._registered_lines.add(line_id)
        self._calls_by_line[line_id] = 0
        return True

    def consume_call(self, line_id: str) -> bool:
        if not self.register_line(line_id):
            return False
        if self.remaining_seconds <= 0:
            self.exhaustion_reason = "run_timeout"
            return False
        if self._calls_by_line[line_id] >= self.calls_per_line:
            self.exhaustion_reason = "calls_per_line"
            return False
        self._calls_by_line[line_id] += 1
        return True


_SERVER_MODULES = {
    "statement": "matching_agent.mcp_servers.statement",
    "ledger": "matching_agent.mcp_servers.ledger",
    "proposals": "matching_agent.mcp_servers.proposals",
}


class MCPProtocolError(RuntimeError):
    pass


class MCPServerProcess:
    def __init__(
        self,
        server_name: str,
        database_path: str | Path,
        allowed_lines: set[tuple[str, str]] | None = None,
    ) -> None:
        if server_name not in _SERVER_MODULES:
            raise ValueError(f"unknown MCP server: {server_name}")
        self.server_name = server_name
        self.database_path = str(database_path)
        self.allowed_lines = allowed_lines or set()
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self.calls_attempted = 0

    async def __aenter__(self) -> MCPServerProcess:
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()
        environment = os.environ.copy()
        environment.pop("ANTHROPIC_API_KEY", None)
        environment["MATCHING_AGENT_DB_PATH"] = self.database_path
        environment["MATCHING_AGENT_ALLOWED_LINES"] = json.dumps(
            sorted([list(item) for item in self.allowed_lines])
        )
        source_root = str(Path(__file__).resolve().parents[1])
        current_pythonpath = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (source_root, current_pythonpath) if part
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", _SERVER_MODULES[self.server_name]],
            env=environment,
            cwd=Path(__file__).resolve().parents[2],
        )
        read_stream, write_stream = await self._stack.enter_async_context(
            stdio_client(parameters)
        )
        self._session = await self._stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await self._session.initialize()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool | None:
        if self._stack is None:
            return None
        return await self._stack.__aexit__(exc_type, exc, traceback)

    async def call_raw(self, name: str, arguments: dict[str, Any]) -> Any:
        if self._session is None:
            raise RuntimeError("MCP server process has not been started")
        self.calls_attempted += 1
        return await self._session.call_tool(name, arguments)


def _result_text(result: Any) -> str:
    return "; ".join(
        entry.text for entry in getattr(result, "content", []) if hasattr(entry, "text")
    )


def _decode_result(result: Any) -> Any:
    if result.is_error:
        raise MCPProtocolError(_result_text(result) or "MCP server returned an error")
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        return structured
    text = _result_text(result)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _result_summary(value: Any) -> str:
    if isinstance(value, list):
        return f"returned {len(value)} item(s)"
    if isinstance(value, dict):
        return f"returned fields: {', '.join(sorted(value))}"
    return f"returned {type(value).__name__}"


async def _invoke_tool(
    client: MCPServerProcess,
    audit: AuditLogger,
    *,
    run_id: str,
    line_id: str | None,
    step: str,
    tool: str,
    arguments: dict[str, Any],
    model: str = "not_used",
) -> Any:
    started = time.perf_counter()
    try:
        validate_tool_arguments(tool, arguments)
        response = await client.call_raw(tool, arguments)
        value = _decode_result(response)
    except asyncio.CancelledError:
        audit.log_tool_call(
            run_id=run_id,
            line_id=line_id,
            step=step,
            tool=tool,
            args=arguments,
            result_summary="tool call cancelled by run timeout",
            guardrail="error",
            duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
            model=model,
        )
        raise
    except Exception as error:
        audit.log_tool_call(
            run_id=run_id,
            line_id=line_id,
            step=step,
            tool=tool,
            args=arguments,
            result_summary=f"{type(error).__name__}: {error}",
            guardrail="blocked" if isinstance(error, (PermissionError, ValueError)) else "error",
            duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
            model=model,
        )
        raise
    audit.log_tool_call(
        run_id=run_id,
        line_id=line_id,
        step=step,
        tool=tool,
        args=arguments,
        result_summary=_result_summary(value),
        guardrail="passed",
        duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
        model=model,
    )
    return value


def _parse_inputs(
    statement: dict[str, Any], documents: list[dict[str, Any]]
) -> tuple[str, list[StatementLine], list[OpenDocument]]:
    run_id = statement.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("statement run_id is required")
    raw_lines = statement.get("lines")
    if not isinstance(raw_lines, list):
        raise ValueError("statement lines must be a list")
    lines = [
        StatementLine.model_validate({**raw_line, "run_id": raw_line.get("run_id", run_id)})
        for raw_line in raw_lines
    ]
    if any(line.run_id != run_id for line in lines):
        raise ValueError("every statement line must belong to statement run_id")
    if len({line.line_id for line in lines}) != len(lines):
        raise ValueError("statement line ids must be unique within the run")
    parsed_documents = [OpenDocument.model_validate(document) for document in documents]
    if len({document.document_id for document in parsed_documents}) != len(parsed_documents):
        raise ValueError("document ids must be unique")
    return run_id, lines, parsed_documents


def _tool_document(value: dict[str, Any]) -> OpenDocument:
    return OpenDocument.model_validate({**value, "state": DocumentState.OPEN.value})


async def run_matching(
    statement: dict[str, Any],
    documents: list[dict[str, Any]],
    database_path: str | Path,
    *,
    model_client: Any | None = None,
    agent_enabled: bool = True,
    budget: RunBudget | None = None,
) -> dict[str, Any]:
    run_id, lines, parsed_documents = _parse_inputs(statement, documents)
    database = Database(database_path)
    run = Run(
        run_id=run_id,
        started_at=datetime.now(timezone.utc),
        agent_enabled=agent_enabled,
    )
    database.create_run(run)
    for line in lines:
        database.add_statement_line(line)
    for document in parsed_documents:
        database.add_open_document(document)

    rule_matches: dict[str, str] = {}
    suspicious_lines: set[tuple[str, str]] = set()
    safe_unmatched_lines: list[StatementLine] = []
    for line in lines:
        match = match_deterministically(line, parsed_documents)
        if match.document is not None:
            database.transition_statement_line(
                run_id, line.line_id, LineState.RULE_MATCHED, match.document.document_id
            )
            rule_matches[line.line_id] = match.document.document_id
        elif is_suspicious_text(line.purpose):
            suspicious_lines.add((run_id, line.line_id))
        else:
            safe_unmatched_lines.append(line)

    limits = _load_limits()
    run_budget = budget or RunBudget(
        calls_per_line=limits["calls_per_line"],
        lines_per_run=limits["lines_per_run"],
        run_timeout_seconds=limits["run_timeout_seconds"],
    )
    line_positions = {line.line_id: index for index, line in enumerate(lines)}
    eligible_lines: set[tuple[str, str]] = set()
    limited_lines: set[str] = set()
    if agent_enabled:
        for line in safe_unmatched_lines:
            if (
                line_positions[line.line_id] < run_budget.lines_per_run
                and run_budget.register_line(line.line_id)
            ):
                eligible_lines.add((run_id, line.line_id))
            else:
                limited_lines.add(line.line_id)
    else:
        limited_lines.update(line.line_id for line in safe_unmatched_lines)

    model = model_client
    if agent_enabled and model is None:
        selected_model = os.environ.get("MATCHING_AGENT_MODEL", "deterministic").casefold()
        if selected_model == "anthropic":
            model = AnthropicModelClient()
        elif selected_model == "deterministic":
            model = DeterministicModelClient()
        else:
            raise ValueError(
                "MATCHING_AGENT_MODEL must be 'deterministic' or 'anthropic'"
            )
    model_label = (
        "anthropic"
        if isinstance(model, AnthropicModelClient)
        else "deterministic_simulator"
        if isinstance(model, DeterministicModelClient)
        else "custom_model"
        if model is not None
        else "not_used"
    )
    audit = AuditLogger(database)
    server_contexts = AsyncExitStack()
    model_line_ids: list[str] = []
    model_errors: list[dict[str, str]] = []

    async def invoke_for_line(
        client: MCPServerProcess,
        *,
        line_id: str,
        step: str,
        tool: str,
        arguments: dict[str, Any],
    ) -> tuple[bool, Any]:
        if not run_budget.consume_call(line_id):
            return False, None
        remaining = run_budget.remaining_seconds
        if remaining <= 0:
            return False, None
        try:
            value = await asyncio.wait_for(
                _invoke_tool(
                    client,
                    audit,
                    run_id=run_id,
                    line_id=line_id,
                    step=step,
                    tool=tool,
                    arguments=arguments,
                    model=model_label,
                ),
                timeout=remaining,
            )
        except asyncio.TimeoutError:
            run_budget.exhaustion_reason = "run_timeout"
            return False, None
        return True, value

    async def flag_manual(line_id: str, reason: ManualReviewReason) -> None:
        await _invoke_tool(
            proposal_client,
            audit,
            run_id=run_id,
            line_id=line_id,
            step="manual_review",
            tool="flag_for_manual_review",
            arguments={
                "run_id": run_id,
                "line_id": line_id,
                "reason": reason.value,
            },
            model=model_label,
        )

    try:
        statement_client = await server_contexts.enter_async_context(
            MCPServerProcess("statement", database_path, eligible_lines)
        )
        ledger_client = await server_contexts.enter_async_context(
            MCPServerProcess("ledger", database_path)
        )
        proposal_client = await server_contexts.enter_async_context(
            MCPServerProcess("proposals", database_path)
        )

        unmatched = []
        if eligible_lines:
            unmatched = await _invoke_tool(
                statement_client,
                audit,
                run_id=run_id,
                line_id=None,
                step="load_unmatched_lines",
                tool="list_unmatched_lines",
                arguments={"run_id": run_id},
                model=model_label,
            )

        for line_id in sorted(suspicious_lines):
            _, current_line_id = line_id
            await flag_manual(current_line_id, ManualReviewReason.SUSPICIOUS_TEXT)
        for line_id in sorted(limited_lines):
            await flag_manual(line_id, ManualReviewReason.NO_CANDIDATE)

        async def flag_remaining(start_index: int) -> None:
            for remaining_line in unmatched[start_index:]:
                await flag_manual(
                    remaining_line["line_id"], ManualReviewReason.NO_CANDIDATE
                )

        for index, listed_line in enumerate(unmatched):
            line_id = listed_line["line_id"]
            line_call_ok, line_data = await invoke_for_line(
                statement_client,
                line_id=line_id,
                step="load_statement_line",
                tool="get_statement_line",
                arguments={"run_id": run_id, "line_id": line_id},
            )
            if not line_call_ok:
                await flag_remaining(index)
                break
            line = StatementLine.model_validate(line_data)
            document_call_ok, found = await invoke_for_line(
                ledger_client,
                line_id=line_id,
                step="search_open_documents",
                tool="find_open_documents",
                arguments={"run_id": run_id, "line_id": line_id},
            )
            if not document_call_ok:
                await flag_remaining(index)
                break
            found_documents = [_tool_document(item) for item in found]
            remaining_seconds = run_budget.remaining_seconds
            if remaining_seconds <= 0:
                model_errors.append({"line_id": line_id, "error": "run_timeout"})
                await flag_remaining(index)
                break
            model_line_ids.append(line_id)
            try:
                raw_response = await asyncio.wait_for(
                    asyncio.to_thread(model.complete, line, found_documents),
                    timeout=remaining_seconds,
                )
            except asyncio.TimeoutError:
                model_errors.append({"line_id": line_id, "error": "run_timeout"})
                await flag_remaining(index)
                break
            except Exception as error:
                model_errors.append({"line_id": line_id, "error": type(error).__name__})
                await flag_remaining(index)
                break
            try:
                response = validate_model_response(raw_response)
                decision = evaluate_response(line, found_documents, response)
            except ValueError:
                response = None
                decision = None

            if decision is not None and decision.accepted:
                database.save_scored_candidates(
                    run_id,
                    line_id,
                    [
                        {
                            "document_id": candidate.document_id,
                            "confidence": str(candidate.confidence),
                            "reasons": candidate.reasons,
                        }
                        for candidate in response.candidates
                    ],
                )
                candidate = decision.candidate
                if candidate is None:
                    raise RuntimeError("accepted guardrail result has no candidate")
                proposal_call_ok, _ = await invoke_for_line(
                    proposal_client,
                    line_id=line_id,
                    step="create_proposal",
                    tool="create_match_proposal",
                    arguments={
                        "run_id": run_id,
                        "line_id": line_id,
                        "document_id": candidate.document_id,
                        "confidence": float(candidate.confidence),
                        "reasons": candidate.reasons,
                    },
                )
                if not proposal_call_ok:
                    await flag_manual(line_id, ManualReviewReason.NO_CANDIDATE)
            else:
                reason = (
                    decision.manual_reason
                    if decision is not None and decision.manual_reason is not None
                    else ManualReviewReason.NO_CANDIDATE
                )
                await flag_manual(line_id, reason)
        database.update_run_status(run_id, "completed")
        tool_call_count = sum(
            client.calls_attempted
            for client in (statement_client, ledger_client, proposal_client)
        )
        logged_tool_call_count = len(database.list_tool_call_logs(run_id))
        return {
            "run_id": run_id,
            "rule_matches": rule_matches,
            "agent_enabled": agent_enabled,
            "model_line_ids": model_line_ids,
            "model_errors": model_errors,
            "proposals": [
                proposal.model_dump(mode="json")
                for proposal in database.list_match_proposals(run_id)
            ],
            "manual_review": [
                item.model_dump(mode="json")
                for item in database.list_manual_review_items(run_id)
            ],
            "tool_call_count": tool_call_count,
            "logged_tool_call_count": logged_tool_call_count,
        }
    except Exception:
        database.update_run_status(run_id, "stopped")
        raise
    finally:
        await server_contexts.aclose()
        database.close()


def _load_limits() -> dict[str, int | float]:
    manifest_path = Path(__file__).resolve().parents[2] / "mcp" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    limits = manifest.get("limits", {})
    return {
        "calls_per_line": int(limits.get("calls_per_line", 8)),
        "lines_per_run": int(limits.get("lines_per_run", 200)),
        "run_timeout_seconds": float(limits.get("run_timeout_seconds", 20)),
    }
