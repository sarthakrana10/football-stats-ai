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
    "Most xG in 2019/20": [{"sql": "select player, xg from player_seasons_ai where season = 2019", "headline": "{1.player}: {1.xg}"}, GOOD],
    "Most xG, all null": [{"sql": "select player, xg from player_seasons_ai where player = 'Phil Foden'", "headline": "{1.player}: {1.xg}"}, GOOD],
    "Most goals, number typed": [{"sql": TOP_SCORER, "headline": "{1.player} has 4 goals"}, GOOD],
    "Most goals, missing column": [{"sql": TOP_SCORER, "headline": "{1.player} has {1.assists}"}, GOOD],
    "Top 1 scorer in 2026/27": [{"sql": TOP_SCORER, "headline": "Top 1 scorer in 2026/27: {1.player}"}],
    "Did Haaland score 20 goals this season?": [{"sql": TOP_SCORER, "headline": "Yes, {1.player} has scored 20 goals this season"}, GOOD],
    "Did Haaland score twenty goals this season?": [{"sql": TOP_SCORER, "headline": "Yes, {1.player} has scored twenty goals"}, GOOD],
    "Most goals in 2019/20": [{"sql": TOP_SCORER, "headline": "Most goals in 2019/20: {1.player}"}, GOOD],
    "Season as text": [{"sql": "select player, season::text as season, null::int as x, true as y, array[1.5] as z from player_seasons_ai where goals = 4 union all select 'A', '2026', 1, false, null union all select 'B', '2026', 2, null, array[2.5]", "headline": "{1.player}"}],
    "Broken reply": [{}],
    "Which World Cup had the most goals?": [{"sql": "", "headline": ""}, GOOD],
    "Only away games?": [{"sql": TOP_SCORER, "headline": "{1.player} in his last 5 games: {1.goals}"}, GOOD],
    "Top scorer by season": [{"sql": TOP_SCORER.replace("player, goals", "player, season"), "headline": "{1.player} leads in {1.season}"}],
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
        app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: ai_db.run(ai_conn, sql, schema=schema, timeout_ms=timeout_ms)
        client = TestClient(app)

        def post(question):
            return client.post("/api/ask", json={"question": question}, headers={"x-forwarded-for": "203.0.113.20"}).json()

        post.client = client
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
    assert row["trace"]["sql"] == TOP_SCORER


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


def test_a_question_the_data_cannot_answer_says_what_the_data_covers(ask, ai, conn):
    body = ask("Which World Cup had the most goals?")
    assert body["message"] == (
        "I can't answer that from my data. It only covers the last 5 seasons of the "
        "Premier League, La Liga, Bundesliga, Serie A, Ligue 1 and Champions League."
    )
    assert "headline" not in body and "sql" not in body
    assert len(computes(ai)) == 1
    assert logged(conn, body["question_id"])["answer_status"] == "declined"


def test_sql_that_tries_to_write_changes_nothing_and_gives_couldnt_verify(ask, ai, conn):
    players = conn.execute("select count(*) as n from players").fetchone()["n"]
    body = ask("Most goals, writes")
    assert body["message"] == answer.COULDNT_VERIFY
    assert "headline" not in body and "sql" not in body
    assert conn.execute("select count(*) as n from players where name <> 'x'").fetchone()["n"] == players
    row = logged(conn, body["question_id"])
    assert (row["answer_status"], row["answer_type"], row["failed_step"]) == ("couldn't verify", "computed", "compute")
    assert [c["step"] for c in row["trace"]["calls"]] == ["find", "pick", "compute", "compute"]
    assert row["trace"]["sql"] == "delete from players;\n\nupdate players set name = 'x'"


@pytest.mark.parametrize("question, problem", [
    ("Most La Liga goals", "no rows"),
    ("Most xG in 2019/20", "2022 to 2026"),
    ("Most xG, all null", "mostly null"),
])
def test_a_failed_check_is_retried_with_the_problem_stated(ask, ai, question, problem):
    body = ask(question)
    assert body["headline"] == "Erling Haaland has the most Premier League goals this season: 4"
    first, retry = computes(ai)
    assert ai.efforts == ["low", "low", "low", "medium"]
    assert first == {"question": question, "current_season": 2026}
    assert problem in retry["problem"]


@pytest.mark.parametrize("question", [
    "Most goals, number typed", "Most goals, missing column", "Did Haaland score 20 goals this season?", "Did Haaland score twenty goals this season?",
])
def test_a_failed_headline_is_written_again_without_a_new_query(ask, ai, question):
    ai.requests = lambda q, previous: {**NONE, "computed": QUESTIONS[q], "repair": "{1.player} has {1.goals}"}
    assert ask(question)["headline"] == "Erling Haaland has 4"
    assert ai.efforts == ["low"] * 4 and len(computes(ai)) == 1
    ai.sent.clear()
    ai.requests = lambda q, previous: {**NONE, "computed": QUESTIONS[q], "repair": QUESTIONS[q][0]["headline"]}
    assert ask(question)["message"] == answer.COULDNT_VERIFY


def test_a_second_failure_gives_couldnt_verify_without_a_third_try(ask, ai, conn):
    body = ask("Most La Liga goals, twice")
    assert body["message"] == answer.COULDNT_VERIFY
    assert len(computes(ai)) == 2
    assert len(ai.sent) == 4 <= 6
    assert logged(conn, body["question_id"])["answer_status"] == "couldn't verify"


