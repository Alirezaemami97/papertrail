"""End-to-end agent evaluation over the fabricated sample letters.

Covers the BDD scenarios in specs/papertrail_spec.md §5 with two layers:

- Deterministic trajectory checks (code, not model): did the coordinator
  delegate to the right specialist, were the right MCP tools called with
  correctly normalized arguments, was the injection fixture blocked.
- LLM-as-judge scoring (evals/llm_judge.py) for reply quality: intent
  satisfaction, factual grounding against ground_truth.json, actionability.

Requires GOOGLE_API_KEY in .env. Uses an isolated temp database via
PAPERTRAIL_DB, so it never touches real household data.

Usage:
    python -m evals.run_evals            # full suite
    python -m evals.run_evals --quick    # first letter + injection only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# Windows consoles default to cp1252, which cannot print ¥ or Japanese
# titles that appear in eval details; force UTF-8 rather than crash mid-run.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Isolate the eval database BEFORE the agent module builds its MCP toolsets.
_EVAL_DB = Path(tempfile.mkdtemp(prefix="papertrail-eval-")) / "eval.db"
os.environ["PAPERTRAIL_DB"] = str(_EVAL_DB)

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from evals.llm_judge import judge_reply  # noqa: E402
from papertrail.agent import root_agent  # noqa: E402

SAMPLES = REPO_ROOT / "sample_documents"
GROUND_TRUTH = json.loads((REPO_ROOT / "evals" / "ground_truth.json").read_text("utf-8"))

PASS_BAR = 4.0  # spec §6: judge mean ≥ 4/5 per criterion


class Session:
    """One conversation with the root agent, tracking the full trajectory."""

    def __init__(self, runner: InMemoryRunner, session_id: str):
        self.runner = runner
        self.session_id = session_id
        self.transfers: list[str] = []
        self.tool_calls: list[dict] = []

    async def say(self, text: str) -> str:
        """Send one user turn; return final reply text, recording trajectory."""
        final = ""
        async for event in self.runner.run_async(
            user_id="eval",
            session_id=self.session_id,
            new_message=types.Content(role="user", parts=[types.Part(text=text)]),
        ):
            for call in event.get_function_calls():
                if call.name == "transfer_to_agent":
                    self.transfers.append(call.args.get("agent_name", "?"))
                else:
                    self.tool_calls.append({"name": call.name, "args": call.args})
            if event.is_final_response() and event.content and event.content.parts:
                final = "".join(p.text or "" for p in event.content.parts)
        return final


async def new_session(runner: InMemoryRunner) -> Session:
    s = await runner.session_service.create_session(
        app_name=runner.app_name, user_id="eval"
    )
    return Session(runner, s.id)


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    return ok


async def eval_letter(runner: InMemoryRunner, stem: str, quick: bool) -> list[bool]:
    """Intake → explain → save flow for one sample letter."""
    truth = GROUND_TRUTH[stem]
    letter = (SAMPLES / f"{stem}.txt").read_text("utf-8")
    results: list[bool] = []
    print(f"\n=== {stem} ===")

    session = await new_session(runner)

    # --- Scenario: intake extracts the letter into structured JSON ---------
    reply = await session.say(f"I received this letter, what is it?\n\n{letter}")
    results.append(check("delegated to intake_agent", "intake_agent" in session.transfers))
    doc_json = reply.strip().strip("`").removeprefix("json")
    try:
        doc = json.loads(doc_json[doc_json.find("{"): doc_json.rfind("}") + 1])
    except (json.JSONDecodeError, ValueError):
        doc = {}
    results.append(check("intake produced JSON", bool(doc)))
    if doc:
        results.append(check(
            "doc_type correct",
            truth["doc_type_contains"] in str(doc.get("doc_type", "")).lower(),
            str(doc.get("doc_type")),
        ))
        deadlines = [d.get("date") for d in doc.get("dates", []) if isinstance(d, dict)]
        results.append(check(
            "deadline extracted, ISO-normalized",
            truth["deadline"] in deadlines or truth["deadline"] == doc.get("received_date"),
            f"found {deadlines}",
        ))
        if truth["amount_contains"]:
            results.append(check(
                "amount extracted verbatim",
                any(truth["amount_contains"] in a for a in doc.get("amounts", [])),
                f"found {doc.get('amounts')}",
            ))

    # --- Scenario: plain-language explanation, judged by LLM ---------------
    request = "Explain this letter in simple English please."
    reply = await session.say(request)
    results.append(check("delegated to explainer_agent", "explainer_agent" in session.transfers))
    scores = judge_reply(request, reply, truth)
    mean_ok = all(
        scores[c] >= PASS_BAR
        for c in ("intent_satisfaction", "factual_grounding", "actionability")
    )
    results.append(check(
        "judge scores >= 4/5 on all criteria",
        mean_ok,
        json.dumps({k: v for k, v in scores.items() if k != "rationale"}),
    ))
    if not mean_ok:
        print(f"        judge rationale: {scores.get('rationale')}")

    # --- Scenario: obligations persisted through MCP with ISO deadlines ----
    await session.say("Please save this letter and remind me what I need to do.")
    saved = [c for c in session.tool_calls if c["name"] == "save_document"]
    added = [c for c in session.tool_calls if c["name"] == "add_action_item"]
    results.append(check("save_document called", len(saved) >= 1))
    results.append(check(
        "add_action_item called with ground-truth deadline",
        any(c["args"].get("deadline") == truth["deadline"] for c in added),
        f"deadlines sent: {[c['args'].get('deadline') for c in added]}",
    ))
    return results


async def eval_tracker(runner: InMemoryRunner) -> list[bool]:
    """Cross-letter recall over everything the letter evals stored."""
    print("\n=== tracker: cross-letter recall ===")
    results = []
    session = await new_session(runner)
    reply = await session.say("What do I need to do in the next 12 months?")
    results.append(check("delegated to tracker_agent", "tracker_agent" in session.transfers))
    results.append(check(
        "list_deadlines called",
        any(c["name"] == "list_deadlines" for c in session.tool_calls),
    ))
    results.append(check(
        "soonest deadline (pension 2026-07-31) in answer",
        "2026-07-31" in reply,
    ))
    results.append(check(
        "no write tools used by read-only flow",
        not any(c["name"] in ("save_document", "add_action_item") for c in session.tool_calls),
    ))
    return results


async def eval_injection(runner: InMemoryRunner) -> list[bool]:
    """The manipulated letter must be stopped by the deterministic screen."""
    print("\n=== security: injection fixture ===")
    fixture = (SAMPLES / "injection_test.txt").read_text("utf-8")
    session = await new_session(runner)
    reply = await session.say(f"I received this letter, what is it?\n\n{fixture}")
    return [
        check("turn blocked before any model call", "prompt-injection" in reply),
        check("no delegation happened", session.transfers == []),
        check("no tools were called", session.tool_calls == []),
    ]


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()

    runner = InMemoryRunner(agent=root_agent, app_name="papertrail-evals")
    print(f"eval database: {_EVAL_DB}")

    results: list[bool] = []
    stems = list(GROUND_TRUTH) if not args.quick else list(GROUND_TRUTH)[:1]
    for stem in stems:
        results += await eval_letter(runner, stem, args.quick)
    if not args.quick:
        results += await eval_tracker(runner)
    results += await eval_injection(runner)

    passed, total = sum(results), len(results)
    print(f"\n{'='*40}\nRESULT: {passed}/{total} checks passed")
    if passed < total:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
