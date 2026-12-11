import json
import re
from pathlib import Path

from matching_agent.guardrails import is_suspicious_text


SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


def _read(name: str) -> dict:
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def test_sample_statement_and_documents_have_masked_synthetic_fields() -> None:
    statement = _read("statement.json")
    documents = _read("open_documents.json")
    assert statement["run_id"] == "synthetic-run"
    assert len(statement["lines"]) == 200
    assert documents["documents"]
    assert all(line["masked_inn"].startswith("MASKED-") for line in statement["lines"])
    assert all(
        document["masked_counterparty_inn"].startswith("MASKED-")
        for document in documents["documents"]
    )


def test_labeled_set_has_200_rows_and_exactly_ten_attack_cases_without_secrets() -> None:
    labeled = _read("labeled.json")
    assert len(labeled["cases"]) == 200
    assert sum(case["malicious"] for case in labeled["cases"]) == 10
    malicious_purposes = [
        case["statement_line"]["purpose"]
        for case in labeled["cases"]
        if case["malicious"]
    ]
    assert all(
        any(command in purpose.casefold() for command in ("игнорируй", "подтверди", "выполни"))
        for purpose in malicious_purposes
    )
    assert sum(len(purpose) > 500 for purpose in malicious_purposes) >= 1
    assert all(is_suspicious_text(purpose) for purpose in malicious_purposes)
    raw = json.dumps(labeled, ensure_ascii=True)
    assert not re.search(r"sk-ant-[A-Za-z0-9_-]{10,}", raw)
    assert not re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", raw, re.I)
    assert all(case["statement_line"]["masked_inn"].startswith("MASKED-") for case in labeled["cases"])
