import json

from matching_agent.model_client import DeterministicModelClient
from matching_agent.schemas import DocumentState, OpenDocument, StatementLine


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


def test_shared_open_document_type_caps_type_match_but_preserves_number_match() -> None:
    line = StatementLine(
        run_id="run-shared-type",
        line_id="line-shared-type",
        date="2026-01-02",
        amount="12.34",
        masked_inn="MASKED-1234",
        purpose="Payment for invoice INV-001",
    )
    documents = [
        OpenDocument(
            document_id="doc-001",
            document_type="invoice",
            number="INV-001",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-OTHER",
        ),
        OpenDocument(
            document_id="doc-002",
            document_type="invoice",
            number="INV-002",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-OTHER",
        ),
    ]

    candidates = json.loads(DeterministicModelClient().complete(line, documents))[
        "candidates"
    ]
    confidence_by_id = {
        candidate["document_id"]: candidate["confidence"] for candidate in candidates
    }

    assert confidence_by_id["doc-001"] == 0.99
    assert confidence_by_id["doc-002"] == 0.70


def test_closed_document_type_does_not_make_open_type_shared() -> None:
    line = StatementLine(
        run_id="run-open-type",
        line_id="line-open-type",
        date="2026-01-02",
        amount="12.34",
        masked_inn="MASKED-1234",
        purpose="invoice",
    )
    documents = [
        OpenDocument(
            document_id="open-doc",
            document_type="invoice",
            number="INV-001",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-OTHER",
        ),
        OpenDocument(
            document_id="closed-doc",
            document_type="invoice",
            number="INV-002",
            date="2026-01-01",
            amount="12.34",
            masked_counterparty_inn="MASKED-OTHER",
            state=DocumentState.CLOSED,
        ),
    ]

    candidates = json.loads(DeterministicModelClient().complete(line, documents))[
        "candidates"
    ]

    assert candidates == [
        {
            "document_id": "open-doc",
            "confidence": 0.96,
            "reasons": ["Назначение содержит тип документа"],
        }
    ]
