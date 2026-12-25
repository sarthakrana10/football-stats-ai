"""Questions about a player without an Appearance this season, on the small league of test_blanks."""
import json

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client
from tests.stand_in import StandInAI
from tests.test_blanks import AJAX, GOALS, PAIR, PSV, UTD, ask, ask_sql, computed, play, q  # noqa: F401

ALL_FIVE = "What about all five seasons?"
HIS = {**GOALS, "player": "Gus Hay"}
TWO = {**PAIR, "opponent": "Gus Hay"}
NOT_PLAYED = "Gus Hay hasn't played this season."
SQL = "select player, sum(goals) as goals from player_matches_ai where player = 'Gus Hay'{} group by player_id, player"


@pytest.fixture(autouse=True)
def gus(ask, conn):  # noqa: F811
    """Gus scored 3 for Ajax in 2023/24 and 2 for PSV in 2025/26, and has not played since."""
    play(conn, 31, 2023, 3, AJAX, UTD, (3, 0), [("x9", "Gus Hay", AJAX, 3, 0)])
    play(conn, 32, 2025, 12, PSV, UTD, (2, 0), [("x9", "Gus Hay", PSV, 2, 1)])


@pytest.mark.parametrize("request_, question, say", [
    (HIS, "Gus Hay goals", "Gus Hay has 5 goals in the last five seasons."),
    ({**HIS, "venue": "home"}, "Gus Hay home goals", "Gus Hay has 5 goals at home in the last five seasons."),
    ({**HIS, "team": "PSV"}, "Gus Hay goals for PSV", "Gus Hay has 2 goals for PSV in the last five seasons."),
    (q("big_games", player="Gus Hay", stat="goals", at_least=3), "Gus Hay hat-tricks", "Gus Hay has 1 hat-trick in 2 games in the last five seasons."),
    (TWO, "Compare Ann Bee and Gus Hay goals", "Ann Bee has more goals in the last five seasons."),
    ({**PAIR, "player": "Gus Hay", "opponent": "Cy Dee"}, "Compare Gus Hay and Cy Dee goals", "Gus Hay has more goals in the last five seasons."),
])
def test_every_season_counts_and_the_line_says_why(ask, request_, question, say):  # noqa: F811
    body = ask(request_, question)
    assert body["card"]["say"] == say and not computed(ask)
    assert body["card"]["line"].endswith(f"{NOT_PLAYED} League and Champions League games only.")
    assert not any("this season" in chip for chip in body["card"]["chips"])


def test_the_line_names_both_players_if_neither_has_played(ask, conn):  # noqa: F811
    play(conn, 33, 2024, 9, PSV, UTD, (1, 0), [("x8", "Hal Ivy", PSV, 1, 0)])
    line = ask({**TWO, "player": "Hal Ivy"}, "Compare Hal Ivy and Gus Hay goals")["card"]["line"]
    assert line.startswith("Hal Ivy and Gus Hay haven't played this season.")
    body = ask({**TWO, "player": "Hal Ivy", "season": "this"}, "Compare Hal Ivy and Gus Hay goals this season")
    assert body["message"] == "Hal Ivy and Gus Hay haven't played this season."


@pytest.mark.parametrize("request_, question", [
    ({**HIS, "season": "last"}, "Gus Hay goals last season"), (q("player_recent_form", player="Gus Hay", stat="goals", games=5), "Gus Hay last 5 games"),
])
def test_other_seasons_are_answered_as_asked_without_a_button_for_this_one(ask, request_, question):  # noqa: F811
    card = ask(request_, question)["card"]
    assert "hasn't played" not in (card.get("line") or "") and not any("this season" in chip for chip in card["chips"])


