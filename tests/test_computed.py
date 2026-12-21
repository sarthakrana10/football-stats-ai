import json
import os
import pathlib
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app import ai_db, answer, db, espn
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
NONE = {"query": "none", "player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
TOP_SCORER = "select player, goals from player_seasons_ai where competition = 'eng.1' and season = 2026 order by goals desc limit 1"
GOOD = {"sql": TOP_SCORER, "headline": "{1.player} has the most Premier League goals this season: {1.goals}"}
EMPTY = {"sql": "select player, goals from player_seasons_ai where competition = 'esp.1'", "headline": "{1.player}: {1.goals}"}

QUESTIONS = {
    "Most Premier League goals this season": [GOOD],
    "Most goals, base table first": [{"sql": "select * from appearances", "headline": "{1.player_id}"}, GOOD],
    "Most goals, writes": [{"sql": "delete from players", "headline": "Done"}, {"sql": "update players set name = 'x'", "headline": "Done"}],
    "Most La Liga goals": [EMPTY, GOOD],
    "Most La Liga goals, twice": [EMPTY, EMPTY, GOOD],
    "Most xG last season": [{"sql": "select player, xg from player_seasons_ai where season = 2019", "headline": "{1.player}: {1.xg}"}, GOOD],
    "Most xG, all null": [{"sql": "select player, xg from player_seasons_ai where player = 'Phil Foden'", "headline": "{1.player}: {1.xg}"}, GOOD],
    "Most goals, number typed": [{"sql": TOP_SCORER, "headline": "{1.player} has 4 goals"}, GOOD],
    "Most goals, missing column": [{"sql": TOP_SCORER, "headline": "{1.player} has {1.assists}"}, GOOD],
}


@pytest.fixture(scope="module")
def schema():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    if conninfo_to_dict(os.environ["DATABASE_URL"]).get("host") not in ("localhost", "127.0.0.1"):
        pytest.skip("AI role tests change a cluster-wide role, so they run only against a local database")
    name = f"test_computed_{uuid.uuid4().hex[:8]}"
    with db.connect() as conn:
        conn.execute(f"create schema {name}")
        conn.execute(f"set search_path to {name}")
        db.create_tables(conn)
        for f in FIXTURES.glob("*.json"):
            db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
        db.refresh_ai_views(conn)
        conn.commit()
        ai_db.create_role(conn, "test")
        ai_db.grant_views(conn, name)
        conn.commit()
    yield name
    with db.connect() as conn:
        conn.execute(f"drop schema {name} cascade")
        conn.commit()


@pytest.fixture
def conn(schema):
    with db.connect() as conn:
        conn.execute(f"set search_path to {schema}")
        yield conn
        conn.rollback()


@pytest.fixture
def ai():
    return StandInAI(lambda question, previous: {**NONE, "computed": QUESTIONS[question]})


@pytest.fixture
def ask(conn, schema, ai):
    url = make_conninfo(os.environ["DATABASE_URL"], user=ai_db.ROLE, password="test")
    with psycopg.connect(url, row_factory=dict_row) as ai_conn:
        app.dependency_overrides[get_conn] = lambda: conn
        app.dependency_overrides[get_client] = lambda: ai
        app.dependency_overrides[get_run_sql] = lambda: lambda sql: ai_db.run(ai_conn, sql, schema=schema)
        client = TestClient(app)

        def post(question):
            return client.post("/api/ask", json={"question": question}, headers={"x-forwarded-for": "203.0.113.20"}).json()

        yield post
        app.dependency_overrides.clear()


def logged(conn, question_id):
    return conn.execute("select * from questions where id = %s", (question_id,)).fetchone()


def test_a_question_no_verified_query_fits_gets_a_computed_answer_with_its_sql(ask, conn):
    body = ask("Most Premier League goals this season")
    assert body["answer_type"] == "computed"
    assert body["sql"] == TOP_SCORER
    assert body["headline"] == "Erling Haaland has the most Premier League goals this season: 4"
    assert body["proof"] == [{"player": "Erling Haaland", "goals": 4}]
    assert body["source"] == "ESPN"
    row = logged(conn, body["question_id"])
    assert (row["answer_status"], row["answer_type"], row["verified_query"]) == ("answered", "computed", None)
    assert [c["step"] for c in row["trace"]["calls"]] == ["find", "pick", "compute"]


def test_the_read_as_line_comes_from_the_sql_that_ran(ask):
    assert ask("Most Premier League goals this season")["read_as"] == (
        "from player_seasons_ai where competition = 'eng.1' and season = 2026 order by goals desc limit 1"
    )


def computes(ai):
    return [json.loads(content) for system, content in ai.sent if system == answer.COMPUTE]


def test_sql_that_reads_a_base_table_fails_and_is_retried_once(ask, ai):
    body = ask("Most goals, base table first")
    assert body["headline"] == "Erling Haaland has the most Premier League goals this season: 4"
    retry = computes(ai)[1]
    assert retry["previous_sql"] == "select * from appearances"
    assert "permission denied" in retry["problem"]


def test_sql_that_tries_to_write_changes_nothing_and_gives_couldnt_verify(ask, ai, conn):
    players = conn.execute("select count(*) as n from players").fetchone()["n"]
    body = ask("Most goals, writes")
    assert body["message"] == answer.COULDNT_VERIFY
    assert "headline" not in body and "sql" not in body
    assert conn.execute("select count(*) as n from players where name <> 'x'").fetchone()["n"] == players
    row = logged(conn, body["question_id"])
    assert (row["answer_status"], row["answer_type"], row["failed_step"]) == ("couldn't verify", "computed", "compute")
    assert [c["step"] for c in row["trace"]["calls"]] == ["find", "pick", "compute", "compute"]


@pytest.mark.parametrize("question, problem", [
    ("Most La Liga goals", "no rows"),
    ("Most xG last season", "2022 to 2026"),
    ("Most xG, all null", "mostly null"),
    ("Most goals, number typed", "number typed in"),
    ("Most goals, missing column", "{1.assists}"),
])
def test_a_failed_check_is_retried_with_the_problem_stated(ask, ai, question, problem):
    body = ask(question)
    assert body["headline"] == "Erling Haaland has the most Premier League goals this season: 4"
    first, retry = computes(ai)
    assert first == {"question": question}
    assert problem in retry["problem"]


def test_a_second_failure_gives_couldnt_verify_without_a_third_try(ask, ai, conn):
    body = ask("Most La Liga goals, twice")
    assert body["message"] == answer.COULDNT_VERIFY
    assert len(computes(ai)) == 2
    assert len(ai.sent) == 4 <= 6
    assert logged(conn, body["question_id"])["answer_status"] == "couldn't verify"
