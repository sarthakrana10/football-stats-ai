import json
import os
import pathlib
import uuid

import pytest

from app import db, espn
from app.answer import recent_form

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


def ask(conn, name, stat, games):
    [player] = db.find_players(conn, name)
    return recent_form(player["name"], db.recent_appearances(conn, player["id"], games), stat, games)


def test_goals_in_last_5_include_a_penalty(conn):
    answer = ask(conn, "Haaland", "goals", 5)
    assert answer["headline"] == "Erling Haaland: 4 goals in his last 5 games"
    assert [(r["date"], r["goals"]) for r in answer["proof"]] == [
        ("2026-12-12", 1), ("2026-12-05", 1), ("2026-12-02", 1), ("2026-11-29", 1), ("2026-11-21", 0),
    ]
    assert answer["proof"][1]["opponent"] == "Brentford (A)"


def test_own_goal_is_not_credited_to_the_player(conn):
    colwill = ask(conn, "Levi Colwill", "goals", 1)
    assert colwill["headline"] == "Levi Colwill: 1 goal in his last 1 game"
    assert colwill["proof"][0]["score"] == "3-3"
    neto = ask(conn, "Pedro Neto", "assists", 1)
    assert neto["headline"] == "Pedro Neto: 2 assists in his last 1 game"


def test_unused_substitute_is_not_an_appearance(conn):
    answer = ask(conn, "Foden", "goals_and_assists", 3)
    assert [r["date"] for r in answer["proof"]] == ["2026-12-05", "2026-11-29", "2026-11-21"]