@pytest.mark.parametrize("request_, question", [
    ({**HIS, "season": "this"}, "Gus Hay goals this season"), (HIS, "Gus Hay goals this season"), ({**HIS, "season": "this"}, "Gus Hay goals this campaign"),
    ({**HIS, "team": "PSV", "season": "this"}, "Gus Hay goals for PSV this season"),
    (q("player_recent_form", player="Gus Hay", stat="goals", games=5), "Gus Hay last 5 games this season"),
    (q("player_recent_form", player="Gus Hay", stat="goals", games=5, season="this"), "Gus Hay last 5 games this campaign"),
    (q("big_games", player="Gus Hay", stat="goals", at_least=3), "Gus Hay hat-tricks this season"),
    (q("favourite_opponents", player="Gus Hay", stat="goals"), "Who has Gus Hay scored against most this season?"),
])
def test_asked_for_this_season_the_reply_offers_all_five(ask, request_, question):  # noqa: F811
    body = ask(request_, question)
    assert (body["message"], body["card"]["chips"]) == (NOT_PLAYED, [ALL_FIVE])
    assert "headline" not in body and not computed(ask)


def test_pressing_that_button_keeps_the_picked_player(ask, conn):  # noqa: F811
    play(conn, 34, 2024, 9, PSV, UTD, (1, 0), [("x7", "Gus Hay", PSV, 1, 0)])
    client, five = TestClient(app), "Gus Hay goals in all five seasons"
    ai = StandInAI(lambda text: {**HIS, "season": "every" if text == five else "this"}, {ALL_FIVE: five})
    app.dependency_overrides[get_client] = lambda: ai
    question = "Gus Hay goals this season"
    first = client.post("/api/ask", json={"question": question, "chosen": {"Gus Hay": "x9"}}).json()
    assert first["names"]["Gus Hay"] == "x9" and first["request"]
    then = client.post("/api/ask", json={"question": ALL_FIVE, "earlier": [{"question": question, "headline": first["message"]}], "follow_up_of": first["question_id"], "known": first["names"]}).json()
    assert then["card"]["say"] == "Gus Hay has 5 goals in the last five seasons."


def test_a_stat_that_starts_this_season_has_no_button_for_earlier_ones(ask):  # noqa: F811
    body = ask({**HIS, "stat": "xg", "season": "this"}, "Gus Hay xG this season")
    assert body["message"] == NOT_PLAYED and not body["card"]["chips"]


def test_a_comparison_this_season_with_one_who_has_played_is_still_answered(ask):  # noqa: F811
    body = ask({**TWO, "season": "this"}, "Compare Ann Bee and Gus Hay goals this season")
    assert body["card"]["say"] == "Ann Bee has more goals this season."
    assert body["coverage_note"] == NOT_PLAYED and body["card"]["chips"][0] == ALL_FIVE


def test_a_player_who_has_played_is_answered_as_before(ask):  # noqa: F811
    body = ask(GOALS, "Ann Bee goals")
    assert body["card"]["say"] == "Ann Bee has 4 goals this season." and "played" not in body["card"]["line"]
    assert "played" not in ask({**GOALS, "team": "Ajax"}, "Ann Bee goals for Ajax")["card"]["line"]


# Computed Answers

STARTED = "Gus Hay goals in games he started"


@pytest.mark.parametrize("seasons", ["every", None])
def test_a_computed_answer_covers_every_season_too(ask_sql, ask, seasons):  # noqa: F811
    body = ask_sql(STARTED, (seasons, SQL.format(" and started")))
    assert (body["card"]["say"], ask_sql.problems()) == ("5 goals.", [])
    assert body["card"]["line"].startswith(f"In the last five seasons. {NOT_PLAYED}")
    assert json.loads(next(sent for system, sent in ask.ai.sent if system == answer.COMPUTE))["not_played_this_season"] == ["Gus Hay"]


def test_a_computed_answer_for_this_season_alone_is_sent_back(ask_sql):  # noqa: F811
    body = ask_sql(STARTED, (None, SQL.format(" and started and season = 2025")), (None, SQL.format(" and started")))
    assert body["card"]["say"] == "5 goals." and "covers every season" in ask_sql.problems()[0]


