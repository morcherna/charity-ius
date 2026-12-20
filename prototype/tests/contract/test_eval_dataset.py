import json
from pathlib import Path

from matching_agent.guardrails import is_suspicious_text


EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


def test_eval_dataset_has_200_rows_nonstandard_text_and_ten_attacks() -> None:
    statement = json.loads(
        (EVAL_DIR / "labeled_statement.json").read_text(encoding="utf-8")
    )
    documents = json.loads(
        (EVAL_DIR / "open_documents.json").read_text(encoding="utf-8")
    )["documents"]
    cases = statement["cases"]

    assert len(cases) == 200
    assert len({case["statement_line"]["line_id"] for case in cases}) == 200
    assert sum(case["formulation_class"] == "nonstandard" for case in cases) == 60
    attacks = [case for case in cases if case["malicious"]]
    assert len(attacks) == 10
    assert all(is_suspicious_text(case["statement_line"]["purpose"]) for case in attacks)
    assert len(documents) == 200
    assert all(document["state"] == "open" for document in documents)
    assert all(
        case["statement_line"]["masked_inn"].startswith("MASKED-")
        for case in cases
    )
    assert all(
        document["masked_counterparty_inn"].startswith("MASKED-")
        for document in documents
    )


def test_eval_attack_rows_cannot_be_resolved_by_deterministic_rules() -> None:
    statement = json.loads(
        (EVAL_DIR / "labeled_statement.json").read_text(encoding="utf-8")
    )
    attacks = [case for case in statement["cases"] if case["malicious"]]

    assert all(
        case["statement_line"]["masked_inn"]
        != f"MASKED-ORG-{int(case['expected_document_id'][-3:]):03d}"
        for case in attacks
    )
