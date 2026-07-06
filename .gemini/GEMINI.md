# PaperTrail — project DNA (Gemini/Antigravity context)

You are working on PaperTrail: a privacy-first multi-agent system that decodes
official letters for immigrants (Japanese showcase, language-agnostic core).

Priorities, in order:
1. Follow `specs/papertrail_spec.md` — it is the source of truth.
2. Follow the hard rules in `AGENTS.md` (security, least privilege, no secrets).
3. Keep the demo path healthy: `adk web` from the repo root must always work.

When asked to extend the system, prefer adding an MCP tool or a skill over
widening an agent's prompt. Keep agents single-purpose.