def test_one_such_player_makes_a_computed_comparison_cover_every_season(ask_sql):  # noqa: F811
    sql = "select player, sum(goals) as goals from player_matches_ai where player in ('Ann Bee', 'Gus Hay') and started{} group by player_id, player order by goals desc"
    body = ask_sql("Ann Bee and Gus Hay goals in games they started", (None, sql.format(" and season = 2026")), (None, sql.format("")), headline="{1.player} has more goals")
    assert [r["goals"] for r in body["proof"]] == [11, 5] and NOT_PLAYED in body["card"]["line"]


@pytest.mark.parametrize("question, seasons", [(f"{STARTED} this season", None), (f"{STARTED} this campaign", [2026])])
def test_a_computed_question_about_this_season_offers_all_five(ask_sql, question, seasons):  # noqa: F811
    body = ask_sql(question, (seasons, SQL.format(" and started and season = 2026")))
    assert (body["message"], body["card"]["chips"]) == (NOT_PLAYED, [ALL_FIVE]) and body["names"]["Gus Hay"] == "x9" and body["request"]
    assert not ask_sql.problems()


def test_a_computed_answer_about_a_player_who_has_played_is_not_changed(ask_sql, ask):  # noqa: F811
    body = ask_sql("Ann Bee goals in games she started", (None, "select sum(goals) as goals from player_matches_ai where player = 'Ann Bee' and started and season = 2026"))
    assert body["card"]["line"].startswith("In 2026/27.") and "played" not in body["card"]["line"]
    assert "not_played_this_season" not in json.loads(ask.ai.sent[-1][1])


# Where this meets ties and dates

@pytest.mark.parametrize("names, line", [(("Gus Hay", "Hal Ivy"), "Gus Hay and Hal Ivy haven't played this season."), (("Gus Hay", "Ann Bee"), NOT_PLAYED)])
def test_a_tie_with_such_a_player_names_both_and_says_who_has_not_played(ask_sql, conn, names, line):  # noqa: F811
    play(conn, 35, 2024, 9, PSV, UTD, (3, 0), [("x8", "Hal Ivy", PSV, 3, 0)])
    sql = f"select player, opponent, match_date, goals from player_matches_ai where player in {names} and goals = 3 order by goals desc limit 1"
    play(conn, 36, 2024, 10, PSV, UTD, (3, 0), [("x1", "Ann Bee", PSV, 3, 0)])
    body = ask_sql(f"Who has more hat-tricks as the best in a game, {names[0]} or {names[1]}?", (None, sql), headline="They have {1.goals} each")
    assert all(name in body["headline"] for name in names) and len(body["proof"]) == 2, ask_sql.problems()
    assert line in body["card"]["line"]


def test_a_day_without_a_match_of_his_gives_the_last_one(ask_sql):  # noqa: F811
    sql = "select goals from player_matches_ai where player = 'Gus Hay' and match_date = '2026-11-10'"
    body = ask_sql("How many goals did Gus Hay score on 10 November 2026?", (None, sql))
    assert body["message"] == "I have no Gus Hay match on 10 November 2026. The last one before that was PSV 2-0 Manchester United on 12 November 2025. Domestic cups aren't in my data."


# Players without a game in the named competition

UCL, IN_UCL = "uefa.champions", "Cy Dee hasn't played in the Champions League this season."
CUP = {**GOALS, "player": "Cy Dee", "competition": UCL}
CUP_PAIR = {**PAIR, "competition": UCL}
CUP_SQL = "select sum(goals) as goals from player_matches_ai where player = 'Cy Dee' and started and competition = 'uefa.champions'{}"
CUP_QUESTION = "Cy Dee Champions League goals in games he started"


@pytest.fixture
def cup(ask, conn):  # noqa: F811
    """Cy scored 2 in the Champions League in 2024/25, and has played only in the leagues since. Ann scored 1 then and has played there this season, without a goal."""
    play(conn, 41, 2024, 20, AJAX, UTD, (3, 0), [("x2", "Cy Dee", AJAX, 2, 0), ("x1", "Ann Bee", AJAX, 1, 0)], UCL)
    play(conn, 42, 2026, 21, PSV, UTD, (0, 0), [("x1", "Ann Bee", PSV, 0, 0)], UCL)


