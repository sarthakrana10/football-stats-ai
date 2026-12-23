import threading
from types import SimpleNamespace

import anthropic
import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app import answer, main
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
COMPUTED = {**BLANK, "query": "none", "computed": [{"sql": "select player, goals from player_matches_ai where season = 2026", "headline": "{1.player} has 3"}], "repair": "{1.player} has {1.goals}"}
OUT_OF_TIME = "I couldn't work that one out. Try asking it another way."
SYSTEMS = {"find": answer.FIND, "pick": answer.PICK, "compute": answer.COMPUTE, "repair": answer.FIX}


def busy(code=529):
    return anthropic.APIStatusError("too busy", response=httpx.Response(code, request=httpx.Request("POST", "https://example.com")), body=None)


class TroubledAI(StandInAI):
    """Hangs, fails or lets time pass when a chosen step is asked for."""
    def __init__(self, clock):
        super().__init__(lambda *_: COMPUTED)
        self.clock, self.hang, self.failures, self.takes, self.timeouts = clock, None, {}, {}, []
        self.released = threading.Event()

    def create(self, **kwargs):
        self.timeouts.append(kwargs["timeout"])
        step = next(k for k, v in SYSTEMS.items() if v == kwargs["system"][0]["text"])
        response = super().create(**kwargs)
        self.clock.now += self.takes.get(step, 0)
        if step == self.hang:
            self.released.wait(5)
        if self.failures.get(step):
            raise self.failures[step].pop(0)
        return response


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(main, "clock", lambda: clock.now)
    monkeypatch.setattr(main, "RETRY_WAIT", 0)
    return clock


@pytest.fixture
def ask(conn, clock):
    conn.execute("savepoint test_time_limits")
    post_ai = TroubledAI(clock)
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: post_ai

    def run_sql(sql, timeout_ms):
        post.sql.append(timeout_ms)
        return [{"player": "Ann Bee", "goals": 3}]

    def post(question="Ann Bee's goals this season"):
        response = TestClient(app, raise_server_exceptions=False).post("/api/ask", json={"question": question})
        post.log = conn.execute("select * from questions order by id desc limit 1").fetchone()
        return response.json() if response.status_code == 200 else None

    post.ai, post.sql, post.run_sql = post_ai, [], run_sql
    app.dependency_overrides[get_run_sql] = lambda: post.run_sql
    yield post
    post_ai.released.set()
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_time_limits")


def timed_out(ask, step, reason):
    assert ask()["message"] == OUT_OF_TIME
    assert (ask.log["answer_status"], ask.log["failed_step"]) == ("couldn't verify", step)
    assert reason in ask.log["trace"]["error"]


@pytest.mark.parametrize("step, calls", [("find", 1), ("compute", 3), ("repair", 4)])
def test_an_ai_call_that_hangs_is_stopped_and_not_tried_again(ask, monkeypatch, step, calls):
    monkeypatch.setattr(main, "CALL_SECONDS", 0.2)
    ask.ai.hang = step
    timed_out(ask, step, "took over")
    assert len(ask.ai.sent) == calls


def test_a_call_the_ai_library_times_out_is_not_tried_again(ask):
    ask.ai.failures["pick"] = [anthropic.APITimeoutError(httpx.Request("POST", "https://example.com"))]
    timed_out(ask, "pick", "took over")
    assert len(ask.ai.sent) == 2


def test_an_ai_call_gets_fifteen_seconds_or_the_time_left(ask):
    ask.ai.takes = {"find": 4, "pick": 3}
    assert ask()["headline"] == "Ann Bee has 3"
    assert ask.ai.timeouts == [15, 15, 13, 13]


@pytest.mark.parametrize("error", [busy(), busy(429), anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.com"))])
def test_an_ai_call_that_fails_at_once_is_tried_once_more(ask, error):
    ask.ai.failures["pick"] = [error]
    assert ask()["headline"] == "Ann Bee has 3"
    ask.ai.failures["pick"] = [error, error]
    ask.ai.sent.clear()
    ask()
    assert (ask.log["answer_status"], ask.log["failed_step"], len(ask.ai.sent)) == ("errored", "pick", 3)


def test_a_refused_ai_call_is_not_tried_again(ask):
    ask.ai.failures["find"] = [busy(401)]
    ask()
    assert (ask.log["answer_status"], len(ask.ai.sent)) == ("errored", 1)


def test_a_failed_call_is_not_tried_again_when_no_time_is_left(ask):
    ask.ai.takes = {"pick": 20}
    ask.ai.failures["pick"] = [busy()]
    timed_out(ask, "pick", "No time left")
    assert len(ask.ai.sent) == 2


def test_no_step_starts_when_no_time_is_left(ask):
    ask.ai.takes = {"find": 10, "pick": 10}
    timed_out(ask, "compute", "No time left")
    assert len(ask.ai.sent) == 2


def test_no_query_starts_when_no_time_is_left(ask):
    ask.ai.takes = {"compute": 20}
    timed_out(ask, "compute", "No time left")
    assert ask.sql == []


def test_no_sentence_repair_starts_when_no_time_is_left(ask, clock):
    run = ask.run_sql

    def slow(sql, timeout_ms):
        clock.now += 20
        return run(sql, timeout_ms)

    ask.run_sql = slow
    timed_out(ask, "repair", "No time left")
    assert len(ask.ai.sent) == 3


def test_the_ais_query_gets_ten_seconds_or_the_time_left(ask):
    ask()
    assert ask.sql[0] == 10000
    ask.sql.clear()
    ask.ai.takes = {"compute": 14}
    ask()
    assert ask.sql[0] == 6000


def test_a_verified_query_that_takes_too_long_gives_the_same_message(ask, conn, monkeypatch):
    ask.ai.requests = lambda *_: {**BLANK, "query": "top_players", "stat": "goals", "competition": "eng.1"}
    ask.ai.takes = {"pick": 19.9}
    monkeypatch.setattr(answer.db, "top_players", lambda conn, *_: conn.execute("select pg_sleep(3)"))
    timed_out(ask, "answer", "QueryCanceled")


def test_a_name_lookup_gets_only_the_time_left(ask, monkeypatch):
    ask.ai.requests = lambda *_: {**COMPUTED, "player": "Ann"}
    ask.ai.takes = {"find": 19.9}
    monkeypatch.setattr(answer.db, "find_players", lambda conn, name: conn.execute("select pg_sleep(3)"))
    timed_out(ask, "find", "QueryCanceled")


@pytest.mark.parametrize("error", [psycopg.errors.QueryCanceled("stopped"), ConnectionError("no connection")])
def test_a_last_query_that_uses_up_the_time_gives_the_same_message(ask, clock, error):
    def slow(sql, timeout_ms):
        clock.now += 10
        raise error if clock.now >= 120 else psycopg.errors.QueryCanceled("stopped")

    ask.run_sql = slow
    timed_out(ask, "compute", "No time left")
    assert len(ask.ai.sent) == 4
