from __future__ import annotations

import json
import os
from pathlib import Path

from matching_agent.storage import Database


def database_from_environment() -> Database:
    path = os.environ.get("MATCHING_AGENT_DB_PATH")
    if not path:
        raise RuntimeError("MATCHING_AGENT_DB_PATH must be set for an MCP server")
    return Database(Path(path))


def allowed_lines_from_environment() -> set[tuple[str, str]]:
    raw = os.environ.get("MATCHING_AGENT_ALLOWED_LINES", "[]")
    try:
        values = json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError("MATCHING_AGENT_ALLOWED_LINES must contain JSON") from error
    if not isinstance(values, list) or any(
        not isinstance(value, list)
        or len(value) != 2
        or any(not isinstance(part, str) or not part for part in value)
        for value in values
    ):
        raise RuntimeError("MATCHING_AGENT_ALLOWED_LINES must be a list of [run_id, line_id]")
    return {(value[0], value[1]) for value in values}
