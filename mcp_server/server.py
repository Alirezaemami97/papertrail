"""PaperTrail MCP server — exposes the local household document store.

Follows the "one integration, every framework" pattern: this stdio server is
the *only* path to the SQLite database. Any MCP-compatible client (the ADK
agents in this repo today, another framework tomorrow) gets the same narrow,
audited contract.

Security posture (see specs/papertrail_spec.md §4):
- stdio transport only; no network port is ever opened.
- Fixed tool surface; no raw SQL is accepted from callers.
- Deterministic argument validation server-side (defense in depth — the ADK
  client also validates in a before_tool callback, but the server does not
  trust its clients).
- Every call, valid or not, lands in the audit_log table.

Run standalone for inspection:  python -m mcp_server.server
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from mcp_server import db

# The database lives in a gitignored directory next to the repo root by
# default; PAPERTRAIL_DB lets tests and deployments relocate it.
DB_PATH = os.environ.get(
    "PAPERTRAIL_DB", str(Path(__file__).resolve().parent.parent / "data" / "papertrail.db")
)

server = Server("papertrail-documents")

# Dispatch table: tool name -> (handler, access). The access flag is exposed
# in each description so LLM callers (and human auditors) can see which tools
# mutate state — the ADK side uses the same split for least-privilege wiring.
_HANDLERS = {
    "save_document": (db.save_document, "write"),
    "add_action_item": (db.add_action_item, "write"),
    "list_deadlines": (db.list_deadlines, "read"),
    "search_documents": (db.search_documents, "read"),
    "get_document": (db.get_document, "read"),
}


@server.list_tools()
async def list_tools() -> list[Tool]:
    """Declare the fixed tool surface of the document store."""
    text = {"type": "string", "maxLength": db.MAX_TEXT_LEN}
    iso_date = {
        "type": "string",
        "description": "ISO date YYYY-MM-DD. Normalize relative dates before calling.",
    }
    return [
        Tool(
            name="save_document",
            description=(
                "[write] Persist an analyzed official letter in the local, private "
                "household store. Call once per letter, before adding action items."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "doc_type": {**text, "description": "e.g. tax_notice, pension_notice"},
                    "sender": {**text, "description": "Issuing office or organization"},
                    "language": {**text, "description": "Source language code, e.g. ja"},
                    "title": {**text, "description": "Short human-readable title"},
                    "summary": {**text, "description": "2-4 sentence plain summary"},
                    "received_date": iso_date,
                },
                "required": ["doc_type", "sender", "language", "title", "summary"],
            },
        ),
        Tool(
            name="add_action_item",
            description=(
                "[write] Record one obligation from a saved letter (what to do, "
                "by when, how much, what to bring). Requires a document_id from "
                "save_document."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "document_id": {"type": "integer"},
                    "action": {**text, "description": "Imperative, e.g. 'Pay premium at konbini'"},
                    "deadline": iso_date,
                    "amount": {**text, "description": "Amount with currency, e.g. '¥16,980'"},
                    "required_items": {**text, "description": "Documents/items needed"},
                },
                "required": ["document_id", "action"],
            },
        ),
        Tool(
            name="list_deadlines",
            description=(
                "[read] Upcoming open obligations across ALL stored letters, "
                "soonest first. Use within_days to bound the window (e.g. 31 "
                "for 'this month')."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "within_days": {"type": "integer", "minimum": 1, "maximum": db.MAX_WITHIN_DAYS}
                },
            },
        ),
        Tool(
            name="search_documents",
            description=(
                "[read] Keyword search over stored letters (title, summary, "
                "sender, type). Returns matching document records."
            ),
            inputSchema={
                "type": "object",
                "properties": {"keyword": {**text, "description": "Search keyword"}},
                "required": ["keyword"],
            },
        ),
        Tool(
            name="get_document",
            description="[read] Full stored letter plus its action items, by document_id.",
            inputSchema={
                "type": "object",
                "properties": {"document_id": {"type": "integer"}},
                "required": ["document_id"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Dispatch a tool call through validation, execution and audit logging."""
    conn = db.connect(DB_PATH)
    try:
        entry = _HANDLERS.get(name)
        if entry is None:
            db.log_audit(conn, name, arguments, "rejected: unknown tool")
            return [TextContent(type="text", text=f"Error: unknown tool '{name}'")]
        handler, _access = entry
        try:
            result = handler(conn, arguments)
        except db.ValidationError as exc:
            # Validation failures are auditable events too: a burst of them
            # is the signature of a manipulated or drifting agent.
            db.log_audit(conn, name, arguments, f"rejected: {exc}")
            return [TextContent(type="text", text=f"Error: {exc}")]
        db.log_audit(conn, name, arguments, "ok")
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]
    finally:
        conn.close()


async def main() -> None:
    """Serve the document store over stdio."""
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
