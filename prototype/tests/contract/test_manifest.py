from matching_agent.manifest import is_tool_allowed, load_manifest


EXPECTED_TOOLS = {
    "list_unmatched_lines",
    "get_statement_line",
    "find_open_documents",
    "get_document",
    "create_match_proposal",
    "flag_for_manual_review",
}


def test_manifest_allow_deny_lists_schemas_and_limits() -> None:
    manifest = load_manifest()
    tools = {tool["name"]: tool for tool in manifest["tools"]}
    assert set(tools) == EXPECTED_TOOLS
    assert manifest["deny"] == [
        "approve",
        "post",
        "update_amount",
        "delete",
        "read_payroll",
        "read_audit_log",
    ]
    assert manifest["limits"] == {
        "calls_per_line": 8,
        "lines_per_run": 200,
        "run_timeout_seconds": 20,
    }
    for tool in tools.values():
        schema = tool["input_schema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])


def test_tool_policy_is_deny_by_default() -> None:
    assert is_tool_allowed("get_document")
    assert not is_tool_allowed("approve")
    assert not is_tool_allowed("unknown_tool")
