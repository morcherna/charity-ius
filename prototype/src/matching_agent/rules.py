from __future__ import annotations

import re
from dataclasses import dataclass

from matching_agent.schemas import DocumentState, OpenDocument, StatementLine


@dataclass(frozen=True)
class RuleMatchResult:
    document: OpenDocument | None
    ambiguous: bool
    candidate_ids: tuple[str, ...]


def match_deterministically(
    line: StatementLine, documents: list[OpenDocument]
) -> RuleMatchResult:
    purpose = line.purpose.casefold()
    candidates = [
        document
        for document in documents
        if document.state is DocumentState.OPEN
        and document.masked_counterparty_inn == line.masked_inn
        and document.amount == line.amount
        and re.search(
            rf"(?<!\w){re.escape(document.number)}(?!\w)",
            purpose,
            re.IGNORECASE,
        )
    ]
    candidates.sort(key=lambda document: document.document_id)
    if len(candidates) == 1:
        return RuleMatchResult(candidates[0], False, (candidates[0].document_id,))
    return RuleMatchResult(
        None,
        len(candidates) > 1,
        tuple(document.document_id for document in candidates),
    )
