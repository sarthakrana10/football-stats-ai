"""Questions about a club without a match this season, on the small league of test_blanks."""
import json

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client
from tests.stand_in import StandInAI
from tests.test_blanks import AJAX, RECORD, TOP, UTD, ask, ask_sql, computed, play, q  # noqa: F401

HAM, FOR = ("804", "West Ham United"), ("805", "Forest Green")
GONE = "West Ham United haven't played in the competitions I cover this season."
BOTH = "West Ham United and Forest Green haven't played in the competitions I cover this season."
LAST = "What about 2024/25?"
HERS = {**RECORD, "team": "West Ham United"}
SCORER = {**TOP, "team": "West Ham United", "competition": None}
RUN = q("team_streak", team="West Ham United", stat="wins")
FIVE = q("team_recent_form", team="West Ham United", games=5)
V_UTD = q("team_comparison", team="West Ham United", opponent="Manchester United")
V_FOR = q("team_comparison", team="West Ham United", opponent="Forest Green")
SQL = "select team, sum(goals) as goals from player_matches_ai where team = 'West Ham United' and started{} group by team"


@pytest.fixture(autouse=True)
def ham(ask, conn):  # noqa: F811
    """West Ham won 3-0 in the Champions League in 2023/24 and 2-0 in 2024/25, and have not played since. Forest Green last played in 2025/26."""
    joe = lambda goals: ("y1", "Joe Kay", HAM, goals, 0)
    play(conn, 41, 2023, 3, HAM, AJAX, (3, 0), [joe(3)], "uefa.champions")
    play(conn, 42, 2024, 12, HAM, FOR, (2, 0), [joe(2)])
    play(conn, 43, 2025, 12, FOR, UTD, (1, 0), [("y2", "Kit Lee", FOR, 1, 0)])


@pytest.mark.parametrize("request_, question", [
    (HERS, "West Ham United record this season"), ({**HERS, "season": "this"}, "West Ham United record this campaign"), (FIVE, "West Ham United results this season"),
    ({**HERS, "stat": "goals"}, "West Ham United goals this season"), (RUN, "West Ham United longest winning run this season"), (SCORER, "West Ham United top scorer this season"),
])
def test_asked_for_this_season_the_reply_offers_the_clubs_last_one(ask, conn, request_, question):  # noqa: F811
    body = ask(request_, question)
    assert (body["message"], body["card"]["say"], body["card"]["chips"]) == (GONE, GONE, [LAST])
    assert "headline" not in body and body["request"] and len(ask.ai.sent) == 1
    assert conn.execute("select answer_status from questions order by id desc limit 1").fetchone()["answer_status"] == "no data"


def test_the_button_is_for_the_last_season_in_the_competition_asked_about(ask):  # noqa: F811
    body = ask({**HERS, "competition": "uefa.champions"}, "West Ham United Champions League record this season")
    assert (body["message"], body["card"]["chips"]) == (GONE, ["What about 2023/24?"])
    assert ask({**HERS, "competition": "esp.1"}, "West Ham United La Liga record this season")["card"]["chips"] == []


def test_a_stat_that_starts_this_season_has_no_button(ask):  # noqa: F811
    assert ask({**SCORER, "stat": "xg"}, "West Ham United most xG this season")["card"]["chips"] == []


def test_pressing_the_button_answers_for_that_season(ask):  # noqa: F811
    client, question, last = TestClient(app), "West Ham United top scorer this season", "West Ham United top scorer in 2024/25"
    ai = StandInAI(lambda _: SCORER, {LAST: last})
    app.dependency_overrides[get_client] = lambda: ai
    first = client.post("/api/ask", json={"question": question, "chosen": {"West Ham United": "804"}}).json()
    then = client.post("/api/ask", json={"question": LAST, "earlier": [{"question": question, "headline": first["message"]}], "follow_up_of": first["question_id"], "known": first["names"]}).json()
    assert then["card"]["say"] == "Joe Kay leads West Ham United with 2 goals in 2024/25."


@pytest.mark.parametrize("request_, question, say", [
    (HERS, "West Ham United record", "in the last five seasons"), ({**HERS, "stat": "goals"}, "West Ham United goals", "in the last five seasons"),
    (SCORER, "West Ham United top scorer", "Joe Kay leads West Ham United with 5 goals in the last five seasons."),
    (RUN, "West Ham United longest winning run", "2"), (FIVE, "West Ham United results", "2"), (FIVE, "West Ham United last 5 games", "2"),
])
def test_with_no_season_named_every_one_counts_and_the_line_says_why(ask, request_, question, say):  # noqa: F811
    body = ask(request_, question)
    assert say in body["card"]["say"] and not computed(ask)
    assert body["card"]["line"].count(GONE) == 1
    assert not any("this season" in chip for chip in body["card"]["chips"])


def test_a_past_season_is_answered_as_asked(ask):  # noqa: F811
    card = ask(HERS, "West Ham United record in 2024/25")["card"]
    assert "in 2024/25" in card["say"] and "haven't played" not in card.get("line", "") and not any("this season" in chip for chip in card["chips"])


def test_for_two_clubs_it_applies_only_if_neither_has_played(ask):  # noqa: F811
    neither = ask(V_FOR, "Compare West Ham United and Forest Green this season")
    assert (neither["message"], neither["card"]["chips"]) == (BOTH, [LAST])
    assert BOTH in ask(V_FOR, "Compare West Ham United and Forest Green")["card"]["line"]
    now = ask(V_UTD, "Compare West Ham United and Manchester United")
    assert "haven't played" not in json.dumps(now)
    met = q("head_to_head", team="West Ham United", opponent="Forest Green")
    assert ask(met, "West Ham United v Forest Green this season")["message"] == BOTH
    assert BOTH in ask(met, "West Ham United v Forest Green record")["card"]["line"]


def test_a_club_that_has_played_is_answered_as_before(ask):  # noqa: F811
    card = ask(RECORD, "PSV record")["card"]
    assert "this season" in card["say"] and "played" not in card["line"] and card["chips"][0] == "What about all five seasons?"


# Computed Answers

STARTED = "West Ham United goals by players who started"


def test_a_computed_question_about_this_season_makes_no_second_call(ask_sql, ask):  # noqa: F811
    body = ask_sql(f"{STARTED} this season", (None, SQL.format(" and season = 2026")))
    assert (body["message"], body["card"]["chips"], len(ask.ai.sent)) == (GONE, [LAST], 1) and body["request"]


@pytest.mark.parametrize("seasons", ["every", None])
def test_a_computed_answer_covers_every_season(ask_sql, ask, seasons):  # noqa: F811
    body = ask_sql(STARTED, (seasons, SQL.format("")))
    assert (body["card"]["say"], ask_sql.problems()) == ("5 goals.", [])
    assert body["card"]["line"].startswith(f"In the last five seasons. {GONE}")
    assert json.loads(next(sent for system, sent in ask.ai.sent if system == answer.COMPUTE))["not_played_this_season"] == ["West Ham United"]


def test_a_computed_answer_with_a_club_that_has_played_is_as_before(ask_sql):  # noqa: F811
    sql = "select team, sum(goals) as goals from player_matches_ai where team in ('West Ham United', 'PSV') and started and season = 2026 group by team"
    body = ask_sql("West Ham United and PSV goals by players who started", (None, sql))
    assert body["card"]["say"] == "4 goals." and "haven't" not in body["card"]["line"]
