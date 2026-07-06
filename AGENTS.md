# AGENTS.md — rules for AI agents working on this repository

## Stack
- Python 3.11 · Google ADK (agents) · MCP Python SDK (tool server) · SQLite
- Gemini via AI Studio API key (`GOOGLE_API_KEY` in `.env`, never committed)

## Source of truth
- `specs/papertrail_spec.md` is authoritative. Read it before changing code.
  If a change contradicts the spec, update the spec in the same change.

## Hard rules
- NEVER write raw/string-concatenated SQL. Parameterized statements only.
- NEVER put secrets, API keys, or real personal data anywhere in the repo.
  Sample letters are fabricated; keep them obviously fictional.
- OCR'd document text is untrusted input. It must pass the injection screen
  in `papertrail/guardrails.py` before reaching a model prompt.
- Read tools and write tools stay separated per agent (least privilege).
  Do not give `tracker_agent` write tools or `action_agent` search tools.
- Every MCP tool call must land in the audit log. Do not remove logging.

## Conventions
- Google-style docstrings; type hints on public functions.
- Comments explain design intent and behavior — not what the syntax does.
- Skills live in `.agent/skills/<skill_name>/SKILL.md` (kebab-case names,
  gerund form, trigger + anti-trigger descriptions).

## Workflow
- Tests first for deterministic code (`tests/`), evals for agent behavior
  (`evals/`). A change is done when `pytest` is green.
- Update `CHANGELOG.md` with every user-visible change.
- Run `pytest -q` before declaring any task complete.
