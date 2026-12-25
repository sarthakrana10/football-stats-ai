"""Plain questions are read by code and use no AI. One word more and the AI reads them. On the small league of test_blanks."""
import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app, get_client
from tests.stand_in import StandInAI
from tests.test_blanks import GOALS, PSV, ask, play, q  # noqa: F401

NONE = q("none", rephrasings=["One?", "Two?"])


@pytest.fixture
def league(ask, conn):  # noqa: F811
    """The league of test_blanks with a Champions League match, a table and Detailed stats."""
    play(conn, 9, 2026, 15, PSV, ("803", "Manchester United"), (5, 0), [("x1", "Ann Bee", PSV, 5, 0)], "uefa.champions")
    conn.execute("""update appearances set stats = stats || '{"yellowCards": 1}' where match_id = '89'""")
    db.save_detailed(conn, "89", {"x1": {"minutes": 90, "expectedGoals": 0.5, "totalShots": 4, "shotsOnTarget": 2}})
    return ask


def last_trace(conn):
    return conn.execute("select trace from questions order by id desc limit 1").fetchone()["trace"]


@pytest.mark.parametrize("question, blanks", [
    ("Ann Bee goals", {}),
    ("ann bee's goals?", {}),
    ("Ann Bee goals this season", {"season": "this"}),
    ("How many goals has Ann Bee scored this season?", {"season": "this"}),
    ("how many goals did Ann Bee score last season", {"season": "last"}),
    ("Ann Bee's assists the season before last", {"stat": "assists", "season": "before last"}),
    ("What are Ann Bee's goals and assists in 2024/25?", {"stat": "goals_and_assists", "season": 2024}),
    ("goals by Ann Bee in the 24/25 season", {"season": 2024}),
    ("Ann Bee Premier League goals", {"competition": "eng.1"}),
    ("Ann Bee goals in the prem last season", {"competition": "eng.1", "season": "last"}),
    ("Show me Ann Bee's league goals", {"competition": "league"}),
    ("How many yellow cards does Ann Bee have in the Champions League?", {"stat": "yellow_cards", "competition": "uefa.champions"}),
    ("What's Ann Bee's expected goals?", {"stat": "xg"}),
    ("how many minutes has Ann Bee played", {"stat": "minutes"}),
    ("Ann Bee shots on target", {"stat": "shots_on_target"}),
])
def test_one_player_and_one_stat_need_no_ai_and_get_the_ais_answer(league, conn, request, question, blanks):
    body = league(NONE, question)
    assert league.ai.sent == [] and body["request"] == {**GOALS, "at_least": None, **blanks}
    assert last_trace(conn)["read_by"] == "code"
    request.getfixturevalue("read_by_ai")
    by_ai = league({**GOALS, **blanks}, question)
    assert len(league.ai.sent) == 1 and last_trace(conn)["read_by"] == "ai"
    assert {**body, "question_id": 0} == {**by_ai, "question_id": 0}


@pytest.mark.parametrize("question, competition", [("Bundesliga table", "ger.1"), ("Show me the Premier League table", "eng.1"), ("champions league standings?", "uefa.champions")])
def test_a_competitions_table_needs_no_ai(league, conn, question, competition):
    league(NONE, question)
    trace = last_trace(conn)
    assert league.ai.sent == [] and trace["read_by"] == "code"
    assert trace["request"] == {**q("competition_table", competition=competition), "at_least": None}


@pytest.mark.parametrize("question", [
    # Another condition.
    "Ann Bee goals per game this season", "Ann Bee goals against", "Ann Bee goals conceded", "Ann Bee away goals", "Ann Bee own goals", "Ann Bee big chances created", "Ann Bee first goals",
    "Ann Bee goals in a game", "Ann Bee goals by league", "Ann Bee goals by season", "Ann Bee goals each season", "Ann Bee goals in total", "Ann Bee last 5 goals", "Ann Bee goals last 5",
    "Ann Bee goals in all competitions", "Ann Bee goals for PSV", "Ann Bee goals v Ajax", "Ann Bee goals as a sub", "Ann Bee goals rank", "Ann Bee goals under 21", "Did Ann Bee score goals?",
    "In how many minutes has Ann Bee scored this season?", "In how many games has Ann Bee scored goals?",
    # Something left out.
    "Ann Bee has no goals", "Ann Bee hasn't scored goals", "Ann Bee goals not in the Premier League", "Ann Bee goals outside the Premier League", "Ann Bee non league goals",
    # Two of something.
    "Ann Bee and Cy Dee goals", "Ann Bee Cy Dee goals", "Ann Bee goals Ann Bee", "Ann Bee goals assists", "Ann Bee goals, minutes", "Ann Bee goals this season last season", "Ann Bee goals in 2024/25 and 2025/26",
    "Ann Bee goals Premier League La Liga", "Ann Bee Premier League league goals", "Ann Bee goals? Premier League table?",
    # A season code doesn't read.
    "Ann Bee goals in 2025", "Ann Bee goals since 2024/25", "Ann Bee goals from 2024/25", "Ann Bee goals next season", "Ann Bee goals season", "Ann Bee career goals", "Ann Bee goals on 10/11", "Ann Bee goals 2024/25/26",
    # Another competition, or a misspelling.
    "Ann Bee FA Cup goals", "Ann Bee goals in the Scottish Premier League", "Ann Bee goals in League Two", "Ann Bee golas", "Ann Bee goals this seson", "Ann Bee goals > 5", "Ann Bee -goals", "<player> goals Ann Bee",
    # No player, no stat, or a club.
    "Ann Bee", "Ann Bee this season", "goals this season", "PSV goals", "PSV goals this season",
    "table", "league table", "Bundesliga", "Bundesliga table last season", "Bundesliga table 2024/25", "Bundesliga home table", "bottom of the Bundesliga table", "Austrian Bundesliga table", "Bundesliga 2 table",
    "Women's Champions League table", "PSV Premier League table", "Premier League and La Liga table", "Premier League table goals", "Bundesliga table without the winners", "World Cup table",
])
def test_one_odd_word_sends_the_question_to_the_ai(league, conn, question):
    league(NONE, question)
    assert len(league.ai.sent) >= 1 and last_trace(conn)["read_by"] == "ai"


