---
name: maintaining-docs
description: |
  Update README.md and CHANGELOG.md whenever code changes alter behavior,
  setup steps, tools, or architecture. Use this skill when the user asks to
  "finish a feature", "prepare a commit", or "sync the docs". Do NOT use for
  drafting external content (writeups, blog posts) or for editing the spec —
  specs/papertrail_spec.md changes only by explicit request.
version: 1.0.0
license: MIT
---

# Maintaining Docs

## When to use
- A change added/removed/renamed an agent, MCP tool, guardrail, env var,
  file, or setup step.
- A task is about to be declared "done" (docs are part of done).

## When NOT to use
- Pure refactors with zero user-visible change.
- Kaggle writeup or video material — those live outside the repo.

## Workflow
1. Diff the change against `README.md`: architecture table, setup steps,
   env vars (`.env.example` must match), tool list. Fix drift.
2. Add one `CHANGELOG.md` entry under today's date: imperative, one line,
   user-visible framing ("Add Persian output to demo", not "edit prompts.py").
3. If behavior changed, check `specs/papertrail_spec.md` still matches. If it
   does not, STOP and tell the user the spec needs an amendment — never
   silently rewrite the spec (it is the source of truth).

## Examples
- Input: "added a new delete_document MCP tool" → Output: README tool table
  row + CHANGELOG entry + warning that spec §3.2 must be amended.

## Anti-patterns to avoid
- Don't paraphrase the spec into the README; link to it.
- Don't write changelog entries about internal file names.
- Don't touch version numbers unless asked.
