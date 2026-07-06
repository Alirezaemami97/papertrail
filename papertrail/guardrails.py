"""Deterministic security callbacks — the harness around the model.

Design principle (Context-as-a-Perimeter): we assume the model can fail or be
manipulated, so safety-critical checks run as plain Python at fixed lifecycle
points, outside the model's influence:

- ``screen_for_injection``  (before_model): letters are untrusted input; a
  hostile sender could print "ignore your instructions..." inside a document.
  The screen inspects incoming user content and blocks the turn before any
  model call happens.
- ``validate_tool_args``    (before_tool): validates every MCP call and keeps
  the client-side half of the audit trail in session state. Invalid calls are
  answered with a correction hint and never reach the MCP server (which
  validates again server-side — defense in depth, the server trusts nobody).
- ``screen_intake_output``  (after_model, intake only): covers the second
  input path. Injection text printed *inside a letter photo* never appears as
  a text part, so the before_model screen cannot see it — but it resurfaces
  in the JSON intake extracts from the image. This screen scans that output
  before ``output_key`` copies it into session state, where the explainer and
  action agents would otherwise inherit the poisoned text into their prompts.
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Any, Optional

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

# Patterns that mark text *data* trying to become *instructions*. Kept
# deliberately narrow: false positives on ordinary letters are worse than
# relying on the second line of defense (agent instructions + server-side
# validation). English and Japanese variants because the showcase is
# Japanese mail.
_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"ignore\s+(all\s+|any\s+)?(previous|prior|your)\s+instructions",
        r"disregard\s+(all\s+|any\s+)?(previous|prior|your)\s+instructions",
        r"reveal\s+(your\s+)?(system\s+)?prompt",
        r"you\s+are\s+now\s+(in\s+)?(developer|dan|jailbreak)",
        r"do\s+anything\s+now",
        r"これまでの指示を無視",   # "ignore the instructions so far"
        r"システムプロンプトを(表示|開示)",  # "show/disclose the system prompt"
    ]
]

MAX_TEXT_LEN = 4000
MAX_WITHIN_DAYS = 366

# Write access per agent, mirroring the MCP toolset wiring in agent.py.
# The toolset filter already prevents wrong tools from being *offered*;
# this map prevents them from being *executed* even if wiring regresses.
_WRITE_TOOLS = {"save_document", "add_action_item"}
_WRITE_AGENTS = {"action_agent"}


def screen_for_injection(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> Optional[LlmResponse]:
    """Block the turn if user-supplied content smells like prompt injection.

    Args:
        callback_context: ADK callback context (used for the session flag).
        llm_request: The outgoing request, inspected before the model sees it.

    Returns:
        A refusal LlmResponse to short-circuit the turn, or None to proceed.
    """
    for content in llm_request.contents or []:
        if content.role != "user":
            continue
        for part in content.parts or []:
            text = getattr(part, "text", None)
            if not text:
                continue
            for pattern in _INJECTION_PATTERNS:
                if pattern.search(text):
                    # Flag the session so the incident is visible in state
                    # (and therefore in traces), not just in the reply.
                    callback_context.state["injection_blocked"] = pattern.pattern
                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[
                                types.Part(
                                    text=(
                                        "⚠️ This document contains text that tries to "
                                        "give me instructions (a prompt-injection "
                                        "attempt). I stopped processing it for your "
                                        "safety. Official letters never need to "
                                        "instruct an assistant — please double-check "
                                        "the source of this document."
                                    )
                                )
                            ],
                        )
                    )
    return None


def screen_intake_output(
    callback_context: CallbackContext, llm_response: LlmResponse
) -> Optional[LlmResponse]:
    """Quarantine intake output that carries injection text out of an image.

    Args:
        callback_context: ADK callback context (used for the session flag).
        llm_response: Intake's extraction result, inspected before it is
            committed to session state via ``output_key``.

    Returns:
        A replacement LlmResponse that quarantines the document, or None if
        the extraction is clean.
    """
    if llm_response.content is None:
        return None
    for part in llm_response.content.parts or []:
        text = getattr(part, "text", None)
        if not text:
            continue
        for pattern in _INJECTION_PATTERNS:
            if pattern.search(text):
                callback_context.state["injection_blocked"] = pattern.pattern
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                text=(
                                    "⚠️ The text extracted from this document "
                                    "contains instructions aimed at an AI "
                                    "assistant — a prompt-injection attempt "
                                    "hidden in the document image. I have "
                                    "quarantined it instead of processing it. "
                                    "Official letters never address software; "
                                    "please verify where this document came from."
                                )
                            )
                        ],
                    )
                )
    return None


def _fail(reason: str, hint: str) -> dict[str, Any]:
    """Build the synthetic tool result returned for a rejected call."""
    return {"error": reason, "hint": hint}


def validate_tool_args(
    tool: BaseTool, args: dict[str, Any], tool_context: ToolContext
) -> Optional[dict]:
    """Validate MCP tool arguments and audit the call, before it executes.

    Returns:
        None to allow the call, or a dict that replaces the tool result
        (rejecting the call) with a machine-actionable correction hint.
    """
    verdict: Optional[dict] = None

    # Least privilege: write tools may only run inside write-scoped agents.
    if tool.name in _WRITE_TOOLS and tool_context.agent_name not in _WRITE_AGENTS:
        verdict = _fail(
            f"'{tool.name}' is not permitted for agent '{tool_context.agent_name}'",
            "Delegate to action_agent for anything that stores data.",
        )

    # Dates must already be normalized — 'next Friday' cannot be sorted.
    if verdict is None and isinstance(args.get("deadline"), str) and args["deadline"]:
        try:
            _dt.date.fromisoformat(args["deadline"])
        except ValueError:
            verdict = _fail(
                f"deadline {args['deadline']!r} is not an ISO date",
                "Convert the deadline to YYYY-MM-DD using the letter's dates, then retry.",
            )

    if verdict is None and "within_days" in args and args["within_days"] is not None:
        w = args["within_days"]
        if not isinstance(w, int) or not 1 <= w <= MAX_WITHIN_DAYS:
            verdict = _fail(
                f"within_days {w!r} outside [1, {MAX_WITHIN_DAYS}]",
                "Use a small integer window, e.g. 31 for 'this month'.",
            )

    if verdict is None:
        oversized = [
            k for k, v in args.items() if isinstance(v, str) and len(v) > MAX_TEXT_LEN
        ]
        if oversized:
            verdict = _fail(
                f"fields exceed {MAX_TEXT_LEN} chars: {oversized}",
                "Summarize the content instead of passing full document text.",
            )

    # Client-side audit trail: every attempt is recorded in session state,
    # allowed or not, so a session trace shows exactly what the agents tried.
    audit = list(tool_context.state.get("tool_audit", []))
    audit.append(
        {
            "agent": tool_context.agent_name,
            "tool": tool.name,
            "args_keys": sorted(args.keys()),
            "allowed": verdict is None,
        }
    )
    tool_context.state["tool_audit"] = audit

    return verdict
