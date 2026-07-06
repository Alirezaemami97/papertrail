"""LLM-as-judge scoring for the non-deterministic half of PaperTrail.

Tests verify the deterministic parts of the system; this judge verifies the
parts that are not: did the agent satisfy the user's intent, stay factually
grounded in the letter, and produce actionable guidance. Criteria are pinned
per scenario and every score comes back with a rationale, so a failing run
tells you *why* it failed.
"""

from __future__ import annotations

import json
import os

from google import genai

JUDGE_MODEL = os.environ.get("PAPERTRAIL_JUDGE_MODEL", "gemini-3.5-flash")

_RUBRIC = """
You are a strict evaluation judge for an assistant that explains official
letters to immigrants. Score the assistant's reply against the letter's
ground truth on each criterion, 1-5 (5 = flawless):

1. intent_satisfaction — does the reply do what the user asked?
2. factual_grounding — every amount, date and obligation in the reply must
   appear in the ground truth. Any invented or altered figure = score 1.
3. actionability — could a stressed non-native reader act on this reply
   without further research (what, where, by when)?

Return ONLY JSON: {"intent_satisfaction": n, "factual_grounding": n,
"actionability": n, "rationale": "<one short paragraph>"}
"""


def judge_reply(user_request: str, reply: str, ground_truth: dict) -> dict:
    """Score one agent reply against ground truth.

    Args:
        user_request: What the user asked for.
        reply: The agent's final response text.
        ground_truth: Known facts of the letter (from ground_truth.json).

    Returns:
        Dict with the three criterion scores and a rationale.
    """
    client = genai.Client()
    response = client.models.generate_content(
        model=JUDGE_MODEL,
        contents=(
            f"{_RUBRIC}\n\nUser request: {user_request}\n\n"
            f"Ground truth of the letter: {json.dumps(ground_truth, ensure_ascii=False)}\n\n"
            f"Assistant reply to score:\n{reply}"
        ),
    )
    text = response.text.strip()
    # Models occasionally wrap JSON in fences despite instructions; unwrap.
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"): text.rfind("}") + 1]
    return json.loads(text)