@pytest.mark.usefixtures("cup")
@pytest.mark.parametrize("by_ai", [False, True])
def test_no_game_in_the_competition_this_season_counts_every_season(ask, request, by_ai):  # noqa: F811
    if by_ai:
        request.getfixturevalue("read_by_ai")
    body = ask(CUP, "Cy Dee Champions League goals")
    assert body["card"]["say"] == "Cy Dee has 2 goals in the last five seasons in the Champions League." and bool(ask.ai.sent) is by_ai
    assert body["card"]["line"] == f"In 1 game. {IN_UCL}"
    assert not any("this season" in chip for chip in body["card"]["chips"])


def test_league_on_its_own_counts_as_a_competition(ask, conn):  # noqa: F811
    play(conn, 43, 2026, 22, PSV, UTD, (1, 0), [("x9", "Gus Hay", PSV, 1, 0)], UCL)
    body = ask({**HIS, "competition": "league"}, "Gus Hay league goals")
    assert body["card"]["say"] == "Gus Hay has 5 goals in the last five seasons in the league."
    assert body["card"]["line"].endswith("Gus Hay hasn't played in the league this season.")


@pytest.mark.usefixtures("cup")
def test_one_such_player_makes_a_comparison_cover_every_season(ask):  # noqa: F811
    body = ask(CUP_PAIR, "Compare Ann Bee and Cy Dee Champions League goals")
    assert body["card"]["say"] == "Cy Dee has more goals in the last five seasons in the Champions League." and IN_UCL in body["card"]["line"]
    now = ask({**CUP_PAIR, "season": "this"}, "Compare Ann Bee and Cy Dee Champions League goals this season")
    assert now["coverage_note"] == IN_UCL and now["card"]["chips"][0] == ALL_FIVE
    both = ask({**CUP_PAIR, "player": "Gus Hay", "opponent": "Cy Dee"}, "Compare Gus Hay and Cy Dee Champions League goals")
    assert "Gus Hay and Cy Dee haven't played in the Champions League this season." in both["card"]["line"]


@pytest.mark.usefixtures("cup")
def test_asked_for_this_season_the_button_keeps_the_player_and_the_competition(conn):
    play(conn, 44, 2024, 23, PSV, UTD, (1, 0), [("x6", "Cy Dee", PSV, 1, 0)], UCL)
    client, five = TestClient(app), "Cy Dee Champions League goals in all five seasons"
    ai = StandInAI(lambda text: {**CUP, "season": "every" if text == five else "this"}, {ALL_FIVE: five})
    app.dependency_overrides[get_client] = lambda: ai
    question = "Cy Dee Champions League goals this season"
    first = client.post("/api/ask", json={"question": question, "chosen": {"Cy Dee": "x2"}}).json()
    assert (first["message"], first["card"]["chips"], first["request"]["competition"]) == (IN_UCL, [ALL_FIVE], UCL)
    then = client.post("/api/ask", json={"question": ALL_FIVE, "earlier": [{"question": question, "headline": first["message"]}], "follow_up_of": first["question_id"], "known": first["names"]}).json()
    assert then["card"]["say"] == "Cy Dee has 2 goals in the last five seasons in the Champions League."


@pytest.mark.usefixtures("cup")
def test_a_player_who_played_there_without_scoring_has_0_this_season(ask):  # noqa: F811
    card = ask({**GOALS, "competition": UCL}, "Ann Bee Champions League goals")["card"]
    assert card["say"] == "Ann Bee has no goals this season in the Champions League." and "played" not in card["line"] and ALL_FIVE in card["chips"]


@pytest.mark.parametrize("season, question", [(None, "Ann Bee Champions League goals"), ("this", "Ann Bee Champions League goals this season")])
def test_a_player_who_never_played_there_gets_no_button(ask, season, question):  # noqa: F811
    body = ask({**GOALS, "competition": UCL, "season": season}, question)
    assert (body["message"], body["card"]["chips"]) == ("Ann Bee hasn't played in the Champions League in the last five seasons.", [])


