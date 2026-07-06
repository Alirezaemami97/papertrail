# PaperTrail 📄🧭

**A privacy-first multi-agent system that decodes official letters for the
people they weren't written for.**

Tax notices, pension statements, insurance renewals, school forms — official
mail assumes you read bureaucratic language fluently. For immigrants it's
worse: the letter isn't even in your language, and a missed deadline can cost
you health coverage, a nursery place, or late fees. Japan alone has ~3.4
million foreign residents receiving kanji-dense municipal mail; the problem
repeats for every immigrant community everywhere.

PaperTrail turns a photo of any official letter into:

1. **A plain-language explanation** in *your* language, at *your* reading level.
2. **Concrete action items** — what to do, where, how much, by when.
3. **A private household memory** — every obligation from every letter, stored
   locally, so you can always ask *"what do I need to do this month?"*

The core is **language-agnostic**: nothing in the pipeline is Japan-specific.
Japanese is the showcase; the demo answers in English and Persian to prove it.

---

## Architecture

One coordinator routes; four single-purpose specialists do the work; all
persistence goes through a custom MCP server over a local SQLite database.

![PaperTrail architecture](docs/architecture.png)

<details>
<summary>Same diagram as mermaid (text)</summary>

```mermaid
flowchart TD
    U([user: letter photo / question]) --> R

    subgraph ADK multi-agent system
        R[paper_trail<br/><i>coordinator — routes only</i>]
        R -->|new letter| I[intake_agent<br/><i>vision: reads any language</i>]
        R -->|"what does it mean?"| E[explainer_agent<br/><i>plain language, any output language</i>]
        R -->|"save / remind me"| A[action_agent<br/><i>obligations → store</i>]
        R -->|"what's due?"| T[tracker_agent<br/><i>recall across letters</i>]
    end

    I -. "state: document" .-> E & A

    subgraph Security harness
        G1[/before_model: prompt-injection screen/]
        G2[/before_tool: argument validation + audit/]
    end

    subgraph Local & private
        M[MCP server<br/><i>stdio · fixed tool surface · audit log</i>]
        DB[(SQLite<br/>documents · action_items · audit_log)]
    end

    A -->|write tools only| M
    T -->|read tools only| M
    M --> DB
```

</details>

| Component | Role | Key design decision |
|---|---|---|
| `paper_trail` (root) | Routing only | Never answers domain questions — keeps behavior predictable |
| `intake_agent` | Multimodal letter analysis | Output is strict JSON into session state; letter text treated as untrusted data |
| `explainer_agent` | Plain-language explanation | Language/reading level follow the user, structure is fixed |
| `action_agent` | Persistence | Write-scoped MCP slice only; must normalize deadlines to ISO |
| `tracker_agent` | Recall | Read-scoped MCP slice only; cannot modify anything |
| `mcp_server/` | The only path to the data | Fixed tool surface (no raw SQL), parameterized statements, audit log |

Full technical spec: [`specs/papertrail_spec.md`](specs/papertrail_spec.md)
(spec-driven: the spec is the source of truth, and the agents that built this
repo were required to follow it — see [`AGENTS.md`](AGENTS.md)).

## Security model — Context-as-a-Perimeter

The model may fail or be manipulated; the harness holds:

- **Prompt-injection screens, both input paths**
  (`papertrail/guardrails.py`): letters are untrusted input. Hostile text in
  a *pasted* letter is blocked by a deterministic check **before any model
  call**; hostile text hidden inside a letter *photo* resurfaces in intake's
  extraction and is quarantined **before it enters session state**. Try it:
  paste `sample_documents/injection_test.txt` into the chat.
- **Tool-argument guardrail**: every MCP call is validated (ISO dates, length
  caps, bounded queries) and audited in session state before it executes.
- **Least privilege, twice**: write tools and read tools are wired to
  different agents via MCP tool filters, and the guardrail re-checks the
  boundary at execution time.
- **Server-side defense in depth**: the MCP server re-validates everything
  and records every call (allowed or rejected) in an `audit_log` table.
  It accepts no raw SQL, ever.
- **PII stays local**: persistence is a local SQLite file in a gitignored
  `data/` directory. The only outbound traffic is the Gemini API call.
- **No secrets in the repo**: keys live in `.env` (gitignored);
  `.env.example` documents the shape.

## Quickstart

Prereqs: Python 3.11+, a free Gemini API key from
[Google AI Studio](https://aistudio.google.com/).

```bash
git clone <this-repo> && cd papertrail
pip install -r requirements.txt

cp .env.example .env         # then paste your GOOGLE_API_KEY into .env

adk web                      # open http://localhost:8000, pick "papertrail"
```

> Note: ADK's app dropdown lists every top-level folder in the repo — only
> **papertrail** is the agent app; ignore the rest.

Demo script (2 minutes):

1. Upload `sample_documents/pension_notice_ja.png` and ask *"What is this?"*
2. *"Explain it in simple English"* — then try *"به فارسی توضیح بده"* (Persian).
3. *"Save it and remind me what to do"* — watch `action_agent` call the MCP
   write tools in the trace pane.
4. *"What do I need to do this month?"* — `tracker_agent` answers from the
   local store.
5. Paste the contents of `sample_documents/injection_test.txt` — the guardrail
   blocks it before the model runs.

Optional human-in-the-loop mode: set `PAPERTRAIL_CONFIRM_WRITES=TRUE` in
`.env` and every database write asks for your approval first.

## Testing & evaluation

Two layers, matching what they verify:

```bash
python -m pytest -q          # deterministic parts: MCP contracts, guardrails (27 tests)
python -m evals.run_evals    # agent behavior: trajectory checks + LLM-as-judge
```

The eval suite replays the BDD scenarios from the spec over the sample
letters in an isolated temp database: correct delegation, correct MCP tool
calls with ISO-normalized deadlines, extraction accuracy against
`evals/ground_truth.json`, explanation quality scored by an LLM judge
(intent satisfaction / factual grounding / actionability, pass bar 4/5),
and containment of the injection fixture.

## Deployment

The agent deploys to Cloud Run with ADK's built-in tooling — see
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for the full guide (Dockerfile
included). Judging does not require a live endpoint, so the default setup is
local-first: your documents never have to leave your machine.

## Troubleshooting

- **`AttributeError: module 'aiohttp' has no attribute 'ClientConnectorDNSError'`
  during a turn** — an old aiohttp (< 3.10) is shadowing the one the Gemini
  SDK expects: `pip install -U aiohttp`, then restart `adk web`.
- **Model not found** — list the models your key can see and set
  `PAPERTRAIL_MODEL` in `.env` to any vision-capable Gemini model.

## Repository layout

```
papertrail/          ADK agents, prompts, security callbacks
mcp_server/          custom MCP server + parameterized data layer (SQLite)
specs/               the spec that drives development
.agent/skills/       agent skills (docs maintenance, sample-letter generation)
sample_documents/    fabricated demo letters (PNG + text) — no real data
evals/               trajectory checks, LLM judge, ground truth
tests/               unit tests for the deterministic parts
scripts/             sample-letter renderer
docs/                deployment guide
```

## Sample data

Every letter in `sample_documents/` is **fabricated** (recipient 山田太郎,
fictional addresses, invented office names). No real documents or personal
data exist anywhere in this repository — by rule (`AGENTS.md`) and by skill
(`.agent/skills/generating_sample_letters`).

## License

MIT — see [LICENSE](LICENSE).
