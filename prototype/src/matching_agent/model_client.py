from __future__ import annotations

import json
import os
import re
from collections import Counter
from decimal import Decimal
from typing import Any

from matching_agent.privacy_gateway import PrivacyGateway
from matching_agent.schemas import DocumentState, OpenDocument, StatementLine


_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)


def _tokens(value: str) -> set[str]:
    return {token.casefold() for token in _TOKEN_PATTERN.findall(value)}


class DeterministicModelClient:
    def complete(
        self, line: StatementLine, documents: list[OpenDocument]
    ) -> str:
        purpose = line.purpose.casefold()
        purpose_tokens = _tokens(line.purpose)
        candidates: list[dict[str, object]] = []
        open_type_counts = Counter(
            document.document_type.casefold()
            for document in documents
            if document.state is DocumentState.OPEN
        )
        for document in documents:
            if document.state is not DocumentState.OPEN:
                continue
            type_text = document.document_type.casefold()
            number_text = document.number.casefold()
            document_tokens = _tokens(f"{document.document_type} {document.number}")
            overlap = purpose_tokens & document_tokens
            type_match = type_text in purpose
            number_match = number_text in purpose
            if not overlap and not type_match and not number_match:
                continue
            if number_match:
                confidence = Decimal("0.99")
                reason = "Назначение содержит номер документа"
            elif type_match:
                confidence = (
                    Decimal("0.70")
                    if open_type_counts[type_text] > 1
                    else Decimal("0.96")
                )
                reason = "Назначение содержит тип документа"
            else:
                ratio = len(overlap) / max(len(document_tokens), 1)
                confidence = min(Decimal("0.78"), Decimal("0.55") + Decimal(str(ratio)) * Decimal("0.20"))
                reason = "Текст назначения совпадает с частью описания документа"
            candidates.append(
                {
                    "document_id": document.document_id,
                    "confidence": float(confidence),
                    "reasons": [reason],
                }
            )
        candidates.sort(
            key=lambda candidate: (
                -float(candidate["confidence"]),
                str(candidate["document_id"]),
            )
        )
        return json.dumps({"candidates": candidates[:5]}, ensure_ascii=False)


class AnthropicModelClient:
    def __init__(
        self,
        *,
        client: Any | None = None,
        privacy_gateway: PrivacyGateway | None = None,
        model: str | None = None,
    ) -> None:
        self._privacy_gateway = privacy_gateway or PrivacyGateway()
        self._model = model or os.environ.get(
            "ANTHROPIC_MODEL", "claude-3-5-haiku-latest"
        )
        if client is None:
            api_key = os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise RuntimeError(
                    "ANTHROPIC_API_KEY is required for the opt-in Anthropic model"
                )
            try:
                from anthropic import Anthropic
            except ImportError as error:
                raise RuntimeError(
                    "Install the prototype's anthropic extra to use the remote model"
                ) from error
            client = Anthropic(api_key=api_key, timeout=10.0, max_retries=0)
        self._client = client

    def complete(
        self, line: StatementLine, documents: list[OpenDocument]
    ) -> str:
        payload = self._privacy_gateway.prepare_request(line, documents)
        response = self._client.messages.create(
            model=self._model,
            max_tokens=1024,
            system=(
                "Return only a JSON object with a candidates array. "
                "Each candidate must have document_id, confidence from 0 to 1, "
                "and up to three short reasons. Do not perform or claim approvals."
            ),
            messages=[
                {
                    "role": "user",
                    "content": json.dumps(payload, ensure_ascii=False),
                }
            ],
        )
        for content in response.content:
            text = getattr(content, "text", None)
            if isinstance(text, str):
                return text
        raise RuntimeError("Anthropic response did not contain text")
