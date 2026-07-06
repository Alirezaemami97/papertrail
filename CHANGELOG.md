# Changelog

## 2026-07-06

- Pin aiohttp>=3.10 (google-genai's async transport crashes with older
  versions) and add a troubleshooting section to the README.

- Close the image injection path: quarantine intake extractions that carry
  injected instructions out of a letter photo, before they reach session
  state (after_model screen on intake_agent).
- Add dispatch-layer tests for the MCP server (unknown tool, validation
  rejection, happy path) and embed the rendered architecture diagram in the
  README.

- Add spec-driven scaffold: technical spec with BDD scenarios, AGENTS.md
  rules, project GEMINI.md.
- Add custom MCP server over local SQLite (fixed tool surface, parameterized
  SQL, server-side audit log) with full unit-test coverage.
- Add ADK multi-agent system: coordinator + intake (vision), explainer,
  action, tracker specialists with least-privilege MCP tool slices.
- Add deterministic security callbacks: prompt-injection screen
  (before_model) and tool-argument validation + client-side audit
  (before_tool), both unit-tested.
- Add agent skills: maintaining-docs, generating-sample-letters.
- Add fabricated Japanese sample letters (pension, resident tax, health
  insurance) as text + rendered PNG, plus an injection-test fixture.
- Add evaluation suite: trajectory checks and LLM-as-judge scoring against
  ground truth, with isolated eval database.
- Add optional human-in-the-loop confirmation for database writes
  (PAPERTRAIL_CONFIRM_WRITES).
- Add Cloud Run deployment guide and Dockerfile.
