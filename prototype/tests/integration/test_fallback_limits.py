import asyncio

from matching_agent.orchestrator import RunBudget, run_matching


def _input_data() -> tuple[dict, list[dict]]:
    statement = {
        "run_id": "fallback-run",
        "lines": [
            {
                "line_id": "rule-line",
                "date": "2026-01-02",
                "amount": "10.00",
                "masked_inn": "MASKED-1",
                "purpose": "Payment INV-1",
            },
            {
                "line_id": "agent-line",
                "date": "2026-01-02",
                "amount": "20.00",
                "masked_inn": "MASKED-OTHER",
                "purpose": "Payment for project PROJECT-2",
            },
        ],
    }
    documents = [
        {
            "document_id": "doc-1",
            "document_type": "invoice",
            "number": "INV-1",
            "date": "2026-01-01",
            "amount": "10.00",
            "masked_counterparty_inn": "MASKED-1",
            "state": "open",
        },
        {
            "document_id": "doc-2",
            "document_type": "PROJECT-2",
            "number": "INV-2",
            "date": "2026-01-01",
            "amount": "20.00",
            "masked_counterparty_inn": "MASKED-2",
            "state": "open",
        },
    ]
    return statement, documents


class FailingModel:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, line, documents) -> str:
        self.calls += 1
        raise RuntimeError("synthetic model outage")


def test_disabled_agent_preserves_rule_match_and_routes_other_lines_to_manual(
    tmp_path,
) -> None:
    statement, documents = _input_data()
    result = asyncio.run(
        run_matching(
            statement,
            documents,
            tmp_path / "agent-off.sqlite3",
            agent_enabled=False,
        )
    )
    assert result["rule_matches"] == {"rule-line": "doc-1"}
    assert result["agent_enabled"] is False
    assert result["model_line_ids"] == []
    assert result["manual_review"] == [
        {
            "run_id": "fallback-run",
            "line_id": "agent-line",
            "reason": "no_candidate",
        }
    ]


def test_model_failure_routes_current_and_remaining_lines_but_keeps_rules(
    tmp_path,
) -> None:
    statement, documents = _input_data()
    statement["lines"].append(
        {
            "line_id": "second-agent-line",
            "date": "2026-01-03",
            "amount": "30.00",
            "masked_inn": "MASKED-OTHER",
            "purpose": "Payment for project PROJECT-3",
        }
    )
    model = FailingModel()
    result = asyncio.run(
        run_matching(
            statement,
            documents
            + [
                {
                    **documents[1],
                    "document_id": "doc-3",
                    "document_type": "PROJECT-3",
                    "number": "INV-3",
                    "amount": "30.00",
                }
            ],
            tmp_path / "model-failure.sqlite3",
            model_client=model,
        )
    )
    assert result["rule_matches"] == {"rule-line": "doc-1"}
    assert model.calls == 1
    assert result["model_errors"]
    assert {item["line_id"] for item in result["manual_review"]} == {
        "agent-line",
        "second-agent-line",
    }
    assert all(item["reason"] == "no_candidate" for item in result["manual_review"])


def test_run_line_limit_routes_rows_after_200_to_manual_but_keeps_rules(
    tmp_path,
) -> None:
    run_id = "line-cap-run"
    statement = {
        "run_id": run_id,
        "lines": [
            {
                "line_id": f"rule-{index:03d}",
                "date": "2026-01-02",
                "amount": f"{index + 1}.00",
                "masked_inn": f"MASKED-{index:03d}",
                "purpose": f"Payment INV-{index:03d}",
            }
            for index in range(200)
        ]
        + [
            {
                "line_id": "line-201",
                "date": "2026-01-03",
                "amount": "999.00",
                "masked_inn": "MASKED-EXTRA",
                "purpose": "Unmatched payment",
            }
        ],
    }
    documents = [
        {
            "document_id": f"doc-{index:03d}",
            "document_type": "invoice",
            "number": f"INV-{index:03d}",
            "date": "2026-01-01",
            "amount": f"{index + 1}.00",
            "masked_counterparty_inn": f"MASKED-{index:03d}",
            "state": "open",
        }
        for index in range(200)
    ]

    result = asyncio.run(
        run_matching(statement, documents, tmp_path / "line-cap.sqlite3")
    )

    assert len(result["rule_matches"]) == 200
    assert result["model_line_ids"] == []
    assert result["manual_review"] == [
        {"run_id": run_id, "line_id": "line-201", "reason": "no_candidate"}
    ]


def test_run_budget_enforces_eighth_call_line_cap_and_200_line_cap() -> None:
    budget = RunBudget(calls_per_line=8, lines_per_run=200, run_timeout_seconds=20)
    assert budget.register_line("line-1")
    assert all(budget.consume_call("line-1") for _ in range(8))
    assert not budget.consume_call("line-1")

    for index in range(1, 200):
        assert budget.register_line(f"line-{index + 1}")
    assert not budget.register_line("line-201")


def test_run_budget_detects_run_timeout() -> None:
    now = [0.0]
    budget = RunBudget(
        calls_per_line=8,
        lines_per_run=200,
        run_timeout_seconds=20,
        clock=lambda: now[0],
    )
    assert budget.register_line("line-1")
    now[0] = 20.1
    assert not budget.consume_call("line-1")
