from __future__ import annotations

from typing import Any

from mcp.server import MCPServer

from matching_agent.guardrails import is_suspicious_text
from matching_agent.mcp_servers._common import (
    allowed_lines_from_environment,
    database_from_environment,
)
from matching_agent.schemas import LineState
from matching_agent.storage import Database


class StatementTools:
    def __init__(
        self, database: Database, allowed_lines: set[tuple[str, str]] | None = None
    ) -> None:
        self._database = database
        self._allowed_lines = allowed_lines or set()

    def list_unmatched_lines(self, run_id: str) -> list[dict[str, str]]:
        self._database.get_run(run_id)
        result = []
        for line in self._database.list_statement_lines(run_id, LineState.UNMATCHED):
            if (run_id, line.line_id) not in self._allowed_lines:
                continue
            if is_suspicious_text(line.purpose):
                continue
            result.append(
                {
                    "line_id": line.line_id,
                    "date": line.date.isoformat(),
                    "amount": str(line.amount),
                    "masked_inn": line.masked_inn,
                    "purpose": line.purpose,
                }
            )
        return result

    def get_statement_line(self, run_id: str, line_id: str) -> dict[str, Any]:
        if (run_id, line_id) not in self._allowed_lines:
            raise PermissionError("statement line is not allowed in this agent session")
        line = self._database.get_statement_line(run_id, line_id)
        if line.state is not LineState.UNMATCHED or is_suspicious_text(line.purpose):
            raise PermissionError("statement line did not pass the agent input checks")
        return {
            "run_id": line.run_id,
            "line_id": line.line_id,
            "date": line.date.isoformat(),
            "amount": str(line.amount),
            "masked_inn": line.masked_inn,
            "purpose": line.purpose,
            "state": line.state.value,
            "matched_document_id": line.matched_document_id,
        }


def build_server(
    database: Database, allowed_lines: set[tuple[str, str]] | None = None
) -> MCPServer:
    tools = StatementTools(database, allowed_lines)
    server = MCPServer(name="mcp-statement", version="0.1.0")

    @server.tool(name="list_unmatched_lines")
    async def list_unmatched_lines(run_id: str) -> list[dict[str, str]]:
        return tools.list_unmatched_lines(run_id)

    @server.tool(name="get_statement_line")
    async def get_statement_line(run_id: str, line_id: str) -> dict[str, Any]:
        return tools.get_statement_line(run_id, line_id)

    return server


def main() -> None:
    database = database_from_environment()
    server = build_server(database, allowed_lines_from_environment())
    try:
        server.run(transport="stdio")
    finally:
        database.close()


if __name__ == "__main__":
    main()
