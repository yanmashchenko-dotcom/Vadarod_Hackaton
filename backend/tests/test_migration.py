"""Старый vadarod.db должен досыпать новые nullable-колонки без пересоздания."""
import sqlite3

from sqlalchemy import create_engine

from app import db as db_module


def test_migrate_adds_document_id_to_old_payments(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.execute(
        """CREATE TABLE payments (
               id INTEGER PRIMARY KEY, account_id INTEGER, counterparty_id INTEGER,
               amount_minor INTEGER, purpose TEXT, tax_period VARCHAR(7), status VARCHAR(24),
               confirm_token VARCHAR(64), initiated_by VARCHAR(20), failure_reason TEXT,
               created_at DATETIME, decided_at DATETIME
           )"""
    )
    raw.commit()
    raw.close()

    engine = create_engine(f"sqlite:///{path}")
    monkeypatch.setattr(db_module, "engine", engine)
    db_module.migrate()

    cols = {row[1] for row in sqlite3.connect(path).execute("PRAGMA table_info(payments)")}
    assert "document_id" in cols
    sqlite3.connect(path).close()
