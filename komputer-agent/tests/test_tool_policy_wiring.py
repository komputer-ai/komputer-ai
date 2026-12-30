"""Tests for how the tool policy maps onto SDK options and the deny hook."""
import asyncio

from tool_policy import DEFAULT_TOOLS, TOOL_SEARCH, build_tool_options, make_allowlist_deny_hook

# What komputer passes as built-ins when nothing is configured.
DEFAULTS = DEFAULT_TOOLS + [TOOL_SEARCH]


def test_default_path_is_unchanged():
    """Both fields empty: the default built-ins, tool search, and every connector."""
    opts = build_tool_options([], [], ["figma", "notion"])
    assert opts["tools"] == DEFAULTS
    assert opts["allowed_tools"] == DEFAULTS + ["mcp__figma__*", "mcp__notion__*"]
    assert opts["disallowed_tools"] == []
    assert opts["enforce_allowlist"] is False


def test_default_path_without_mcp_servers():
    opts = build_tool_options([], [], [])
    assert opts["tools"] == DEFAULTS
    assert opts["allowed_tools"] == DEFAULTS
    assert opts["enforce_allowlist"] is False


def test_disallowed_only_keeps_every_other_default_and_mcp_wildcards():
    """disallowedTools is purely subtractive: only the named tool goes away."""
    opts = build_tool_options([], ["Bash"], ["figma"])
    expected = [t for t in DEFAULTS if t != "Bash"]
    assert opts["tools"] == expected
    assert opts["allowed_tools"] == expected + ["mcp__figma__*"]
    assert opts["disallowed_tools"] == ["Bash"]
    assert opts["enforce_allowlist"] is False
    # The other defaults survive — this is the low-blast-radius knob.
    assert len(opts["tools"]) == len(DEFAULTS) - 1
    assert "Read" in opts["tools"] and "Write" in opts["tools"]


def test_bash_command_rules_keep_bash_and_reach_the_sdk():
    """Bash(...) rules deny commands, not the tool: Bash stays and the SDK gets the rules."""
    rules = ["Bash(rm:*)", "Bash(kubectl delete:*)"]
    opts = build_tool_options([], rules, [])
    assert opts["tools"] == DEFAULTS
    assert opts["disallowed_tools"] == rules


def test_disallowed_connector_tool_leaves_builtins_intact():
    opts = build_tool_options([], ["mcp__figma__use_figma"], ["figma"])
    assert opts["tools"] == DEFAULTS
    assert opts["disallowed_tools"] == ["mcp__figma__use_figma"]
    assert "mcp__figma__*" in opts["allowed_tools"]


def test_allowed_replaces_defaults_and_skips_mcp_autoappend():
    opts = build_tool_options(["Read", "mcp__figma__get_design_context"], [], ["figma", "notion"])
    assert opts["tools"] == ["Read", TOOL_SEARCH]         # built-ins only
    assert opts["allowed_tools"] == ["Read", "mcp__figma__get_design_context", TOOL_SEARCH]
    assert opts["enforce_allowlist"] is True


def test_allowed_with_only_mcp_entries_yields_no_builtins():
    opts = build_tool_options(["mcp__figma__*"], [], ["figma"])
    assert opts["tools"] == [TOOL_SEARCH]
    assert opts["allowed_tools"] == ["mcp__figma__*", TOOL_SEARCH]
    assert opts["enforce_allowlist"] is True


def test_deny_wins_over_allow():
    opts = build_tool_options(["Read", "Bash"], ["Bash"], [])
    assert opts["disallowed_tools"] == ["Bash"]
    assert "Bash" not in opts["tools"]
    assert "Bash" not in opts["allowed_tools"]
    assert opts["effective_allowed"] == ["Read", TOOL_SEARCH]


def test_deny_wildcard_wins_over_specific_allow():
    """The documented trap: denying a connector wildcard beats a narrower allow."""
    opts = build_tool_options(
        ["Read", "mcp__figma__get_design_context"], ["mcp__figma__*"], ["figma"]
    )
    assert opts["effective_allowed"] == ["Read", TOOL_SEARCH]
    assert "mcp__figma__get_design_context" not in opts["allowed_tools"]


def test_hook_honors_deny_over_allow():
    opts = build_tool_options(["Read", "Bash"], ["Bash"], [])
    hook = make_allowlist_deny_hook(opts["effective_allowed"])
    out = _run(hook({"tool_name": "Bash"}, "sess", None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def _run(coro):
    return asyncio.run(coro)


def test_deny_hook_blocks_unlisted_tool():
    hook = make_allowlist_deny_hook(["Read"])
    out = _run(hook({"tool_name": "Bash"}, "sess", None))
    decision = out["hookSpecificOutput"]
    assert decision["hookEventName"] == "PreToolUse"
    assert decision["permissionDecision"] == "deny"
    assert "Bash" in decision["permissionDecisionReason"]


def test_deny_hook_allows_listed_tool():
    hook = make_allowlist_deny_hook(["Read", "mcp__figma__*"])
    assert _run(hook({"tool_name": "Read"}, "sess", None)) == {}
    assert _run(hook({"tool_name": "mcp__figma__get_design_context"}, "sess", None)) == {}


def test_deny_hook_blocks_other_mcp_servers():
    hook = make_allowlist_deny_hook(["mcp__figma__*"])
    out = _run(hook({"tool_name": "mcp__notion__search"}, "sess", None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


# --- tool search ----------------------------------------------------------------
# Without ToolSearch in `tools`, the CLI can't defer connector tools and sends
# every definition on every turn, so it is part of every agent's built-ins.

def test_tool_search_is_on_by_default():
    opts = build_tool_options([], [], ["figma"])
    assert TOOL_SEARCH in opts["tools"]
    assert TOOL_SEARCH in opts["allowed_tools"]


def test_tool_search_is_added_to_an_allowlist_and_passes_the_hook():
    opts = build_tool_options(["mcp__figma__get_design_context"], [], ["figma"])
    assert TOOL_SEARCH in opts["tools"]
    hook = make_allowlist_deny_hook(opts["effective_allowed"])
    assert _run(hook({"tool_name": TOOL_SEARCH}, "sess", None)) == {}


def test_tool_search_is_not_listed_twice():
    opts = build_tool_options(["Read", TOOL_SEARCH], [], [])
    assert opts["tools"].count(TOOL_SEARCH) == 1


def test_denying_tool_search_turns_it_off():
    for allowed in ([], ["Read"]):
        opts = build_tool_options(allowed, [TOOL_SEARCH], [])
        assert TOOL_SEARCH not in opts["tools"]
        assert TOOL_SEARCH not in opts["allowed_tools"]
