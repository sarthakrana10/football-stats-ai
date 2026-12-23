import json
import os
import pathlib
import uuid

import pytest

from app import db, espn, names

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def conn():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    conn = db.connect()
    schema = f"test_{uuid.uuid4().hex[:8]}"
    conn.execute(f"create schema {schema}")
    conn.execute(f"set local search_path to {schema}")
    db.create_tables(conn)
    for f in FIXTURES.glob("*.json"):
        db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
    yield conn
    conn.rollback()
    conn.close()


@pytest.fixture(autouse=True)
def fresh_names(monkeypatch):
    """Tests add players as they go, so names are read again for each question."""
    monkeypatch.setattr(names, "RELOAD_SECONDS", 0)
