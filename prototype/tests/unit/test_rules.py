from matching_agent.rules import match_deterministically
from matching_agent.schemas import OpenDocument, StatementLine


def _line() -> StatementLine:
    return StatementLine(
        run_id="run-1",
        line_id="line-1",
        date="2026-01-02",
        amount="12.34",
        masked_inn="MASKED-1234",
        purpose="Оплата счета INV-1",
    )


def _document(document_id: str, *, state: str = "open") -> OpenDocument:
    return OpenDocument(
        document_id=document_id,
        document_type="invoice",
        number="INV-1",
        date="2026-01-01",
        amount="12.34",
        masked_counterparty_inn="MASKED-1234",
        state=state,
    )


def test_unique_rule_match_requires_masked_inn_amount_and_document_number() -> None:
    result = match_deterministically(_line(), [_document("doc-1")])
    assert result.document.document_id == "doc-1"
    assert result.ambiguous is False


def test_missing_or_closed_match_is_not_resolved_by_rules() -> None:
    assert match_deterministically(_line(), []).document is None
    assert match_deterministically(_line(), [_document("doc-closed", state="closed")]).document is None
    partial_number = _line().model_copy(update={"purpose": "Оплата счета INV-10"})
    assert match_deterministically(partial_number, [_document("doc-1")]).document is None


def test_multiple_matching_open_documents_are_ambiguous() -> None:
    result = match_deterministically(_line(), [_document("doc-1"), _document("doc-2")])
    assert result.document is None
    assert result.ambiguous is True
    assert result.candidate_ids == ("doc-1", "doc-2")
