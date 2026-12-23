import copy
import json
import pathlib
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import answer, db, espn
from app.check_ai import CASES, interpret_case
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAMPIONS = json.loads((FIXTURES / "champions" / "401915285.json").read_text())
DETAILED = FIXTURES / "detailed"
DETAILED_MATCHES = ["401878742", "401878753", "401879214", "401879218", "401879233"]
EXPECTED = {
    "Haaland's goals in his last 5 games": "Erling Haaland (Manchester City): 5 goals in his last 5 games",
    "How many goals did Levi Colwill score in his last game?": "Levi Colwill (Chelsea): 1 goal in his last 1 game",
    "Pedro Neto's assists in his last game": "Pedro Neto (Chelsea): 2 assists in his last 1 game",
    "Foden's goals and assists in his last 3 games": "Phil Foden (Manchester City): 0 goals and 0 assists in his last 3 games",
    "Haaland's xG in his last 5 games": "Erling Haaland (Manchester City): 3.39 xG from 3 of his last 5 games",
    "How many minutes has Haaland played in his last 5 games?": "Erling Haaland (Manchester City): 360 minutes from 4 of his last 5 games",
    "Haaland's chances created in his last 5 games": "Erling Haaland (Manchester City): 2 chances created from 4 of his last 5 games",
    "Haaland's expected assists in his last 5 games": "Erling Haaland (Manchester City): 0.06 xA from 3 of his last 5 games",
    "Enzo Fernandez goals in his last 3 games": "Enzo Fernández (Manchester City): 0 goals in his last 3 games",
    "Levi Colwill goals in his last 5 games": "Levi Colwill (Chelsea): 1 goal in his last 1 game (only 1 in the last five seasons)",
    "James goals in his last 5 games": "More than one player matches \"James\". Pick the one you meant.",
    "Nobodyatall goals in his last 5 games": "No player called \"Nobodyatall\" has played in the covered competitions over the last five seasons.",
    "How many goals has Haaland scored this season?": "Erling Haaland (Manchester City): 5 goals this season (4 Premier League, 1 Champions League)",
    "How many Champions League assists has Haaland got this season?": "Erling Haaland (Manchester City): 0 assists this season in the Champions League",
    "Haaland's xG this season": "Erling Haaland (Manchester City): 4.39 xG from 4 of 6 games this season (4.39 Premier League, n/a Champions League)",
    "How many assists has Pedro Neto got this season?": "Pedro Neto (Chelsea): 2 assists this season",
    "How has Manchester City performed in their last 5 games?": "Manchester City: 1 win, 3 draws and 1 loss in their last 5 matches",
    "How have Manchester City done in their last 2 matches?": "Manchester City: 0 wins, 1 draw and 1 loss in their last 2 matches",
    "How has Arsenal performed in their last 5 games?": "Arsenal: 0 wins, 1 draw and 0 losses in their last 1 match (only 1 in the last five seasons)",
    "What's Manchester City's win/loss record this season?": "Manchester City: 1 win, 4 draws and 1 loss, 10 goals for and 9 against, 1 clean sheet",
    "How many clean sheets has Arsenal kept this season?": "Arsenal: 0 wins, 1 draw and 0 losses, 2 goals for and 2 against, 0 clean sheets",
    "How many goals and assists has Haaland got this season?": "Erling Haaland (Manchester City): 5 goals and 0 assists this season (4 goals and 0 assists Premier League, 1 goal and 0 assists Champions League)",
    "How many clean sheets have Manchester City kept in the Premier League?": "Manchester City: 1 win, 4 draws and 0 losses, 9 goals for and 7 against, 1 clean sheet in the Premier League",
    "Top 5 scorers in the Premier League": "Premier League, most goals this season: top 5 (11 players, as ties at the cut-off are included)",
    "Top 3 assist providers in the Premier League": "Premier League, most assists this season: top 3 (8 players, as ties at the cut-off are included)",
    "Who has scored the most goals in La Liga?": "No goals recorded in La Liga this season yet.",
    "Show me the Premier League table": "Premier League table",
    "Champions League standings": "Champions League table",
    "Show me the table": "Please name a competition, for example \"Show me the Premier League table\".",
    "Show the last 5 Manchester City vs Barcelona results": "Manchester City 0 wins, Barcelona 1 win and 0 draws in their last 1 meeting (only 1 in the last five seasons)",
    "Arsenal vs Leeds United head to head": "Arsenal and Leeds United have not met in the covered competitions over the last five seasons.",
    "Compare Haaland and Foden in goals and assists": "Erling Haaland (Manchester City): 5 goals and 0 assists; Phil Foden (Manchester City): 0 goals and 0 assists this season",
    "Who will win the league?": answer.COULDNT_VERIFY,
    "And assists?": "Erling Haaland (Manchester City): 0 assists in his last 5 games",
    "Compare him with Foden": "Erling Haaland (Manchester City): 5 goals; Phil Foden (Manchester City): 0 goals this season",
    "And his assists?": "Erling Haaland (Manchester City): 0 assists this season (0 Premier League, 0 Champions League)",
}


