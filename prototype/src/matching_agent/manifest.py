from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any


_MANIFEST_PATH = Path(__file__).resolve().parents[2] / "mcp" / "manifest.json"


@lru_cache(maxsize=1)
def load_manifest() -> dict[str, Any]:
    try:
        manifest = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"cannot load MCP manifest at {_MANIFEST_PATH}: {error}") from error
    if not isinstance(manifest.get("tools"), list):
        raise ValueError("MCP manifest must contain a tools list")
    names = [tool.get("name") for tool in manifest["tools"]]
    if len(names) != len(set(names)):
        raise ValueError("MCP manifest contains duplicate tool names")
    if set(manifest.get("allow", [])) != set(names):
        raise ValueError("MCP manifest allow-list must exactly match declared tools")
    return manifest


def is_tool_allowed(name: str) -> bool:
    manifest = load_manifest()
    return name in manifest["allow"] and name not in manifest["deny"]


def require_allowed_tool(name: str) -> None:
    if not is_tool_allowed(name):
        raise PermissionError(f"MCP tool is not allow-listed: {name}")
