import copy
import json
import pathlib
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import answer, db, espn
from app.main import app, get_client, get_conn
from tests.stand_in import StandInAI, post_picking

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "standings"

QUESTIONS = {
    "Premier League table": {"opponent": None, "query": "competition_table", "player": None, "team": None, "stat": None, "games": None, "competition": "eng.1", "limit": None},
    "Champions League table": {"opponent": None, "query": "competition_table", "player": None, "team": None, "stat": None, "games": None, "competition": "uefa.champions", "limit": None},
    "La Liga table": {"opponent": None, "query": "competition_table", "player": None, "team": None, "stat": None, "games": None, "competition": "esp.1", "limit": None},
    "The table": {"opponent": None, "query": "competition_table", "player": None, "team": None, "stat": None, "games": None, "competition": None, "limit": None},
}


def espn_table(competition):
    return json.loads((FIXTURES / f"{competition}.json").read_text())


def store(conn, competition, raw):
    db.save_standings(conn, competition, espn.parse_standings(raw))


@pytest.fixture
def ask(conn, monkeypatch):
    monkeypatch.setattr(answer, "today", lambda: date(2026, 12, 12))
    conn.execute("savepoint test_table")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda question: QUESTIONS[question])
    client = TestClient(app)
    yield lambda q: post_picking(client, {"question": q}).json()
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_table")


def test_premier_league_table_keeps_espns_order_and_numbers(conn, ask):
    raw = espn_table("eng.1")
    store(conn, "eng.1", raw)
    body = ask("Premier League table")
    entries = raw["children"][0]["standings"]["entries"]
    assert body["headline"] == "Premier League table"
    assert [r["team"] for r in body["proof"]] == [e["team"]["displayName"] for e in entries]
    first = body["proof"][0]
    assert list(first)[:10] == ["rank", "team", "played", "won", "drawn", "lost", "for", "against", "difference", "points"]
    assert (first["rank"], first["team"], first["played"], first["points"], first["difference"]) == (1, "Arsenal", "15", "34", "+13")
    assert first["url"] == "https://www.espn.com/soccer/team/_/id/359"
    assert body["season"] == "2026/27"
    assert body["source"] == "ESPN"
    assert "deductions" not in first
    assert body["summary"] == "Arsenal top the table on 34 points."
    card = body["card"]
    assert (card["tab"], card["number"], card["say"]) == ("Premier League table", 34, "Arsenal are top of the Premier League, 6 points clear.")
    assert card["bars"][1] == {"name": "Manchester City", "value": 28}
    assert card["chips"] == ["Arsenal last 5 games", "Top scorers in the Premier League"]


def test_table_is_not_computed_from_matches(conn, ask):
    raw = espn_table("eng.1")
    raw["children"][0]["standings"]["entries"].reverse()
    store(conn, "eng.1", raw)
    assert ask("Premier League table")["proof"][0]["team"] == "Crystal Palace"


def test_deductions_and_published_order_are_kept(conn, ask):
    raw = espn_table("eng.1")
    entries = raw["children"][0]["standings"]["entries"]
    entries[5], entries[6] = entries[6], entries[5]
    next(s for s in entries[6]["stats"] if s["name"] == "deductions")["displayValue"] = "-6"
    store(conn, "eng.1", raw)
    body = ask("Premier League table")
    assert [r["team"] for r in body["proof"]][5:7] == [entries[5]["team"]["displayName"], entries[6]["team"]["displayName"]]
    assert [r["deductions"] for r in body["proof"]][5:7] == ["", "-6"]
    assert all("deductions" in r for r in body["proof"])


def test_a_points_deduction_for_the_leader_leaves_the_top_two_level(conn, ask):
    raw = espn_table("eng.1")
    stats = {s["name"]: s for s in raw["children"][0]["standings"]["entries"][0]["stats"]}
    stats["deductions"]["displayValue"], stats["points"]["displayValue"] = "-6", "28"
    store(conn, "eng.1", raw)
    body = ask("Premier League table")
    assert (body["proof"][0]["points"], body["proof"][0]["deductions"]) == ("28", "-6")
    assert body["summary"] == "Arsenal top the table on 28 points."
    assert (body["card"]["number"], body["card"]["say"]) == (28, "Arsenal are top of the Premier League, level on points with Manchester City.")


def test_champions_league_shows_its_published_standings(conn, ask):
    raw = espn_table("uefa.champions")
    store(conn, "uefa.champions", raw)
    body = ask("Champions League table")
    assert body["headline"] == "Champions League table"
    assert [r["team"] for r in body["proof"]] == [
        e["team"]["displayName"] for e in raw["children"][0]["standings"]["entries"]
    ]
    assert len(body["proof"]) == 36
    assert body["proof"][0]["team"] == "Real Madrid"


def test_several_groups_are_labelled(conn, ask):
    raw = espn_table("uefa.champions")
    second = copy.deepcopy(raw["children"][0])
    second["standings"]["name"] = "Knockout"
    second["standings"]["entries"] = second["standings"]["entries"][:2]
    raw["children"].append(second)
    store(conn, "uefa.champions", raw)
    body = ask("Champions League table")
    proof = body["proof"]
    assert len(proof) == 38
    assert [proof[0]["group"], proof[-1]["group"]] == ["overall", "Knockout"]
    assert list(proof[0])[:3] == ["rank", "team", "group"]
    assert body["summary"] == "Real Madrid top overall on 18 points."
    # Nobody leads a table in groups, so its Card has no number.
    assert body["card"] == {"tab": "Champions League table", "say": "Here's the Champions League table.", "line": "In 2026/27.", "chips": ["Real Madrid last 5 games", "Top scorers in the Champions League"]}


def test_competition_without_a_stored_table_says_so(ask):
    assert "No table" in ask("La Liga table")["message"]


def test_table_question_without_competition_asks_for_one(ask):
    assert "competition" in ask("The table")["message"]
