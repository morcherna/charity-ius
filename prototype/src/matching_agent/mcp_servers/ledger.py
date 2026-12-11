from __future__ import annotations

from typing import Any

from mcp.server import MCPServer

from matching_agent.guardrails import is_suspicious_text
from matching_agent.mcp_servers._common import database_from_environment
from matching_agent.schemas import DocumentState, LineState
from matching_agent.storage import Database


class LedgerTools:
    def __init__(self, database: Database) -> None:
        self._database = database

    def find_open_documents(self, run_id: str, line_id: str) -> list[dict[str, str]]:
        line = self._database.get_statement_line(run_id, line_id)
        if line.state is not LineState.UNMATCHED or is_suspicious_text(line.purpose):
            raise PermissionError("statement line is not eligible for document search")
        documents = self._database.list_open_documents()
        self._database.save_search_context(
            run_id, line_id, [document.document_id for document in documents]
        )
        return [self._document_fields(document) for document in documents]

    def get_document(self, document_id: str) -> dict[str, Any]:
        document = self._database.get_open_document(document_id)
        if document.state is not DocumentState.OPEN:
            raise PermissionError("only open documents can be read by the agent")
        return self._document_fields(document)

    @staticmethod
    def _document_fields(document: Any) -> dict[str, str]:
        return {
            "document_id": document.document_id,
            "document_type": document.document_type,
            "number": document.number,
            "date": document.date.isoformat(),
            "amount": str(document.amount),
            "masked_counterparty_inn": document.masked_counterparty_inn,
        }


def build_server(database: Database) -> MCPServer:
    tools = LedgerTools(database)
    server = MCPServer(name="mcp-ledger", version="0.1.0")

    @server.tool(name="find_open_documents")
    async def find_open_documents(run_id: str, line_id: str) -> list[dict[str, str]]:
        return tools.find_open_documents(run_id, line_id)

    @server.tool(name="get_document")
    async def get_document(document_id: str) -> dict[str, Any]:
        return tools.get_document(document_id)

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
