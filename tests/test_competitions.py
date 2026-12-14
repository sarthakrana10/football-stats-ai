import copy
import json
import pathlib
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import answer, db, espn
from app.main import app, get_client, get_conn

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAMPIONS = json.loads((FIXTURES / "champions" / "401915285.json").read_text())

QUESTIONS = {
    "Haaland last 5": {"question_type": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5, "team": None, "competition": None, "limit": None},
    "Colwill last 1": {"question_type": "player_recent_form", "player": "Levi Colwill", "stat": "goals", "games": 1, "team": None, "competition": None, "limit": None},
    "Top scorer": {"question_type": "top_players", "player": None, "stat": "goals", "games": None, "team": None, "competition": "eng.1", "limit": 1},
    "City form": {"question_type": "team_recent_form", "team": "Manchester City", "player": None, "stat": None, "games": 2, "competition": None, "limit": None},
    "Haaland season goals": {"question_type": "player_season_stat", "player": "Haaland", "stat": "goals", "games": None, "team": None, "competition": None, "limit": None},
    "Haaland season goals in the Champions League": {"question_type": "player_season_stat", "player": "Haaland", "stat": "goals", "games": None, "team": None, "competition": "uefa.champions", "limit": None},
}


class StandInAI:
    def __init__(self):
        self.messages = self

    def create(self, **kwargs):
        if kwargs["system"] == answer.INTERPRET:
            text = json.dumps(QUESTIONS[kwargs["messages"][0]["content"]])
        else:
            text = "A fine run of form."
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


@pytest.fixture
def ask(conn, monkeypatch):
    conn.execute("savepoint test_competitions")
    db.save_match(conn, *espn.parse_match(copy.deepcopy(CHAMPIONS)))
    today = {"value": date(2026, 12, 12)}
    monkeypatch.setattr(answer, "today", lambda: today["value"])
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI()
    client = TestClient(app)

    def post(question, on=None):
        if on:
            today["value"] = on
        return client.post("/api/ask", json={"question": question}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_competitions")


def next_season_match(conn):
    s = copy.deepcopy(CHAMPIONS)
    s["header"]["id"] = "900001"
    s["header"]["season"]["year"] = 2027
    s["header"]["competitions"][0]["date"] = "2027-08-20T19:00Z"
    db.save_match(conn, *espn.parse_match(s))


def test_champions_league_appearance_counts_in_recent_form(ask):
    body = ask("Haaland last 5")
    assert body["headline"] == "Erling Haaland: 5 goals in his last 5 games"
    assert [(r["date"], r["competition"]) for r in body["proof"]] == [
        ("2026-12-12", "Premier League"),
        ("2026-12-08", "Champions League"),
        ("2026-12-05", "Premier League"),
        ("2026-12-02", "Premier League"),
        ("2026-11-29", "Premier League"),
    ]
    assert body["proof"][1]["opponent"] == "Barcelona (A)"


def test_current_season_is_open_until_the_summer(ask):
    assert ask("Haaland last 5")["season"] == "2026/27"
    assert ask("Haaland last 5", date(2027, 6, 30))["season"] == "2026/27"


def test_finished_season_is_labelled_finished(ask):
    assert ask("Haaland last 5", date(2027, 7, 15))["season"] == "2026/27 (finished)"


def test_season_switches_over_with_the_first_match_of_the_new_season(ask, conn):
    on = date(2027, 8, 25)
    assert ask("Colwill last 1", on)["season"] == "2026/27 (finished)"
    next_season_match(conn)
    assert ask("Haaland last 5", on)["season"] == "2026/27 to 2027/28"
    assert ask("Colwill last 1", on)["season"] == "2026/27 (finished)"



def test_top_players_label_a_finished_season(ask):
    assert ask("Top scorer")["season"] == "2026/27"
    assert ask("Top scorer", date(2027, 7, 15))["season"] == "2026/27 (finished)"


def shootout_match(home, away, shootout_home, shootout_away):
    s = copy.deepcopy(CHAMPIONS)
    for c in s["header"]["competitions"][0]["competitors"]:
        side = c["homeAway"]
        c["score"] = str(home if side == "home" else away)
        c["shootoutScore"] = shootout_home if side == "home" else shootout_away
    return s


def test_shootout_counts_as_a_draw_with_the_shootout_noted(ask, conn):
    db.save_match(conn, *espn.parse_match(shootout_match(1, 1, 3, 4)))
    body = ask("City form")
    assert body["headline"] == "Manchester City: 0 wins, 2 draws and 0 losses in their last 2 matches"
    assert [(r["opponent"], r["venue"], r["score"], r["result"]) for r in body["proof"]] == [
        ("Chelsea", "Home", "3-3", "Draw"),
        ("Barcelona", "Away", "1-1", "Draw (won 4-3 on penalties)"),
    ]


def test_lost_shootout_is_a_draw_too(ask, conn):
    db.save_match(conn, *espn.parse_match(shootout_match(1, 1, 5, 4)))
    body = ask("City form")
    assert body["proof"][1]["result"] == "Draw (lost 5-4 on penalties)"


def test_season_stat_gives_the_total_and_the_split(ask):
    body = ask("Haaland season goals")
    assert body["headline"] == "Erling Haaland: 5 goals this season: 4 Premier League, 1 Champions League"
    assert body["season"] == "2026/27"
    assert len(body["proof"]) == 6
    assert sum(r["goals"] for r in body["proof"]) == 5
    assert body["proof"][1]["competition"] == "Champions League"


def test_season_stat_for_one_competition_counts_only_that_competition(ask):
    body = ask("Haaland season goals in the Champions League")
    assert body["headline"] == "Erling Haaland: 1 goal this season in the Champions League"
    assert [(r["date"], r["goals"]) for r in body["proof"]] == [("2026-12-08", 1)]
