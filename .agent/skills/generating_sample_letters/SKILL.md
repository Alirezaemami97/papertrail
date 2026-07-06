---
name: generating-sample-letters
description: |
  Generate fabricated official letters (Japanese or any language) as text and
  rendered PNG images for demos, tests, and evals. Use this skill when the
  user asks to "add a sample letter", "create test documents", or "make demo
  data". Do NOT use on real documents or real personal data — the repository
  must contain fictional data only.
version: 1.0.0
license: MIT
---

# Generating Sample Letters

## When to use
- The demo, eval suite, or README needs another example document.
- A new document type (e.g. school form) needs test coverage.

## When NOT to use
- Anything involving a real person's letter — never commit real documents.

## Workflow
1. Write the letter body as plain text in the source language. Make it
   realistic in register and layout, but keep the data obviously fictional:
   use the name 山田太郎 / Taro Yamada, addresses in the fictional
   "中央区役所前1-2-3", and round-ish amounts.
2. Include exactly the fields evals need: sender, at least one deadline, at
   least one amount, and one thing the recipient must do.
3. Render a PNG with `scripts/generate_sample_letters.py` (see
   `python scripts/generate_sample_letters.py --help`). It uses installed
   system CJK fonts; check the font exists before adding a new language.
4. Add the ground truth (expected type, deadline, amount) to
   `evals/ground_truth.json` so the LLM judge can score extraction accuracy.

## Examples
- Input: "add a health-insurance renewal letter" → Output: new entry in
  scripts/generate_sample_letters.py LETTERS list + regenerated PNG in
  sample_documents/ + ground-truth entry.

## Anti-patterns to avoid
- Don't embed personal data, real addresses, or real My Number-like digits.
- Don't hand-craft PNGs; always go through the script so letters stay
  reproducible.
