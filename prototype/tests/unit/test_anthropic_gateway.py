import json
from types import SimpleNamespace

import pytest

from matching_agent.model_client import AnthropicModelClient
from matching_agent.privacy_gateway import PrivacyGateway
from matching_agent.schemas import OpenDocument, StatementLine


class FakeMessages:
    def __init__(self) -> None:
        self.request: dict | None = None

    def create(self, **request):
        self.request = request
        return SimpleNamespace(
            content=[
                SimpleNamespace(
                    text='{"candidates":[{"document_id":"doc-1","confidence":0.91,"reasons":["Text match"]}]}'
                )
            ]
        )


class FakeAnthropicClient:
    def __init__(self) -> None:
        self.messages = FakeMessages()


def _values() -> tuple[StatementLine, list[OpenDocument]]:
    line = StatementLine(
        run_id="run-1",
        line_id="line-1",
        date="2026-01-02",
        amount="12.34",
        masked_inn="MASKED-1234",
        purpose="Payment contact test@example.invalid, tax id 1234567890",
    )
    document = OpenDocument(
        document_id="doc-1",
        document_type="invoice",
        number="INV-1",
        date="2026-01-01",
        amount="12.34",
        masked_counterparty_inn="MASKED-9876",
    )
    return line, [document]


def test_privacy_gateway_masks_identifiers_and_pii_in_payment_purpose() -> None:
    line, documents = _values()
    documents[0] = documents[0].model_copy(update={"number": "1234567890"})
    request = PrivacyGateway().prepare_request(line, documents)
    serialized = json.dumps(request)
    assert "1234567890" not in serialized
    assert "test@example.invalid" not in serialized
    assert request["statement_line"]["masked_inn"] == "[MASKED]"
    assert request["open_documents"][0]["masked_counterparty_inn"] == "[MASKED]"


def test_anthropic_client_uses_gateway_and_does_not_send_environment_key(
    monkeypatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-test-key-not-a-credential")
    line, documents = _values()
    fake_client = FakeAnthropicClient()
    client = AnthropicModelClient(client=fake_client)

    response = client.complete(line, documents)

    assert '"candidates"' in response
    request = fake_client.messages.request
    assert request is not None
    payload = request["messages"][0]["content"]
    assert "synthetic-test-key-not-a-credential" not in payload
    assert "1234567890" not in payload
    assert "test@example.invalid" not in payload


def test_anthropic_mode_requires_key_when_no_client_is_injected(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        AnthropicModelClient()
