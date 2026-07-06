"""Tests for the MCP server dispatch layer (mcp_server/server.py).

The data layer has its own suite; these pin the behaviors that live in the
dispatcher itself: unknown-tool handling, the validation → audit → error-text
path, and the happy path returning JSON. The server module reads PAPERTRAIL_DB
at import, so each test reloads it against a fresh temp database.
"""

import asyncio
import importlib
import json
import sqlite3

import pytest

import mcp_server.server as server_module
from mcp_server import db


@pytest.fixture()
def server(tmp_path, monkeypatch):
    """Reload the server module pointed at an isolated database."""
    db_path = tmp_path / "dispatch.db"
    monkeypatch.setenv("PAPERTRAIL_DB", str(db_path))
    mod = importlib.reload(server_module)
    yield mod, db_path
    # Leave the module consistent with the ambient environment afterwards.
    monkeypatch.delenv("PAPERTRAIL_DB")
    importlib.reload(server_module)


def _audit_rows(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT tool, outcome FROM audit_log ORDER BY id").fetchall()
    conn.close()
    return [(r["tool"], r["outcome"]) for r in rows]


def test_unknown_tool_rejected_and_audited(server):
    mod, db_path = server
    result = asyncio.run(mod.call_tool("drop_all_tables", {}))
    assert result[0].text.startswith("Error: unknown tool")
    assert _audit_rows(db_path) == [("drop_all_tables", "rejected: unknown tool")]


def test_validation_error_returned_as_text_and_audited(server):
    mod, db_path = server
    result = asyncio.run(
        mod.call_tool("save_document", {"doc_type": "tax_notice"})  # missing fields
    )
    assert result[0].text.startswith("Error:")
    tool, outcome = _audit_rows(db_path)[0]
    assert tool == "save_document" and outcome.startswith("rejected")


def test_happy_path_returns_json_and_audits_ok(server):
    mod, db_path = server
    result = asyncio.run(
        mod.call_tool(
            "save_document",
            {
                "doc_type": "pension_notice",
                "sender": "Japan Pension Service",
                "language": "ja",
                "title": "Payment notice",
                "summary": "Premium due end of July.",
            },
        )
    )
    payload = json.loads(result[0].text)
    assert payload == {"document_id": 1}
    assert _audit_rows(db_path) == [("save_document", "ok")]
    # And the document is really in the store the tool claims it is.
    conn = db.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    conn.close()
