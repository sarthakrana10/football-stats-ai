import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client, get_conn

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
GOALS = {**BLANK, "question_type": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5}

FOLLOW_UPS = {
    "And assists?": lambda previous: {**previous, "stat": "assists"},
    "Compare him with Foden": lambda previous: {**BLANK, "question_type": "player_comparison", "player": previous["player"], "opponent": "Foden", "stat": previous["stat"]},
}
FRESH = {"Haaland goals last 5": GOALS}


class StandInAI:
    def __init__(self):
        self.messages = self
        self.interpreted = []

    def create(self, **kwargs):
        if kwargs["system"] == answer.INTERPRET:
            content = kwargs["messages"][0]["content"]
            self.interpreted.append(content)
            try:
                sent = json.loads(content)
            except ValueError:
                sent = None
            if isinstance(sent, dict):
                text = json.dumps(FOLLOW_UPS[sent["question"]](sent["previous_request"]))
            else:
                text = json.dumps(FRESH[content])
        else:
            text = "A fine run."
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0))


@pytest.fixture
def ai():
    return StandInAI()


@pytest.fixture
def ask(conn, ai):
    conn.execute("savepoint test_followup")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: ai
    client = TestClient(app)

    def post(question, **extra):
        return client.post("/api/ask", json={"question": question, **extra}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_followup")


def test_every_answer_returns_its_structured_request(ask):
    assert ask("Haaland goals last 5")["request"] == GOALS


def test_a_stat_follow_up_changes_only_the_stat(ask, ai):
    first = ask("Haaland goals last 5")
    second = ask("And assists?", previous=first["request"])
    assert second["request"] == {**GOALS, "stat": "assists"}
    assert "assist" in second["headline"]
    assert json.loads(ai.interpreted[-1]) == {"previous_request": GOALS, "question": "And assists?"}


def test_a_comparison_follow_up_keeps_the_player(ask):
    first = ask("Haaland goals last 5")
    second = ask("Compare him with Foden", previous=first["request"])
    assert second["request"]["question_type"] == "player_comparison"
    assert second["headline"].startswith("Erling Haaland (Manchester City): ")
    assert "Phil Foden" in second["headline"]


def test_a_question_without_a_previous_request_is_interpreted_alone(ask, ai):
    ask("Haaland goals last 5")
    assert ai.interpreted == ["Haaland goals last 5"]


def test_an_unsupported_previous_request_is_not_sent(ask, ai):
    previous = {**BLANK, "question_type": "unsupported"}
    ask("Haaland goals last 5", previous=previous)
    assert ai.interpreted == ["Haaland goals last 5"]


def test_a_candidates_pick_skips_interpretation(ask, ai):
    ask("Haaland goals last 5", request=GOALS, picks={"player": "nobody"})
    assert ai.interpreted == []


def test_an_oversized_previous_request_is_not_sent_to_the_ai(ask, ai):
    ask("Haaland goals last 5", previous={**GOALS, "player": "x" * 1000})
    assert ai.interpreted == ["Haaland goals last 5"]