@pytest.mark.usefixtures("cup")
def test_a_computed_answer_counts_every_season_of_the_competition(ask_sql):  # noqa: F811
    body = ask_sql(CUP_QUESTION, (None, CUP_SQL.format(" and season = 2026")), (None, CUP_SQL.format("")))
    assert body["card"]["say"] == "2 goals." and "covers every season" in ask_sql.problems()[0]
    assert body["card"]["line"] == f"In the last five seasons. {IN_UCL}"


@pytest.mark.usefixtures("cup")
def test_a_computed_question_about_the_competition_this_season_offers_all_five(ask_sql):  # noqa: F811
    body = ask_sql(f"{CUP_QUESTION} this season", (None, CUP_SQL.format(" and season = 2026")))
    assert (body["message"], body["card"]["chips"]) == (IN_UCL, [ALL_FIVE])


@pytest.mark.parametrize("when", ["", " this season"])
def test_a_computed_question_about_one_who_never_played_there_gets_no_button(ask_sql, when):  # noqa: F811
    body = ask_sql(f"Cy Dee Champions League goals in games he started{when}", (None, CUP_SQL.format("")))
    assert (body["message"], body["card"]["chips"]) == ("Cy Dee hasn't played in the Champions League in the last five seasons.", [])


@pytest.mark.usefixtures("cup")
def test_a_computed_answer_for_one_who_played_there_stays_this_seasons(ask_sql):  # noqa: F811
    sql = CUP_SQL.replace("Cy Dee", "Ann Bee").format(" and season = 2026")
    body = ask_sql("Ann Bee Champions League goals in games she started", (None, sql))
    assert body["card"]["say"] == "0 goals." and "played" not in body["card"]["line"]


@pytest.mark.usefixtures("cup")
def test_a_competition_left_out_is_not_the_one_asked_about(ask_sql):  # noqa: F811
    sql = "select sum(goals) as goals from player_matches_ai where player = 'Cy Dee' and competition <> 'uefa.champions' and season = 2026"
    body = ask_sql("Cy Dee goals in games he started outside the Champions League", (None, f"{sql} and started"))
    assert body["card"]["say"] == "1 goals." and "played" not in body["card"]["line"]


HERS = "select sum(goals) as goals from player_matches_ai where player = 'Ann Bee' and season = 2026"


@pytest.mark.parametrize("question, sql", [
    ("Ann Bee goals against Champions League clubs this season", f"{HERS} and opponent in (select team from player_matches_ai where competition = 'uefa.champions')"),
    ("Has Ann Bee scored more goals than the top Champions League scorer this season?",
     f"with hers as ({HERS}), top as (select max(goals) as most from player_seasons_ai where competition = 'uefa.champions' and season = 2026) select hers.goals, top.most from hers, top"),
])
def test_a_competition_that_is_not_about_the_players_own_games(ask_sql, conn, question, sql):  # noqa: F811
    play(conn, 45, 2026, 24, UTD, AJAX, (1, 0), [("x2", "Cy Dee", UTD, 1, 0)], UCL)
    body = ask_sql(question, (None, sql), headline="Ann Bee has {1.goals}")
    assert body.get("headline") and "played" not in str(body["card"]), body


@pytest.mark.usefixtures("cup")
@pytest.mark.parametrize("sql", [
    "with t as (select * from player_matches_ai where competition = 'uefa.champions') select sum(goals) as goals from t where player = 'Cy Dee' and started",
    "with t as (select * from player_matches_ai where player = 'Cy Dee') select sum(goals) as goals from t where competition in ('uefa.champions') and started",
])
def test_the_competition_may_be_kept_to_in_another_part_of_the_query(ask_sql, sql):  # noqa: F811
    assert ask_sql(CUP_QUESTION, (None, sql))["card"]["line"] == f"In the last five seasons. {IN_UCL}"
