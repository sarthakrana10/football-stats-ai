import json

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client, get_conn
from tests.stand_in import StandInAI

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
GOALS = {**BLANK, "query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5}

FOLLOW_UPS = {
    "And assists?": lambda previous: {**previous, "stat": "assists"},
    "Compare him with Foden": lambda previous: {**BLANK, "query": "player_comparison", "player": previous["player"], "opponent": "Foden", "stat": previous["stat"]},
}
FRESH = {"Haaland goals last 5": GOALS}


def scripted(question, previous):
    return FOLLOW_UPS[question](previous) if previous else FRESH[question]


def picks_sent(ai):
    return [json.loads(content) for system, content in ai.sent if system == answer.PICK]


@pytest.fixture
def ai():
    return StandInAI(scripted)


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
    sent = picks_sent(ai)[-1]
    assert (sent["previous_request"], sent["question"]) == (GOALS, "And assists?")


def test_a_comparison_follow_up_keeps_the_player(ask):
    first = ask("Haaland goals last 5")
    second = ask("Compare him with Foden", previous=first["request"])
    assert second["request"]["query"] == "player_comparison"
    assert second["headline"].startswith("Erling Haaland (Manchester City): ")
    assert "Phil Foden" in second["headline"]


def test_a_question_without_a_previous_request_is_interpreted_alone(ask, ai):
    ask("Haaland goals last 5")
    assert [(p["question"], "previous_request" in p) for p in picks_sent(ai)] == [("Haaland goals last 5", False)]


def test_an_unsupported_previous_request_is_not_sent(ask, ai):
    previous = {**BLANK, "query": "none"}
    ask("Haaland goals last 5", previous=previous)
    assert [(p["question"], "previous_request" in p) for p in picks_sent(ai)] == [("Haaland goals last 5", False)]


def test_a_candidates_pick_skips_interpretation(ask, ai):
    ask("Haaland goals last 5", request=GOALS, picks={"player": "nobody"})
    assert ai.sent == []


def test_an_oversized_previous_request_is_not_sent_to_the_ai(ask, ai):
    ask("Haaland goals last 5", previous={**GOALS, "player": "x" * 1000})
    assert [(p["question"], "previous_request" in p) for p in picks_sent(ai)] == [("Haaland goals last 5", False)]


@pytest.mark.parametrize("copied", ["Erling Haaland (Manchester City)", "Erling Haaland"])
def test_a_matching_record_copied_into_a_blank_is_read_as_the_typed_name(ask, ai, copied):
    ai.requests = lambda question, previous: {**GOALS, "player": copied if len(ai.sent) == 2 else "Haaland"}
    assert ask("Haaland goals last 5")["request"] == GOALS
