"""PaperTrail agent tree — one router, four specialists, one MCP server.

Architecture (specs/papertrail_spec.md §3): the root agent only routes.
Specialists are single-purpose, and database access is least-privilege by
construction: two separate MCP toolsets are cut from the same stdio server,
a write-only slice for action_agent and a read-only slice for tracker_agent.
An agent cannot call a tool it was never given — and the before_tool
guardrail enforces the same boundary a second time at execution.
"""

from __future__ import annotations

import os
import sys

from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp import StdioServerParameters
from mcp.client.stdio import get_default_environment

from papertrail import prompts
from papertrail.config import MODEL, REPO_ROOT
from papertrail.guardrails import (
    screen_for_injection,
    screen_intake_output,
    validate_tool_args,
)

# Both toolsets launch the same local stdio server (python -m
# mcp_server.server) — no network port, no external service. The tool_filter
# is the least-privilege cut; the guardrail in guardrails.py re-checks it.
def _mcp_slice(tool_names: list[str], *, confirm: bool = False) -> McpToolset:
    """Build a filtered view of the PaperTrail MCP server.

    Args:
        tool_names: Exact tool names this slice exposes.
        confirm: If True, ADK asks the human to approve each call first
            (see PAPERTRAIL_CONFIRM_WRITES in .env).
    """
    # The MCP client spawns the server with a minimal environment; forward
    # PAPERTRAIL_DB explicitly so tests/evals can redirect the database.
    child_env = get_default_environment()
    if os.environ.get("PAPERTRAIL_DB"):
        child_env["PAPERTRAIL_DB"] = os.environ["PAPERTRAIL_DB"]
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=sys.executable,
                args=["-m", "mcp_server.server"],
                cwd=str(REPO_ROOT),
                env=child_env,
            ),
            timeout=30,  # generous: first call pays the subprocess spawn
        ),
        tool_filter=tool_names,
        require_confirmation=confirm,
    )


# Optional human-in-the-loop gate on state-changing tools: with
# PAPERTRAIL_CONFIRM_WRITES=TRUE, adk web shows every write's arguments for
# approval before it executes.
_CONFIRM_WRITES = os.environ.get("PAPERTRAIL_CONFIRM_WRITES", "").upper() == "TRUE"

intake_agent = LlmAgent(
    name="intake_agent",
    model=MODEL,
    description=(
        "Reads a photographed/scanned/pasted official letter in any language "
        "and extracts a structured record (type, sender, dates, amounts)."
    ),
    instruction=prompts.INTAKE_INSTRUCTION,
    # The final JSON lands in session state for the other specialists.
    output_key="document",
    before_model_callback=screen_for_injection,
    # Second injection path: hostile text printed inside the letter *image*
    # bypasses the text screen but resurfaces in the extraction — quarantine
    # it before output_key commits it to session state.
    after_model_callback=screen_intake_output,
)

explainer_agent = LlmAgent(
    name="explainer_agent",
    model=MODEL,
    description=(
        "Explains the analyzed letter in plain language, in the user's "
        "language and reading level."
    ),
    instruction=prompts.EXPLAINER_INSTRUCTION,
    before_model_callback=screen_for_injection,
)

action_agent = LlmAgent(
    name="action_agent",
    model=MODEL,
    description=(
        "Persists the analyzed letter and its obligations (deadlines, "
        "amounts) to the private local store."
    ),
    instruction=prompts.action_instruction,
    tools=[_mcp_slice(["save_document", "add_action_item"], confirm=_CONFIRM_WRITES)],
    before_model_callback=screen_for_injection,
    before_tool_callback=validate_tool_args,
)

tracker_agent = LlmAgent(
    name="tracker_agent",
    model=MODEL,
    description=(
        "Answers questions about stored letters and upcoming deadlines. "
        "Read-only access."
    ),
    instruction=prompts.TRACKER_INSTRUCTION,
    tools=[_mcp_slice(["list_deadlines", "search_documents", "get_document"])],
    before_model_callback=screen_for_injection,
    before_tool_callback=validate_tool_args,
)

root_agent = LlmAgent(
    name="paper_trail",
    model=MODEL,
    description="PaperTrail coordinator: routes letters and questions to specialists.",
    instruction=prompts.ROOT_INSTRUCTION,
    sub_agents=[intake_agent, explainer_agent, action_agent, tracker_agent],
    before_model_callback=screen_for_injection,
)
