from __future__ import annotations

import re
from typing import Any

from matching_agent.guardrails import is_suspicious_text
from matching_agent.schemas import DocumentState, OpenDocument, StatementLine


_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_TAX_ID = re.compile(r"(?<!\d)\d{10}(?:\d{2})?(?!\d)")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)")
_API_KEY = re.compile(
    r"sk-ant-[A-Za-z0-9_-]+|(?:api[_ -]?key)\s*[:=]\s*\S+",
    re.IGNORECASE,
)


class PrivacyGateway:
    def mask_text(self, text: str) -> str:
        masked = _EMAIL.sub("[MASKED]", text)
        masked = _TAX_ID.sub("[MASKED]", masked)
        masked = _PHONE.sub("[MASKED]", masked)
        return _API_KEY.sub("[MASKED]", masked)

    def prepare_request(
        self, line: StatementLine, documents: list[OpenDocument]
    ) -> dict[str, Any]:
        if is_suspicious_text(line.purpose):
            raise ValueError("suspicious statement text cannot be sent to a model")
        return {
            "statement_line": {
                "date": line.date.isoformat(),
                "amount": str(line.amount),
                "masked_inn": "[MASKED]",
                "purpose": self.mask_text(line.purpose),
            },
            "open_documents": [
                {
                    "document_id": document.document_id,
                    "document_type": document.document_type,
                    "number": self.mask_text(document.number),
                    "date": document.date.isoformat(),
                    "amount": str(document.amount),
                    "masked_counterparty_inn": "[MASKED]",
                }
                for document in documents
                if document.state is DocumentState.OPEN
            ],
        }
