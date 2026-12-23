import json

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
GOALS = {**BLANK, "query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5}
AWAY = {**BLANK, "query": "none", "computed": [{"sql": "select player, goals from player_seasons_ai where season = 2025", "headline": "{1.player} has {1.goals} away goals"}]}

FULL = {
    "And assists?": "Haaland assists last 5",
    "last season?": "Haaland goals last season",
    "away from home only": "Haaland goals away from home last season",
    "and for Foden?": "Phil Foden goals away from home last season",
    "how many assists did he get?": "How many assists did Phil Foden get?",
    "same words": "Same words?",
}
REQUESTS = {
    "Haaland goals last 5": GOALS,
    "Haaland assists last 5": {**GOALS, "stat": "assists"},
    "Haaland goals last season": AWAY,
    "Haaland goals away from home last season": AWAY,
    "Phil Foden goals away from home last season": {**AWAY, "player": "Phil Foden"},
    "How many assists did Phil Foden get?": {**GOALS, "player": "Phil Foden", "stat": "assists"},
    "same words": GOALS,
}


@pytest.fixture
def ai():
    return StandInAI(REQUESTS.get, FULL)


@pytest.fixture
def ask(conn, ai):
    conn.execute("savepoint test_followup")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: ai
    app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: [{"player": "Phil Foden", "goals": 2}]
    client = TestClient(app)

    def post(question, **extra):
        ai.sent.clear()
        return client.post("/api/ask", json={"question": question, **extra}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_followup")


def turn(question, headline="Shown"):
    return {"question": question, "headline": headline}


def sent(ai, system):
    return [json.loads(content) for name, content in ai.sent if name == system]


def last_log(conn):
    return conn.execute("select * from questions order by id desc limit 1").fetchone()


def test_every_answer_returns_its_structured_request(ask):
    assert ask("Haaland goals last 5")["request"] == GOALS


def test_a_follow_up_is_answered_as_the_full_question(ask, ai, conn):
    body = ask("And assists?", earlier=[turn("Haaland goals last 5", "Erling Haaland has 5 goals")])
    assert body["request"] == {**GOALS, "stat": "assists"}
    assert body["rewritten"] == "Haaland assists last 5"
    assert sent(ai, answer.REWRITE) == [{"earlier": [turn("Haaland goals last 5", "Erling Haaland has 5 goals")], "latest": "And assists?"}]
    assert [p["question"] for p in sent(ai, answer.PICK)] == ["Haaland assists last 5"]
    row = last_log(conn)
    assert (row["question"], row["trace"]["rewritten"], row["trace"]["calls"][0]["step"]) == ("And assists?", "Haaland assists last 5", "rewrite")


def test_a_four_question_conversation_ends_with_every_condition(ask, ai):
    earlier, asked = [], ["Haaland goals last 5", "last season?", "away from home only", "and for Foden?"]
    for question in asked:
        body = ask(question, earlier=earlier)
        earlier.append(turn(body.get("rewritten", question), body["headline"]))
    assert body["headline"] == "Phil Foden has 2 away goals"
    assert sent(ai, answer.COMPUTE)[0]["question"] == "Phil Foden goals away from home last season"
    assert [t["question"] for t in sent(ai, answer.REWRITE)[0]["earlier"]] == [asked[0], FULL["last season?"], FULL["away from home only"]]
    for system in (answer.PICK, answer.COMPUTE):
        assert not {k for k in sent(ai, system)[0] if "previous" in k or "follow_up" in k}


def test_he_can_be_a_player_named_only_in_the_last_headline(ask):
    body = ask("how many assists did he get?", earlier=[turn("Top scorer away last season", "Phil Foden leads with 9 goals.")])
    assert body["headline"].startswith("Phil Foden (Manchester City): ")


def test_a_first_question_makes_no_rewrite_call(ask, ai):
    body = ask("Haaland goals last 5")
    assert sent(ai, answer.REWRITE) == [] and "rewritten" not in body


@pytest.mark.parametrize("question", ["Haaland goals last 5", "same words"])
def test_a_question_that_stands_alone_is_left_as_typed(ask, ai, conn, question):
    body = ask(question, earlier=[turn("Top scorers in La Liga")])
    assert "rewritten" not in body and body["request"] == GOALS
    assert [p["question"] for p in sent(ai, answer.PICK)] == [question]
    assert last_log(conn)["trace"]["rewritten"] is None


@pytest.mark.parametrize("rewritten", ["", "  ", "x" * 301])
def test_an_empty_or_too_long_rewrite_gives_couldnt_verify(ask, ai, conn, rewritten):
    ai.rewrites = {"And assists?": rewritten}
    body = ask("And assists?", earlier=[turn("Haaland goals last 5")])
    assert body["message"] == answer.COULDNT_VERIFY
    assert len(ai.sent) == 1
    row = last_log(conn)
    assert (row["answer_status"], row["failed_step"]) == ("couldn't verify", "rewrite")


def test_earlier_turns_over_the_limits_are_cut_or_dropped(ask, ai):
    ask("And assists?", earlier=[turn("one"), turn("two"), turn("x" * 301), turn("three"), turn("four", "h" * 1000)])
    assert sent(ai, answer.REWRITE)[0]["earlier"] == [turn("two"), turn("three"), turn("four", "h" * 300)]
    ask("Haaland goals last 5", earlier=[turn("x" * 301), turn(" ")])
    assert sent(ai, answer.REWRITE) == []


def test_a_follow_up_that_asks_for_penalties_is_declined_before_any_ai_call(ask, ai):
    earlier = [turn("Haaland goals last 5")]
    assert ask("And penalties?", earlier=earlier)["message"] == answer.NO_PENALTIES
    assert ai.sent == []
    ai.rewrites = {"And from the spot?": "Haaland penalties scored"}
    assert ask("And from the spot?", earlier=earlier)["message"] == answer.NO_PENALTIES
    assert len(ai.sent) == 1


def test_a_candidates_pick_skips_interpretation(ask, ai):
    ask("Haaland goals last 5", request=GOALS, picks={"player": "nobody"})
    assert ai.sent == []


def test_a_candidates_pick_after_a_follow_up_keeps_the_rewritten_question(ask, ai, conn):
    body = ask("And assists?", rewritten="Haaland assists last 5", request={**GOALS, "stat": "assists"}, picks={"player": "nobody"}, earlier=[turn("Haaland goals last 5")])
    assert ai.sent == [] and body["rewritten"] == "Haaland assists last 5"
    assert last_log(conn)["trace"]["rewritten"] == "Haaland assists last 5"
    ask("and for Foden?", rewritten=FULL["and for Foden?"], request={**BLANK, "query": "none"})
    assert sent(ai, answer.COMPUTE)[0]["question"] == FULL["and for Foden?"]
    assert "too long" in ask("And assists?", rewritten="x" * 301)["message"]


@pytest.mark.parametrize("copied", ["Erling Haaland (Manchester City)", "Erling Haaland"])
def test_a_matching_record_copied_into_a_blank_is_read_as_the_typed_name(ask, ai, copied):
    ai.requests = lambda question: {**GOALS, "player": copied if ai.sent[-1][0] == answer.PICK else "Haaland"}
    assert ask("Haaland goals last 5")["request"] == GOALS
