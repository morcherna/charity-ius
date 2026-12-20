import asyncio
from datetime import datetime, timezone

from matching_agent.mcp_servers.ledger import LedgerTools, build_server
from matching_agent.schemas import OpenDocument, Run, StatementLine
from matching_agent.storage import Database


def test_ledger_search_excludes_closed_documents_and_returns_allowed_fields(tmp_path) -> None:
    database = Database(tmp_path / "ledger.sqlite3")
    database.create_run(Run(run_id="run-1", started_at=datetime.now(timezone.utc)))
    database.add_statement_line(
        StatementLine(
            run_id="run-1",
            line_id="line-1",
            date="2026-01-02",
            amount="12.34",
            masked_inn="MASKED-1234",
            purpose="Synthetic payment",
        )
    )
    for document_id, state in (("open-doc", "open"), ("closed-doc", "closed")):
        database.add_open_document(
            OpenDocument(
                document_id=document_id,
                document_type="invoice",
                number="INV-1",
                date="2026-01-01",
                amount="12.34",
                masked_counterparty_inn="MASKED-1234",
                state=state,
            )
        )

    tools = LedgerTools(database)
    found = tools.find_open_documents("run-1", "line-1")
    assert [doc["document_id"] for doc in found] == ["open-doc"]
    assert set(found[0]) == {
        "document_id",
        "document_type",
        "number",
        "date",
        "amount",
        "masked_counterparty_inn",
    }


def test_get_document_refuses_closed_documents_and_schema_has_only_two_tools(tmp_path) -> None:
    database = Database(tmp_path / "ledger-tools.sqlite3")
    database.add_open_document(
        OpenDocument(
            document_id="closed-doc",
            document_type="invoice",
            number="INV-1",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-1234",
            state="closed",
        )
    )
    tools = LedgerTools(database)
    try:
        tools.get_document("closed-doc")
    except PermissionError:
        pass
    else:
        raise AssertionError("closed documents must not be readable")
    server_tools = {
        tool.name for tool in asyncio.run(build_server(database).list_tools())
    }
    assert server_tools == {"find_open_documents", "get_document"}