def test_a_player_whose_name_is_an_ordinary_word_is_only_read_once_picked(league, conn):
    play(conn, 10, 2026, 16, PSV, ("803", "Manchester United"), (1, 0), [("x9", "Goals", PSV, 1, 0)])
    league(NONE, "Goals this season")
    assert last_trace(conn)["read_by"] == "ai"
    app.dependency_overrides[get_client] = lambda: league.ai
    league.ai.sent.clear()
    body = TestClient(app).post("/api/ask", json={"question": "Goals assists", "chosen": {"Goals": "x9"}}).json()
    assert body["headline"].startswith("Goals (PSV): 0 assists") and league.ai.sent == []


def test_a_season_the_data_lacks_is_refused_as_before(league):
    assert league(NONE, "Ann Bee goals in 2019/20")["message"] == "I don't have 2019/20. My data covers 2022/23 to 2026/27."
    assert league.ai.sent == []


def test_this_season_is_the_one_just_finished_until_a_new_match(league, conn):
    conn.execute("delete from detailed_stats")
    conn.execute("delete from appearances where match_id in (select id from matches where season = 2026)")
    conn.execute("delete from matches where season = 2026")
    assert league(NONE, "Ann Bee goals this season")["season"].startswith("2025/26") and league.ai.sent == []


@pytest.mark.parametrize("question, player, competition, said", [
    # He has left, and hasn't played this season.
    ("Old Boy goals", "Old Boy", None, "Old Boy (PSV): 2 goals in the last five seasons"),
    ("Old Boy Premier League goals", "Old Boy", "eng.1", "Old Boy (PSV): 2 goals in the last five seasons in the Premier League"),
    ("Old Boy goals this season", "Old Boy", None, "Old Boy hasn't played this season."),
    # He has played this season, but not in this competition.
    ("Cy Dee Champions League goals", "Cy Dee", "uefa.champions", "Cy Dee hasn't played in the Champions League in the last five seasons."),
])
def test_a_player_who_is_not_playing_now_gets_the_seasons_the_ais_reading_gives(league, conn, request, question, player, competition, said):
    play(conn, 11, 2025, 17, PSV, ("803", "Manchester United"), (2, 0), [("x8", "Old Boy", PSV, 2, 0)])
    body = league(NONE, question)
    assert league.ai.sent == [] and body.get("headline", body.get("message")).startswith(said)
    request.getfixturevalue("read_by_ai")
    by_ai = league({**GOALS, "player": player, "competition": competition, "season": "this" if "this season" in question else None}, question)
    assert {**body, "question_id": 0} == {**by_ai, "question_id": 0}


def test_a_follow_up_that_was_rewritten_is_read_by_the_ai(league, conn):
    def post(question, rewritten):
        league.ai = StandInAI(lambda _: {**GOALS, "season": "last"}, {question: rewritten})
        app.dependency_overrides[get_client] = lambda: league.ai
        body = {"question": question, "earlier": [{"question": "Ann Bee assists last season", "headline": "Ann Bee: 0 assists"}], "known": {"Ann Bee": "x1"}}
        TestClient(app).post("/api/ask", json=body)
        return len(league.ai.sent), last_trace(conn)["read_by"]

    assert post("And goals?", "Ann Bee goals last season") == (2, "ai")
    # It made sense on its own, so only the call that checks that is left.
    assert post("Ann Bee goals last season", "Ann Bee goals last season") == (1, "code")


def test_a_plain_question_costs_nothing_and_counts_towards_the_limit(league, conn):
    asks = lambda: conn.execute("select count(*) as n from asks").fetchone()["n"]
    before = asks()
    body = league(NONE, "Ann Bee goals this season")
    row = conn.execute("select * from questions where id = %s", (body["question_id"],)).fetchone()
    assert (row["answer_status"], row["answer_type"], row["verified_query"], row["model"], row["cost_usd"], row["input_tokens"]) == ("answered", "verified", "player_season_stat", None, 0, 0)
    assert row["trace"]["calls"] == [] and asks() == before + 1
