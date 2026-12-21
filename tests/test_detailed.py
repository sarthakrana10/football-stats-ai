import json
import pathlib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import answer, db, espn
from app.main import app, get_client, get_conn

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "detailed"
NO_XG_MATCH = "401878753"
MATCHES = ["401878742", "401878753", "401879214", "401879218", "401879233"]


def request(question_type, player, stat, games=None):
    return {"question_type": question_type, "player": player, "stat": stat, "games": games,
            "team": None, "opponent": None, "competition": None, "limit": None}


QUESTIONS = {
    "Haaland xG last 5": request("player_recent_form", "Haaland", "xg", 5),
    "Haaland minutes last 5": request("player_recent_form", "Haaland", "minutes", 5),
    "Haaland chances created last 5": request("player_recent_form", "Haaland", "chances_created", 5),
    "Haaland xA last 5": request("player_recent_form", "Haaland", "xa", 5),
    "Foden xG last 3": request("player_recent_form", "Foden", "xg", 3),
    "Haaland xG season": request("player_season_stat", "Haaland", "xg"),
    "Haaland minutes season": request("player_season_stat", "Haaland", "minutes"),
    "Foden xG season": request("player_season_stat", "Foden", "xg"),
}


class StandInAI:
    def __init__(self):
        self.messages = self

    def create(self, **kwargs):
        if kwargs["system"] == answer.INTERPRET:
            text = json.dumps(QUESTIONS[kwargs["messages"][0]["content"]])
        else:
            text = "A fine run of form."
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0))


@pytest.fixture(autouse=True)
def detailed(conn):
    for match_id in MATCHES:
        source = "no-xg.json" if match_id == NO_XG_MATCH else f"{match_id}-253989.json"
        stats = espn.parse_detailed(json.loads((FIXTURES / source).read_text()))
        db.save_detailed(conn, match_id, {"253989": stats})


@pytest.fixture
def ask(conn):
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI()
    client = TestClient(app)
    yield lambda question: client.post("/api/ask", json={"question": question}).json()
    app.dependency_overrides.clear()


def test_xg_over_recent_games_says_how_many_games_it_covers(ask):
    body = ask("Haaland xG last 5")
    assert body["headline"] == "Erling Haaland (Manchester City): 4.39 xG from 4 of his last 5 games"
    assert [r["expected goals"] for r in body["proof"]] == [1.98, 0.79, 0.62, "n/a", 1.0]


def test_a_game_with_no_xg_is_na_and_not_zero_in_every_total(ask):
    body = ask("Haaland xA last 5")
    assert body["headline"] == "Erling Haaland (Manchester City): 0.12 xA from 4 of his last 5 games"
    assert [r["expected assists"] for r in body["proof"]][3] == "n/a"


def test_stat_the_source_gives_for_every_game_has_no_coverage_note(ask):
    body = ask("Haaland minutes last 5")
    assert body["headline"] == "Erling Haaland (Manchester City): 450 minutes in his last 5 games"


def test_a_real_zero_is_shown_as_zero(ask):
    body = ask("Haaland chances created last 5")
    assert body["headline"] == "Erling Haaland (Manchester City): 3 chances created in his last 5 games"
    assert [r["chances created"] for r in body["proof"]] == [0, 1, 1, 0, 1]


def test_player_without_detailed_stats_is_na_throughout(ask):
    body = ask("Foden xG last 3")
    assert body["headline"] == "Phil Foden (Manchester City): xG is n/a for his last 3 games"
    assert {r["expected goals"] for r in body["proof"]} == {"n/a"}


def test_season_xg_says_how_many_games_it_covers(ask):
    body = ask("Haaland xG season")
    assert body["headline"] == "Erling Haaland (Manchester City): 4.39 xG from 4 of 5 games this season"
    assert [r["expected goals"] for r in body["proof"]] == [1.98, 0.79, 0.62, "n/a", 1.0]


def test_season_minutes_cover_every_game(ask):
    assert ask("Haaland minutes season")["headline"] == "Erling Haaland (Manchester City): 450 minutes this season"


def test_season_stat_with_no_detailed_stats_is_na(ask):
    assert ask("Foden xG season")["headline"] == "Phil Foden (Manchester City): xG is n/a this season"


def test_summary_may_use_the_coverage_numbers(ask):
    assert ask("Haaland xG last 5")["summary"] == "A fine run of form."
