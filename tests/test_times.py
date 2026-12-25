"""The trace of every logged question says how long connecting, finding names and each database query took."""
import os

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app import ai_db, db
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI
from tests.test_blanks import ask, q  # noqa: F401
from tests.test_computed import ai, conn as computed_conn, schema  # noqa: F401

NONE = q("none", rephrasings=["One?", "Two?"])


def last_times(conn):
    return conn.execute("select trace from questions order by id desc limit 1").fetchone()["trace"]["times"]


def post(question):
    return TestClient(app, raise_server_exceptions=False).post("/api/ask", json={"question": question}, headers={"x-forwarded-for": "203.0.113.40"})


@pytest.mark.parametrize("question, plan", [
    ("Ann Bee goals this season", None),
    ("Is Ann Bee a kind person?", NONE),
    ("Ann Bee penalties", None),
    ("Ann Bee goals in 2009/10", None),
])
def test_every_reply_is_logged_with_its_times(ask, conn, question, plan):  # noqa: F811
    ask(plan, question)
    times = last_times(conn)
    assert [c["to"] for c in times["connections"]] == ["main"] and times["connections"][0]["ms"] >= 0
    assert times["names_ms"] >= 0
    assert any("insert into asks" in q["sql"] for q in times["queries"])
    assert all(q["ms"] >= 0 and len(q["sql"]) <= 200 for q in times["queries"])


def test_a_slow_query_and_slow_names_show_as_slow(ask, conn, monkeypatch):  # noqa: F811
    names, season = db.names, db.current_season
    monkeypatch.setattr(db, "names", lambda c, **k: c.execute("select pg_sleep(0.1) as names") and names(c, **k))
    monkeypatch.setattr(db, "current_season", lambda c: c.execute("select pg_sleep(0.05) as season") and season(c))
    ask(None, "Ann Bee goals this season")
    times = last_times(conn)
    assert 100 <= times["names_ms"] < 2000
    assert min(q["ms"] for q in times["queries"] if q["sql"] == "select pg_sleep(0.05) as season") >= 50


def test_a_crash_is_logged_with_its_times(ask, conn):  # noqa: F811
    def broken(question):
        raise RuntimeError("AI is down")

    app.dependency_overrides[get_client] = lambda: StandInAI(broken)
    assert post("Is Ann Bee a kind person?").status_code == 500
    assert last_times(conn)["queries"]


def test_two_questions_at_once_keep_their_own_times(ask, conn):  # noqa: F811
    def read(question):
        if "kind" in question:
            assert post("Ann Bee goals this season").json()["headline"]
        return NONE

    app.dependency_overrides[get_client] = lambda: StandInAI(read)
    assert post("Is Ann Bee a kind person?").status_code == 200
    rows = conn.execute("select question, trace from questions order by id desc limit 2").fetchall()
    assert [r["question"] for r in rows] == ["Is Ann Bee a kind person?", "Ann Bee goals this season"]
    for row in rows:
        queries = [q["sql"] for q in row["trace"]["times"]["queries"]]
        assert sum("insert into asks" in sql for sql in queries) == 1
        assert not any("insert into questions" in sql for sql in queries)


def test_the_ai_s_connection_and_queries_are_timed_when_they_fail(computed_conn, schema, ai, monkeypatch):  # noqa: F811
    def times_with(url):
        monkeypatch.setenv("AI_DATABASE_URL", url)
        post("Most Premier League goals this season")
        return last_times(computed_conn)

    app.dependency_overrides[get_conn] = lambda: computed_conn
    app.dependency_overrides[get_client] = lambda: ai
    app.dependency_overrides[get_run_sql] = lambda: ai_db.query
    try:
        unreachable = times_with("postgresql://nobody:secret@127.0.0.1:1/none")
        reached = times_with(make_conninfo(os.environ["DATABASE_URL"], user=ai_db.ROLE, password="test"))
    finally:
        app.dependency_overrides.clear()
    assert [c["to"] for c in unreachable["connections"]] == ["main", "AI"]
    assert {c["to"] for c in reached["connections"]} == {"main", "AI"}
    assert any("as ai_query" in q["sql"] for q in reached["queries"])