def expected_request(question, previous):
    return next(e for q, p, e in CASES if q == question and p == previous)


@pytest.fixture
def ask(conn, monkeypatch):
    conn.execute("savepoint test_question_set")
    db.save_match(conn, *espn.parse_match(copy.deepcopy(CHAMPIONS)))
    for match_id in DETAILED_MATCHES:
        source = "no-xg.json" if match_id == "401878753" else f"{match_id}-253989.json"
        db.save_detailed(conn, match_id, {"253989": espn.parse_detailed(json.loads((DETAILED / source).read_text()))})
    for competition in ("eng.1", "uefa.champions"):
        raw = json.loads((FIXTURES / "standings" / f"{competition}.json").read_text())
        db.save_standings(conn, competition, espn.parse_standings(raw))
    today = {"value": date(2026, 12, 12)}
    monkeypatch.setattr(answer, "today", lambda: today["value"])
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI(expected_request)
    app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: []
    client = TestClient(app)

    def post(question, previous=None, on=None):
        if on:
            today["value"] = on
        body = {"question": question}
        if previous:
            body["previous"] = previous
        return client.post("/api/ask", json=body).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_question_set")


@pytest.mark.parametrize("question,previous,expected", CASES, ids=[q for q, _, _ in CASES])
def test_question_is_answered_from_the_data(ask, question, previous, expected):
    body = ask(question, previous)
    shown = body.get("headline") or body["message"]
    assert shown == EXPECTED[question]
    if expected["query"] != "none" and ("message" not in body or "candidates" in body):
        assert body["request"] == expected
    if "headline" in body:
        assert body["answer_type"] == "verified" and body["read_as"]
        rows = json.dumps([{k: v for k, v in r.items() if k != "url"} for r in body["proof"]], ensure_ascii=False)
        assert body["summary"], body
        assert answer.numbers_in(body["summary"]) <= answer.numbers_in(rows)


def test_there_are_about_thirty_questions_covering_every_type():
    assert 30 <= len(CASES) <= 40
    assert {e["query"] for _, _, e in CASES} == {
        *answer.VERIFIED, "none",
    }
    assert any(p for _, p, _ in CASES)


def test_the_season_switches_over_with_the_first_match_of_the_new_season(ask, conn):
    on = date(2027, 8, 25)
    assert ask("How many goals did Levi Colwill score in his last game?", on=on)["season"] == "2026/27 (finished)"
    s = copy.deepcopy(CHAMPIONS)
    s["header"]["id"] = "900001"
    s["header"]["season"]["year"] = 2027
    s["header"]["competitions"][0]["date"] = "2027-08-20T19:00Z"
    db.save_match(conn, *espn.parse_match(s))
    assert ask("Haaland's goals in his last 5 games", on=on)["season"] == "2026/27 to 2027/28"


def test_the_live_check_sends_each_question_the_way_the_page_does(conn):
    for question, previous, expected in CASES:
        assert interpret_case(conn, StandInAI(expected_request), question, previous).model_dump() == expected
