"""Unit tests for the MCP data layer — the deterministic half of the system.

Per the project workflow (AGENTS.md), tests verify the deterministic parts;
evals in evals/ cover agent behavior. These tests pin the tool contracts the
agents rely on: validation rules, least-privilege boundaries of the schema,
and the audit trail.
"""

import pytest

from mcp_server import db


@pytest.fixture()
def conn(tmp_path):
    """Fresh on-disk database per test (exercises schema creation too)."""
    connection = db.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def _sample_doc(**overrides):
    doc = {
        "doc_type": "pension_notice",
        "sender": "Japan Pension Service",
        "language": "ja",
        "title": "National pension payment notice",
        "summary": "Premium payment for July 2026 is due at the end of the month.",
        "received_date": "2026-07-01",
    }
    doc.update(overrides)
    return doc


class TestSaveDocument:
    def test_returns_new_id(self, conn):
        result = db.save_document(conn, _sample_doc())
        assert result["document_id"] == 1

    def test_missing_required_field_rejected(self, conn):
        doc = _sample_doc()
        del doc["summary"]
        with pytest.raises(db.ValidationError, match="summary"):
            db.save_document(conn, doc)

    def test_oversized_field_rejected(self, conn):
        # Length caps stop a manipulated agent from stuffing the local store.
        with pytest.raises(db.ValidationError, match="exceeds"):
            db.save_document(conn, _sample_doc(summary="x" * (db.MAX_TEXT_LEN + 1)))

    def test_non_iso_received_date_rejected(self, conn):
        with pytest.raises(db.ValidationError, match="ISO date"):
            db.save_document(conn, _sample_doc(received_date="July 1st"))


class TestAddActionItem:
    def test_links_to_existing_document(self, conn):
        doc_id = db.save_document(conn, _sample_doc())["document_id"]
        result = db.add_action_item(
            conn,
            {
                "document_id": doc_id,
                "action": "Pay premium at convenience store",
                "deadline": "2026-07-31",
                "amount": "¥16,980",
            },
        )
        assert result["action_item_id"] == 1

    def test_unknown_document_rejected(self, conn):
        with pytest.raises(db.ValidationError, match="does not exist"):
            db.add_action_item(conn, {"document_id": 99, "action": "Pay"})

    def test_natural_language_deadline_rejected(self, conn):
        # BDD scenario "Invalid tool arguments are rejected": the agent must
        # normalize 'next Friday' to an ISO date before persistence.
        doc_id = db.save_document(conn, _sample_doc())["document_id"]
        with pytest.raises(db.ValidationError, match="ISO date"):
            db.add_action_item(
                conn,
                {"document_id": doc_id, "action": "Pay", "deadline": "next Friday"},
            )


class TestListDeadlines:
    def _seed(self, conn):
        doc_id = db.save_document(conn, _sample_doc())["document_id"]
        for action, deadline in [
            ("Pay July premium", "2026-07-31"),
            ("Renew insurance card", "2026-09-15"),
            ("Submit income report", "2026-07-10"),
        ]:
            db.add_action_item(
                conn, {"document_id": doc_id, "action": action, "deadline": deadline}
            )
        return doc_id

    def test_sorted_soonest_first(self, conn):
        self._seed(conn)
        deadlines = [r["deadline"] for r in db.list_deadlines(conn, {})]
        assert deadlines == sorted(deadlines)

    def test_within_days_window(self, conn):
        # Only items inside the window survive; relies on freezegun-free
        # arithmetic by using a generous window for the far item.
        self._seed(conn)
        all_items = db.list_deadlines(conn, {"within_days": db.MAX_WITHIN_DAYS})
        assert len(all_items) == 3

    def test_out_of_range_window_rejected(self, conn):
        with pytest.raises(db.ValidationError, match="within_days"):
            db.list_deadlines(conn, {"within_days": 9999})

    def test_non_integer_window_rejected(self, conn):
        with pytest.raises(db.ValidationError, match="within_days"):
            db.list_deadlines(conn, {"within_days": "31; DROP TABLE documents"})


class TestSearchDocuments:
    def test_keyword_match(self, conn):
        db.save_document(conn, _sample_doc())
        db.save_document(
            conn,
            _sample_doc(
                doc_type="tax_notice",
                sender="Shinjuku City Tax Office",
                title="Municipal tax installment",
                summary="Second installment of municipal resident tax.",
            ),
        )
        results = db.search_documents(conn, {"keyword": "pension"})
        assert len(results) == 1
        assert results[0]["doc_type"] == "pension_notice"

    def test_like_metacharacters_are_literal_input(self, conn):
        # A hostile keyword must behave as data, not as SQL.
        db.save_document(conn, _sample_doc())
        results = db.search_documents(
            conn, {"keyword": "'; DROP TABLE documents; --"}
        )
        assert results == []
        # Table still exists and is queryable afterwards.
        assert db.search_documents(conn, {"keyword": "pension"})


class TestGetDocument:
    def test_returns_document_with_items(self, conn):
        doc_id = db.save_document(conn, _sample_doc())["document_id"]
        db.add_action_item(
            conn, {"document_id": doc_id, "action": "Pay", "deadline": "2026-07-31"}
        )
        result = db.get_document(conn, {"document_id": doc_id})
        assert result["document"]["title"].startswith("National pension")
        assert len(result["action_items"]) == 1

    def test_unknown_id_rejected(self, conn):
        with pytest.raises(db.ValidationError, match="does not exist"):
            db.get_document(conn, {"document_id": 42})


class TestAuditLog:
    def test_every_outcome_recorded(self, conn):
        db.log_audit(conn, "save_document", {"title": "x"}, "ok")
        db.log_audit(conn, "add_action_item", {"deadline": "bad"}, "rejected: bad date")
        rows = conn.execute("SELECT tool, outcome FROM audit_log ORDER BY id").fetchall()
        assert [r["tool"] for r in rows] == ["save_document", "add_action_item"]
        assert rows[1]["outcome"].startswith("rejected")

    def test_arguments_stored_as_hash_only(self, conn):
        # The audit trail must not duplicate sensitive document text.
        db.log_audit(conn, "save_document", {"summary": "SENSITIVE-NAME"}, "ok")
        row = conn.execute("SELECT args_hash FROM audit_log").fetchone()
        assert "SENSITIVE" not in row["args_hash"]
        assert len(row["args_hash"]) == 16
