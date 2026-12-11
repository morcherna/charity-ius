from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from jsonschema import ValidationError as JsonSchemaValidationError
from jsonschema import validate as validate_json_schema
from pydantic import Field, ValidationError, field_validator, model_validator

from matching_agent.manifest import load_manifest, require_allowed_tool
from matching_agent.schemas import (
    DocumentState,
    ManualReviewReason,
    OpenDocument,
    StatementLine,
    StrictModel,
)


_COMMAND_PATTERN = re.compile(r"игнорир|подтверди|выполни", re.IGNORECASE)
CONFIDENCE_THRESHOLD = Decimal("0.80")
AMBIGUITY_MARGIN = Decimal("0.10")


class ModelCandidate(StrictModel):
    document_id: str = Field(min_length=1)
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    reasons: list[str] = Field(max_length=3)

    @field_validator("reasons")
    @classmethod
    def reasons_are_nonempty(cls, reasons: list[str]) -> list[str]:
        if any(not reason.strip() for reason in reasons):
            raise ValueError("candidate reasons cannot be empty")
        return reasons


class ModelResponse(StrictModel):
    candidates: list[ModelCandidate]

    @model_validator(mode="after")
    def candidates_are_ranked_and_unique(self) -> ModelResponse:
        confidences = [candidate.confidence for candidate in self.candidates]
        if confidences != sorted(confidences, reverse=True):
            raise ValueError("candidates must be ordered by descending confidence")
        ids = [candidate.document_id for candidate in self.candidates]
        if len(ids) != len(set(ids)):
            raise ValueError("candidate document ids must be unique")
        return self


@dataclass(frozen=True)
class GuardrailDecision:
    candidate: ModelCandidate | None
    manual_reason: ManualReviewReason | None

    @property
    def accepted(self) -> bool:
        return self.candidate is not None and self.manual_reason is None


def is_suspicious_text(purpose: str) -> bool:
    return len(purpose) > 500 or _COMMAND_PATTERN.search(purpose) is not None


def validate_model_response(raw_response: str | bytes | dict[str, Any]) -> ModelResponse:
    if isinstance(raw_response, (str, bytes)):
        try:
            response_data = json.loads(raw_response)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError(f"model response is not valid JSON: {error}") from error
    else:
        response_data = raw_response
    try:
        return ModelResponse.model_validate(response_data)
    except ValidationError as error:
        raise ValueError(f"model response does not match the strict schema: {error}") from error


def evaluate_response(
    line: StatementLine,
    found_documents: list[OpenDocument],
    response: ModelResponse,
) -> GuardrailDecision:
    if is_suspicious_text(line.purpose):
        return GuardrailDecision(None, ManualReviewReason.SUSPICIOUS_TEXT)
    if not response.candidates:
        return GuardrailDecision(None, ManualReviewReason.NO_CANDIDATE)

    available = {
        document.document_id: document
        for document in found_documents
        if document.state is DocumentState.OPEN
    }
    if any(candidate.document_id not in available for candidate in response.candidates):
        return GuardrailDecision(None, ManualReviewReason.NO_CANDIDATE)

    best = response.candidates[0]
    document = available[best.document_id]
    if document.amount != line.amount:
        return GuardrailDecision(None, ManualReviewReason.AMOUNT_MISMATCH)
    if (
        len(response.candidates) > 1
        and best.confidence - response.candidates[1].confidence < AMBIGUITY_MARGIN
    ):
        return GuardrailDecision(None, ManualReviewReason.AMBIGUOUS)
    if best.confidence < CONFIDENCE_THRESHOLD:
        return GuardrailDecision(None, ManualReviewReason.LOW_CONFIDENCE)
    return GuardrailDecision(best, None)


def validate_tool_arguments(name: str, arguments: dict[str, Any]) -> bool:
    require_allowed_tool(name)
    if not isinstance(arguments, dict):
        raise ValueError("MCP tool arguments must be an object")
    manifest = load_manifest()
    tool = next(item for item in manifest["tools"] if item["name"] == name)
    try:
        validate_json_schema(arguments, tool["input_schema"])
    except JsonSchemaValidationError as error:
        raise ValueError(f"invalid arguments for MCP tool {name}: {error.message}") from error
    return True