@pytest.mark.parametrize("url", [None, "postgresql://nobody:secret@127.0.0.1:1/none", "not a url"])
def test_a_failed_connection_to_the_ai_database_is_logged_as_errored_without_a_retry(conn, ai, monkeypatch, url):
    if url:
        monkeypatch.setenv("AI_DATABASE_URL", url)
    else:
        monkeypatch.delenv("AI_DATABASE_URL", raising=False)
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: ai
    app.dependency_overrides[get_run_sql] = lambda: ai_db.query
    try:
        response = TestClient(app, raise_server_exceptions=False).post(
            "/api/ask", json={"question": "Most Premier League goals this season"}, headers={"x-forwarded-for": "203.0.113.21"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 500
    assert computes(ai) == [{"question": "Most Premier League goals this season", "current_season": 2026}]
    row = conn.execute("select * from questions order by id desc limit 1").fetchone()
    assert (row["answer_status"], row["failed_step"]) == ("errored", "compute")
    assert "secret" not in json.dumps(row["trace"])


def test_a_follow_up_reaching_computed_gets_the_previous_question_and_its_sql(ask, ai):
    ask.client.post("/api/ask", json={
        "question": "Most Premier League goals this season",
        "previous": NONE,
        "previous_question": "Most Premier League assists this season",
        "previous_sql": "select player, assists from player_seasons_ai",
    }, headers={"x-forwarded-for": "203.0.113.20"})
    assert computes(ai)[0] == {
        "question": "Most Premier League goals this season",
        "current_season": 2026,
        "follow_up_of": {"question": "Most Premier League assists this season", "sql": "select player, assists from player_seasons_ai"},
    }


def test_the_follow_up_context_is_kept_on_the_retry(ask, ai):
    ask.client.post("/api/ask", json={"question": "Most La Liga goals", "previous_question": "Top scorers"}, headers={"x-forwarded-for": "203.0.113.20"})
    assert [c.get("follow_up_of") for c in computes(ai)] == [{"question": "Top scorers"}] * 2


def test_an_oversized_previous_question_or_sql_is_not_sent(ask, ai):
    ask.client.post("/api/ask", json={
        "question": "Most Premier League goals this season", "previous_question": "x" * 1000, "previous_sql": "y" * 5000,
    }, headers={"x-forwarded-for": "203.0.113.20"})
    assert computes(ai)[0] == {"question": "Most Premier League goals this season", "current_season": 2026}


def test_a_retry_that_switches_to_a_covered_season_says_which_season_it_used(ask):
    body = ask("Most xG in 2019/20")
    assert body["coverage_note"] == "2019/20 is outside the data, which covers 2022/23 to 2026/27, so this uses 2026/27 instead."
    assert "coverage_note" not in ask("Most Premier League goals this season")


def test_the_headline_may_repeat_numbers_from_the_question(ask, ai):
    body = ask("Top 1 scorer in 2026/27")
    assert body["headline"] == "Top 1 scorer in 2026/27: Erling Haaland"
    assert len(computes(ai)) == 1


def test_a_season_in_the_headline_is_shown_as_a_season(ask):
    assert ask("Top scorer by season")["headline"] == "Erling Haaland leads in 2026/27"


def test_a_follow_up_to_a_verified_answer_keeps_its_player(ask, ai):
    previous = {**NONE, "query": "player_recent_form", "player": "Erling Haaland", "stat": "assists", "games": 5}
    ask.client.post("/api/ask", json={
        "question": "Most Premier League goals this season", "previous": previous, "previous_question": "And assists?",
    }, headers={"x-forwarded-for": "203.0.113.20"})
    sent = computes(ai)[0]["follow_up_of"]
    assert (sent["question"], sent["request"]["player"]) == ("And assists?", "Erling Haaland")


def test_proof_cells_are_never_blank_and_a_text_season_is_accepted(ask):
    proof = sorted(ask("Season as text")["proof"], key=lambda r: r["player"])
    assert proof[0] == {"player": "A", "season": "2026", "x": 1, "y": "no", "z": "n/a"}
    assert proof[1]["y"] == "n/a"
    assert (proof[2]["x"], proof[2]["y"]) == ("n/a", "yes")


def test_a_malformed_ai_reply_is_logged_as_errored(ask, conn):
    with pytest.raises(ValueError):
        ask("Broken reply")
    row = conn.execute("select * from questions order by id desc limit 1").fetchone()
    assert (row["question"], row["answer_status"], row["trace"]["sql"]) == ("Broken reply", "errored", None)


def test_a_follow_up_headline_may_repeat_last_n_from_the_previous_question(ask, ai):
    ask.client.post("/api/ask", json={"question": "Only away games?", "previous_question": "Haaland's goals in his last 5 games"}, headers={"x-forwarded-for": "203.0.113.20"})
    assert len(computes(ai)) == 1


def test_the_sql_writer_gets_the_players_the_question_names(ask, ai):
    ai.requests = lambda question, previous: {**NONE, "player": "Haaland", "computed": [GOOD]}
    ask("Haaland's goals in away games")
    assert computes(ai)[0]["found"] == {"players": {"Haaland": ["Erling Haaland (Manchester City)"]}}
