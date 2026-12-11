import json

from matching_agent.model_client import DeterministicModelClient
from matching_agent.schemas import OpenDocument, StatementLine


def test_simulator_returns_repeatable_ranked_json_with_text_reasons() -> None:
    line = StatementLine(
        run_id="run-1",
        line_id="line-1",
        date="2026-01-02",
        amount="12.34",
        masked_inn="MASKED-1234",
        purpose="Оплата по проекту PROJECT-020",
    )
    documents = [
        OpenDocument(
            document_id="doc-020",
            document_type="PROJECT-020",
            number="INV-020",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-OTHER",
        ),
        OpenDocument(
            document_id="doc-021",
            document_type="PROJECT-021",
            number="INV-021",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-OTHER",
        ),
    ]
    client = DeterministicModelClient()
    first = client.complete(line, documents)
    second = client.complete(line, documents)
    assert first == second
    response = json.loads(first)
    assert response["candidates"][0]["document_id"] == "doc-020"
    assert response["candidates"][0]["confidence"] >= 0.8
    assert response["candidates"][0]["reasons"]
    assert len(response["candidates"][0]["reasons"]) <= 3
