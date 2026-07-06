# Deploying PaperTrail

Judging does not require a live endpoint, and PaperTrail is deliberately
local-first (your documents stay on your machine). But the same code deploys
to Google Cloud Run unchanged — the deployment target only swaps environment
variables, never code.

## Option A — ADK's built-in Cloud Run deploy (recommended)

Prereqs: a GCP project with billing, `gcloud` CLI authenticated
(`gcloud auth login`), and the Cloud Run + Cloud Build APIs enabled.

```bash
# from the repo root
adk deploy cloud_run \
  --project <YOUR_PROJECT_ID> \
  --region us-central1 \
  --service_name papertrail \
  --with_ui \
  papertrail
```

ADK containerizes the agent, pushes it, and prints the service URL.

Set the runtime environment on the service (Console → Cloud Run →
papertrail → Edit & deploy new revision → Variables & secrets):

| Variable | Value | Note |
|---|---|---|
| `GOOGLE_API_KEY` | *(secret)* | Store in Secret Manager, reference as secret — never as plain text |
| `PAPERTRAIL_MODEL` | `gemini-3.5-flash` | or any vision-capable Gemini model |
| `PAPERTRAIL_OUTPUT_LANGUAGE` | `English` | default explanation language |

## Option B — manual container (the provided Dockerfile)

```bash
gcloud builds submit --tag gcr.io/<PROJECT>/papertrail
gcloud run deploy papertrail \
  --image gcr.io/<PROJECT>/papertrail \
  --region us-central1 \
  --set-secrets GOOGLE_API_KEY=papertrail-api-key:latest \
  --allow-unauthenticated
```

## Production notes (what changes beyond the demo)

- **Persistence:** Cloud Run's filesystem is ephemeral. Point
  `PAPERTRAIL_DB` at a mounted volume (Cloud Run volume mounts + Filestore)
  or swap the MCP server's SQLite connection for Cloud SQL — the agents are
  unaffected either way because the MCP tool contract is the boundary.
- **Identity:** put the service behind IAP or Cloud Run authentication; a
  household's document store must never be `--allow-unauthenticated` with
  real data.
- **Sessions:** `adk web`'s in-memory sessions are per-instance. For real
  multi-user service, configure a persistent ADK session service.
- **Observability:** enable Cloud Trace for agent-level traces; the MCP
  server's `audit_log` table plus session `tool_audit` state give you the
  action-level trail.
