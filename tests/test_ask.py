import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client, get_conn

QUESTIONS = {
    "Haaland goals last 5": {"question_type": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5},
    "Colwill goals last game": {"question_type": "player_recent_form", "player": "Levi Colwill", "stat": "goals", "games": 1},
    "Neto assists last game": {"question_type": "player_recent_form", "player": "Pedro Neto", "stat": "assists", "games": 1},
    "Foden last 3": {"question_type": "player_recent_form", "player": "Foden", "stat": "goals_and_assists", "games": 3},
    "Who will win the league?": {"question_type": "unsupported", "player": None, "stat": None, "games": None},
    "Nobody recent form": {"question_type": "player_recent_form", "player": "Nobodyatall", "stat": "goals", "games": 5},
    "James recent form": {"question_type": "player_recent_form", "player": "James", "stat": "goals", "games": 5},
}


class StandInAI:
    def __init__(self, summary):
        self.summary = summary
        self.messages = self

    def create(self, **kwargs):
        if kwargs["system"] == answer.INTERPRET:
            text = json.dumps(QUESTIONS[kwargs["messages"][0]["content"]])
        else:
            text = self.summary
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


@pytest.fixture
def ask(conn):
    summary = {"text": "A fine run of form."}
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI(summary["text"])
    client = TestClient(app)

    def post(question, summary_text=None):
        if summary_text is not None:
            summary["text"] = summary_text
        return client.post("/api/ask", json={"question": question}).json()

    yield post
    app.dependency_overrides.clear()


def test_goals_in_last_5_include_a_penalty(ask):
    body = ask("Haaland goals last 5")
    assert body["headline"] == "Erling Haaland: 4 goals in his last 5 games"
    assert [(r["date"], r["goals"]) for r in body["proof"]] == [
        ("2026-12-12", 1), ("2026-12-05", 1), ("2026-12-02", 1), ("2026-11-29", 1), ("2026-11-21", 0),
    ]
    assert body["proof"][1]["opponent"] == "Brentford (A)"
    assert body["summary"] == "A fine run of form."
    assert body["source"] == "ESPN"


def test_own_goal_is_not_credited_to_the_player(ask):
    colwill = ask("Colwill goals last game")
    assert colwill["headline"] == "Levi Colwill: 1 goal in his last 1 game"
    assert colwill["proof"][0]["score"] == "3-3"
    neto = ask("Neto assists last game")
    assert neto["headline"] == "Pedro Neto: 2 assists in his last 1 game"


def test_unused_substitute_is_not_an_appearance(ask):
    body = ask("Foden last 3")
    assert [r["date"] for r in body["proof"]] == ["2026-12-05", "2026-11-29", "2026-11-21"]


def test_summary_with_a_number_not_in_the_answer_is_dropped(ask):
    body = ask("Haaland goals last 5", "He scored 99 goals.")
    assert body["summary"] is None
    assert body["headline"] == "Erling Haaland: 4 goals in his last 5 games"


def test_unsupported_question(ask):
    assert ask("Who will win the league?") == {"message": answer.UNSUPPORTED}


def test_player_not_found(ask):
    assert ask("Nobody recent form") == {
        "message": 'No player called "Nobodyatall" has played in the Premier League this season.'
    }


def test_several_players_match(ask):
    message = ask("James recent form")["message"]
    assert message.startswith("Several players match: ")
    assert message.endswith(". Please use the full name.")
    assert message.count(",") >= 1
