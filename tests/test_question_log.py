import hashlib
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client, get_conn
from tests.stand_in import StandInAI

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
QUESTIONS = {
    "Haaland goals last 5": {**BLANK, "query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5},
    "Who will win the league?": {**BLANK, "query": "none"},
    "Most underrated player?": {**BLANK, "query": "none", "rephrasings": ["Top 10 assists", "Top 10 xA"]},
    "Nobody goals last 5": {**BLANK, "query": "player_recent_form", "player": "Nobodyatall", "stat": "goals", "games": 5},
}


class PricedAI(StandInAI):
    def __init__(self):
        super().__init__(lambda question, previous: QUESTIONS[question])
        self.fail_pick = False

    def create(self, **kwargs):
        if kwargs["system"] == answer.FIND:
            response = super().create(**kwargs)
            response.usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=2000, cache_creation_input_tokens=4000)
            return response
        if self.fail_pick:
            raise RuntimeError("AI is down")
        response = super().create(**kwargs)
        response.usage = SimpleNamespace(input_tokens=500, output_tokens=40, cache_read_input_tokens=0)
        return response


@pytest.fixture
def ai():
    return PricedAI()


@pytest.fixture
def ask(conn, ai):
    conn.execute("savepoint test_question_log")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: ai
    client = TestClient(app, raise_server_exceptions=False)

    def post(question, **extra):
        return client.post("/api/ask", json={"question": question, **extra}, headers={"x-forwarded-for": "203.0.113.9"})

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_question_log")


def logged(conn):
    return conn.execute("select * from questions order by id").fetchall()


def test_an_answered_question_is_logged_with_its_tokens_and_cost(ask, conn):
    body = ask("Haaland goals last 5").json()
    [row] = logged(conn)
    assert body["question_id"] == row["id"]
    assert row["question"] == "Haaland goals last 5"
    assert row["answer_status"] == "answered"
    assert row["verdict"] is None and row["flagged"] is False and row["from_preview"] is False
    assert row["model"] == answer.MODEL
    assert (row["input_tokens"], row["output_tokens"], row["cached_tokens"]) == (1500, 140, 2000)
    assert row["cost_usd"] == Decimal("0.000740")
    assert row["time_taken_ms"] >= 0
    assert row["prompt_version"]
    assert [c["step"] for c in row["trace"]["calls"]] == ["find", "pick"]
    assert row["trace"]["calls"][0]["cost_usd"] == 0.00067
    assert row["trace"]["request"]["player"] == "Haaland"
    assert row["trace"]["answer"]["headline"] == body["headline"]
    assert row["trace"]["answer"]["read_as"] == body["read_as"]
    assert (row["answer_type"], row["verified_query"]) == ("verified", "player_recent_form")


def test_an_unsupported_question_is_logged_as_declined(ask, conn):
    ask("Who will win the league?")
    assert [(r["answer_status"], r["answer_type"], r["verified_query"]) for r in logged(conn)] == [("declined", "declined", None)]


def test_an_opinion_question_is_logged_as_declined_with_its_rephrasings(ask, conn):
    ask("Most underrated player?")
    [row] = logged(conn)
    assert (row["answer_status"], row["answer_type"]) == ("declined", "declined")
    assert row["trace"]["answer"]["rephrasings"] == ["Top 10 assists", "Top 10 xA"]


def test_a_question_with_nothing_found_is_logged_as_no_data(ask, conn):
    ask("Nobody goals last 5")
    assert [(r["answer_status"], r["answer_type"], r["verified_query"]) for r in logged(conn)] == [("no data", None, None)]


def test_a_crash_is_logged_as_errored_with_the_error(ask, conn, ai):
    ai.fail_pick = True
    assert ask("Haaland goals last 5").status_code == 500
    [row] = logged(conn)
    assert row["answer_status"] == "errored"
    assert row["failed_step"] == "pick"
    assert "AI is down" in row["trace"]["error"]
    assert row["input_tokens"] == 1000
    assert row["answer_type"] is None


def test_a_follow_up_points_at_the_question_it_follows(ask, conn):
    first = ask("Haaland goals last 5").json()
    ask("Who will win the league?", previous=first["request"], follow_up_of=first["question_id"])
    assert [r["follow_up_of"] for r in logged(conn)] == [None, first["question_id"]]


def test_the_log_holds_nothing_that_identifies_the_visitor(ask, conn):
    ask("Haaland goals last 5")
    [row] = logged(conn)
    text = json.dumps(row, default=str)
    assert "203.0.113.9" not in text
    assert hashlib.sha256(b"203.0.113.9").hexdigest() not in text
    assert not {"visitor", "ip"} & set(row)


def test_thumbs_down_flags_the_question_without_setting_a_verdict(ask, conn):
    ask("Who will win the league?")
    asked = ask("Haaland goals last 5").json()["question_id"]
    response = TestClient(app).post("/api/feedback", json={"question_id": asked})
    assert response.status_code == 200
    assert [(r["flagged"], r["verdict"]) for r in logged(conn)] == [(False, None), (True, None)]


def test_thumbs_down_on_a_question_older_than_a_day_is_refused(ask, conn):
    asked = ask("Haaland goals last 5").json()["question_id"]
    conn.execute("update questions set asked_at = now() - interval '2 days' where id = %s", (asked,))
    assert TestClient(app).post("/api/feedback", json={"question_id": asked}).status_code == 404
    assert [r["flagged"] for r in logged(conn)] == [False]


def test_thumbs_down_on_an_unknown_question_is_refused(ask, conn):
    assert TestClient(app).post("/api/feedback", json={"question_id": 999999}).status_code == 404


def test_a_second_thumbs_down_does_not_error(ask, conn):
    asked = ask("Haaland goals last 5").json()["question_id"]
    client = TestClient(app)
    assert [client.post("/api/feedback", json={"question_id": asked}).status_code for _ in range(2)] == [200, 200]
    assert [r["flagged"] for r in logged(conn)] == [True]
