import json
import os
import pathlib
import socket
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app import db, espn, main
from app.main import app, get_client
from tests.stand_in import StandInAI

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
OUT_OF_TIME = "I couldn't work that one out. Try asking it another way."
BLANK = dict.fromkeys(("player", "team", "opponent", "stat", "games", "competition", "limit"))
GOALS = {**BLANK, "query": "player_recent_form", "player": "Erling Haaland", "stat": "goals", "games": 5}


@pytest.fixture(scope="module")
def url():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    name = f"test_lost_{uuid.uuid4().hex[:8]}"
    with db.connect() as conn:
        conn.execute(f"create schema {name}")
        conn.execute(f"set search_path to {name}")
        db.create_tables(conn)
        for f in FIXTURES.glob("*.json"):
            db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
        db.refresh_ai_views(conn)
    yield make_conninfo(os.environ["DATABASE_URL"], options=f"-c search_path={name}", application_name=name)
    with db.connect() as conn:
        conn.execute(f"drop schema {name} cascade")


@pytest.fixture
def ask(url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", url)
    ask = StandInAI(lambda _: GOALS)
    app.dependency_overrides[get_client] = lambda: ask
    ask.post = lambda: TestClient(app).post("/api/ask", json={"question": "Erling Haaland goals last 5"}).json()
    yield ask
    app.dependency_overrides.clear()


def drop_connections():
    with db.connect() as conn:
        conn.execute("""select pg_terminate_backend(pid, 5000) from pg_stat_activity
                        where application_name = current_setting('application_name') and pid <> pg_backend_pid()""")


def logged():
    with db.connect() as conn:
        return conn.execute("delete from questions returning *").fetchall()


def test_a_database_that_never_replies_gives_the_out_of_time_message(ask, url, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setenv("DATABASE_URL", make_conninfo(url, host="127.0.0.1", port=silent.getsockname()[1]))
        monkeypatch.setattr(main, "connect", lambda: db.connect(connect_timeout=2))
        started = time.monotonic()
        assert ask.post() == {"message": OUT_OF_TIME}
        assert time.monotonic() - started < 5


def test_a_connection_lost_during_the_ai_call_gives_the_message_and_is_logged_once(ask):
    ask.requests = lambda _: drop_connections() or GOALS
    given = ask.post()
    [row] = logged()
    assert given == {"message": OUT_OF_TIME, "question_id": row["id"]}
    assert (row["answer_status"], row["failed_step"]) == ("errored", "pick")


def test_an_answer_is_shown_and_logged_when_the_connection_is_lost_after_it(ask, monkeypatch):
    status = main.answer_status
    monkeypatch.setattr(main, "answer_status", lambda *args: drop_connections() or status(*args))
    given = ask.post()
    [row] = logged()
    assert "headline" in given and given["question_id"] == row["id"]
    assert row["answer_status"] == "answered"


def test_a_question_does_not_wait_forever_to_be_counted(ask, monkeypatch):
    monkeypatch.setattr(main, "GRACE_SECONDS", 1)
    monkeypatch.setattr(main, "QUESTION_SECONDS", 0)
    with db.connect() as other:
        other.execute("select pg_advisory_xact_lock(17)")
        assert ask.post() == {"message": OUT_OF_TIME}
    assert ask.sent == []


@pytest.mark.parametrize("kept", [True, False])
def test_a_connection_lost_while_logging_gives_one_row(ask, monkeypatch, kept):
    save = db.save_question

    def save_and_lose(conn, row):
        question_id = save(conn, row)
        if kept:
            conn.execute("commit")
        drop_connections()
        return question_id

    monkeypatch.setattr(db, "save_question", save_and_lose)
    given = ask.post()
    [row] = logged()
    assert "headline" in given and given["question_id"] == row["id"]


@pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")
def test_cutting_off_a_connection_leaves_alone_one_that_was_lost_or_opened_since(ask):
    with socket.socket() as never_connected, db.cut_off(never_connected, 0):
        time.sleep(0.1)
    old = db.connect()
    number = old.fileno()
    with db.cut_off(old, 0.3):
        old.close()
        new = db.connect()
        assert new.fileno() == number
        time.sleep(0.5)
    with new:
        assert new.execute("select 1 as one").fetchone() == {"one": 1}
