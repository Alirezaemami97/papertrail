"""Data layer for the PaperTrail MCP server.

Every function here takes an explicit sqlite3 connection so the layer is
trivially unit-testable against an in-memory database. All statements are
parameterized — string-built SQL is forbidden in this repository (see
AGENTS.md). The MCP server exposes *only* these operations; callers never
get a raw SQL surface, which keeps the tool contract as narrow as the schema.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

# Bounds chosen so a confused or manipulated model cannot stuff the local DB
# with megabytes of text or query decades of "upcoming" deadlines.
MAX_TEXT_LEN = 4000
MAX_WITHIN_DAYS = 366

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_type      TEXT NOT NULL,
    sender        TEXT NOT NULL,
    language      TEXT NOT NULL,
    title         TEXT NOT NULL,
    summary       TEXT NOT NULL,
    received_date TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS action_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id    INTEGER NOT NULL REFERENCES documents(id),
    action         TEXT NOT NULL,
    deadline       TEXT,
    amount         TEXT,
    required_items TEXT,
    status         TEXT NOT NULL DEFAULT 'open',
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Server-side half of the audit trail (the ADK client keeps a per-session
-- log in state["tool_audit"]). Arguments are stored as a hash: the trail
-- proves *that* and *what kind of* call happened without duplicating
-- potentially sensitive document text into a second table.
CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL DEFAULT (datetime('now')),
    tool      TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    outcome   TEXT NOT NULL
);
"""


class ValidationError(ValueError):
    """Raised when a tool argument fails deterministic validation."""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open (creating if needed) the PaperTrail database.

    Args:
        db_path: Filesystem path; parent directories are created.

    Returns:
        A connection with the schema applied and row factory set.
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _require_text(value: Any, field: str, *, required: bool = True) -> str | None:
    """Validate a text field: type, presence, and length cap."""
    if value is None or value == "":
        if required:
            raise ValidationError(f"'{field}' is required")
        return None
    if not isinstance(value, str):
        raise ValidationError(f"'{field}' must be a string")
    if len(value) > MAX_TEXT_LEN:
        raise ValidationError(f"'{field}' exceeds {MAX_TEXT_LEN} characters")
    return value


def _require_iso_date(value: Any, field: str, *, required: bool = False) -> str | None:
    """Validate an ISO date (YYYY-MM-DD). Rejects 'next Friday' style input.

    The explicit format requirement forces the calling agent to normalize
    dates *before* persistence, so the tracker can sort deadlines reliably.
    """
    if value is None or value == "":
        if required:
            raise ValidationError(f"'{field}' is required")
        return None
    if not isinstance(value, str):
        raise ValidationError(f"'{field}' must be a string in YYYY-MM-DD format")
    try:
        _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(
            f"'{field}' must be an ISO date (YYYY-MM-DD), got {value!r}"
        ) from exc
    return value


def log_audit(conn: sqlite3.Connection, tool: str, arguments: dict, outcome: str) -> None:
    """Record a tool invocation in the immutable audit trail."""
    args_hash = hashlib.sha256(
        json.dumps(arguments, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]
    conn.execute(
        "INSERT INTO audit_log (tool, args_hash, outcome) VALUES (?, ?, ?)",
        (tool, args_hash, outcome),
    )
    conn.commit()


def save_document(conn: sqlite3.Connection, args: dict) -> dict:
    """Insert a document record and return its id."""
    row = (
        _require_text(args.get("doc_type"), "doc_type"),
        _require_text(args.get("sender"), "sender"),
        _require_text(args.get("language"), "language"),
        _require_text(args.get("title"), "title"),
        _require_text(args.get("summary"), "summary"),
        _require_iso_date(args.get("received_date"), "received_date"),
    )
    cur = conn.execute(
        "INSERT INTO documents (doc_type, sender, language, title, summary,"
        " received_date) VALUES (?, ?, ?, ?, ?, ?)",
        row,
    )
    conn.commit()
    return {"document_id": cur.lastrowid}


def add_action_item(conn: sqlite3.Connection, args: dict) -> dict:
    """Insert an obligation linked to an existing document."""
    document_id = args.get("document_id")
    if not isinstance(document_id, int):
        raise ValidationError("'document_id' must be an integer")
    exists = conn.execute(
        "SELECT 1 FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if exists is None:
        raise ValidationError(f"document_id {document_id} does not exist")

    cur = conn.execute(
        "INSERT INTO action_items (document_id, action, deadline, amount,"
        " required_items) VALUES (?, ?, ?, ?, ?)",
        (
            document_id,
            _require_text(args.get("action"), "action"),
            _require_iso_date(args.get("deadline"), "deadline"),
            _require_text(args.get("amount"), "amount", required=False),
            _require_text(args.get("required_items"), "required_items", required=False),
        ),
    )
    conn.commit()
    return {"action_item_id": cur.lastrowid}


def list_deadlines(conn: sqlite3.Connection, args: dict) -> list[dict]:
    """Open obligations ordered soonest-first, optionally within N days."""
    within_days = args.get("within_days")
    if within_days is not None:
        if not isinstance(within_days, int) or not 1 <= within_days <= MAX_WITHIN_DAYS:
            raise ValidationError(
                f"'within_days' must be an integer in [1, {MAX_WITHIN_DAYS}]"
            )

    query = (
        "SELECT a.id, a.document_id, d.title AS document_title, a.action,"
        " a.deadline, a.amount, a.required_items, a.status"
        " FROM action_items a JOIN documents d ON d.id = a.document_id"
        " WHERE a.status = 'open' AND a.deadline IS NOT NULL"
    )
    params: list[Any] = []
    if within_days is not None:
        query += " AND a.deadline <= date('now', ?)"
        params.append(f"+{within_days} days")
    query += " ORDER BY a.deadline ASC"
    return [dict(r) for r in conn.execute(query, params).fetchall()]


def search_documents(conn: sqlite3.Connection, args: dict) -> list[dict]:
    """Keyword search over document titles, summaries, senders and types.

    The keyword is bound as a parameter inside a LIKE pattern — the caller
    never influences the SQL text itself.
    """
    keyword = _require_text(args.get("keyword"), "keyword")
    pattern = f"%{keyword}%"
    rows = conn.execute(
        "SELECT id, doc_type, sender, language, title, summary, received_date"
        " FROM documents"
        " WHERE title LIKE ? OR summary LIKE ? OR sender LIKE ? OR doc_type LIKE ?"
        " ORDER BY created_at DESC",
        (pattern, pattern, pattern, pattern),
    ).fetchall()
    return [dict(r) for r in rows]


def get_document(conn: sqlite3.Connection, args: dict) -> dict:
    """Full document record plus its action items."""
    document_id = args.get("document_id")
    if not isinstance(document_id, int):
        raise ValidationError("'document_id' must be an integer")
    doc = conn.execute(
        "SELECT * FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    if doc is None:
        raise ValidationError(f"document_id {document_id} does not exist")
    items = conn.execute(
        "SELECT * FROM action_items WHERE document_id = ? ORDER BY deadline ASC",
        (document_id,),
    ).fetchall()
    return {"document": dict(doc), "action_items": [dict(r) for r in items]}
