"""A record covers every season the app has unless the fan names one, on the small league of test_blanks. The stand-in AI leaves the seasons empty."""
import pytest

from app import answer
from tests.test_blanks import AJAX, HERS, PSV, TOP, ask, ask_sql, computed, play, q  # noqa: F401
from tests.test_name_the_seasons import THIS_ONE, press  # noqa: F401

BIGGEST = q("biggest_results", team="PSV", stat="wins", limit=1)
RUN = q("team_streak", team="PSV", stat="unbeaten")
GAME = "select goals, opponent, match_date from player_matches_ai where player = 'Ann Bee'{} order by goals desc fetch first 1 rows with ties"
CLUB = "select distinct match_id, team, opponent, goals_for as goals, goals_for - goals_against as size from player_matches_ai where team = 'PSV'{} order by size desc fetch first 1 rows with ties"
RUNS = """with m as (select distinct match_id, match_date, goals_for >= goals_against as kept from player_matches_ai where team = 'PSV'{}),
          r as (select *, row_number() over (order by match_date) - row_number() over (partition by kept order by match_date) as run from m)
          select count(*) as goals from r where kept group by run order by goals desc fetch first 1 rows with ties"""
THIS = " and season = 2026"


# Verified queries

@pytest.mark.parametrize("request_, question, say", [
    (BIGGEST, "PSV biggest win", "PSV's biggest win in the last five seasons: PSV 3-1 Ajax."),
    ({**BIGGEST, "team": None}, "Biggest win in any match", "The biggest win in the last five seasons: Ajax 4-0 Manchester United."),
    (RUN, "PSV longest unbeaten run", "PSV's longest unbeaten run in the last five seasons: 4 matches."),
])
def test_a_club_record_covers_every_season_and_its_button_asks_for_this_one(ask, request_, question, say):  # noqa: F811
    body = ask(request_, question)
    assert body["card"]["say"] == say and "Seasons: 2022/23 to 2026/27" in body["assumptions"] and not computed(ask)
    assert not request_["team"] or body["card"]["chips"][0] == THIS_ONE


def test_a_season_the_fan_names_wins_and_top_scorers_are_still_this_season(ask):  # noqa: F811
    assert "this season: 2 matches" in ask(RUN, "PSV longest unbeaten run this season")["card"]["say"]
    assert "in 2025/26" in ask(BIGGEST, "PSV biggest win in 2025/26")["card"]["say"]
    assert "this season" in ask(TOP, "Top scorers in the Premier League")["card"]["say"]


def test_the_button_gives_the_run_of_this_season(press):  # noqa: F811
    button, body = press(RUN, "PSV longest unbeaten run", "PSV longest unbeaten run this season", {**RUN, "season": "this"})
    assert button == THIS_ONE and body["card"]["say"] == "PSV's longest unbeaten run this season: 2 matches."


# Computed Answers

@pytest.mark.parametrize("question, sql, best", [
    ("Ann Bee most goals in a game", GAME.format(""), "4"),
    ("Ann Bee most goals in a game", GAME.format("").replace("goals desc", "goals desc, match_date desc").replace("with ties", "only"), "4"),
    ("Ann Bee most goals in a game", "select max(goals) as goals from player_matches_ai where player = 'Ann Bee'", "4"),
    ("Ann Bee most goals in a game", "select match_date, goals from player_matches_ai where player = 'Ann Bee' and goals = (select max(goals) from player_matches_ai where player = 'Ann Bee')", "4"),
    ("Ann Bee most goals in a game", "select * from (select goals, rank() over (order by goals desc) as rank from player_matches_ai where player = 'Ann Bee') m where rank = 1", "4"),
    ("Who has the most goals in one game?", "select player, max(goals) as goals from player_matches_ai where goals is not null group by player_id, player order by goals desc fetch first 1 rows with ties", "4"),
    ("PSV biggest win by goals", CLUB.format(""), "3"),
    ("PSV longest run without a defeat", RUNS.format(""), "4"),
    ("PSV longest run without a defeat", f"select max(goals) as goals from ({RUNS.format('')}) x", "4"),
    ("When did Ann Bee assist the most?", "select season, sum(assists) as goals from player_matches_ai where player = 'Ann Bee' group by season order by goals desc fetch first 1 rows with ties", "1"),
    ("Ann Bee best campaign for goals", "select max(goals) as goals from (select season, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by season) s", "4"),
    ("Ann Bee best campaign for goals", "select player, season, goals from player_seasons_ai where player = 'Ann Bee' order by goals desc fetch first 1 rows with ties", "4"),
])
def test_a_record_the_ai_says_no_season_for_is_accepted_at_once(ask_sql, ask, question, sql, best):  # noqa: F811
    body = ask_sql(question, (None, sql))
    assert body.get("headline") == f"{best} goals", ask_sql.problems()
    assert body["card"]["line"] == "In the last five seasons. League and Champions League games only." and "Seasons: 2022/23 to 2026/27" in body["assumptions"]
    assert [system for system, _ in ask.ai.sent] == [answer.PICK, answer.COMPUTE]


def test_a_record_of_this_season_alone_is_turned_down(ask_sql):  # noqa: F811
    for question, sql in (("Ann Bee most goals in a game", GAME), ("PSV biggest win by goals", CLUB), ("PSV longest run without a defeat", RUNS)):
        assert "headline" in ask_sql(question, (None, sql.format(THIS)), (None, sql.format("")))
        assert "leaves out 2022, 2023, 2024, 2025" in ask_sql.problems()[0]


@pytest.mark.parametrize("question, seasons", [("Ann Bee most goals in a game this season", None), ("Ann Bee most goals in a game this campaign", None), ("Ann Bee most goals in a game of late", [2026])])
def test_a_season_named_for_a_record_wins(ask_sql, question, seasons):  # noqa: F811
    body = ask_sql(question, (seasons, GAME.format("")), (seasons, GAME.format(THIS)))
    assert body["headline"] == "2 goals" and "season 2026" in ask_sql.problems()[0]


TOTALS = "select player, sum(goals) as goals from player_matches_ai where goals is not null{} group by player_id, player order by goals desc fetch first 1 rows with ties"


@pytest.mark.parametrize("sql", [
    TOTALS, "select player, sum(goals) as goals, max(team_matches) as games from player_seasons_ai where goals is not null{} group by player_id, player order by goals desc fetch first 1 rows with ties",
    "select player, goals from player_seasons_ai where competition = 'eng.1' and goals > 0{} order by goals desc fetch first 1 rows with ties",
    "select player, goals from (select player, sum(goals) as goals from player_matches_ai where goals is not null{0} group by player_id, player) t "
    "where goals = (select max(total) from (select sum(goals) as total from player_matches_ai where true{0} group by player_id) x)",
])
def test_a_leaderboard_is_still_this_season(ask_sql, sql):  # noqa: F811
    assert "headline" in ask_sql("Scorers as a starter, ranked", (None, sql.format(THIS))) and not ask_sql.problems()
    ask_sql("Scorers as a starter, ranked", (None, sql.format("")))
    assert "season 2026" in ask_sql.problems()[0]


def test_a_ranking_of_one_seasons_totals_or_of_one_match_is_no_record(ask_sql):  # noqa: F811
    by_season = "select player, season, sum(goals) as goals from player_matches_ai where goals is not null and season = 2026 group by player_id, player, season order by goals desc fetch first 1 rows with ties"
    last_match = "select player, goals from player_matches_ai where match_id = (select match_id from player_matches_ai where team = 'PSV' and season = 2026 order by match_date desc fetch first 1 rows only) and goals > 0 order by goals desc"
    for question, sql in (("Scorers as a starter, ranked", by_season), ("Scorers in PSV's newest match", last_match)):
        assert "headline" in ask_sql(question, (None, sql)) and not ask_sql.problems()


# Ties over several seasons

@pytest.fixture
def level(ask, conn):  # noqa: F811
    """Ann Bee and PSV do the same on one day of each of these seasons, with defeats around it."""
    def add(*seasons):
        for i, season in enumerate(seasons):
            for j, score in enumerate(((0, 1), (6, 0), (0, 1))):
                play(conn, 300 + 10 * i + j, season, 20 + j, PSV, AJAX, score, [("x1", "Ann Bee", PSV, score[0], 0)], "ger.1")
    return add


@pytest.mark.parametrize("seasons, which", [
    ((2023, 2025), "PSV 6-0 Ajax on 21 Nov 2025 and PSV 6-0 Ajax on 21 Nov 2023"),
    ((2022, 2023, 2024, 2025), "4 matches. The three most recent are PSV 6-0 Ajax on 21 Nov 2025, PSV 6-0 Ajax on 21 Nov 2024 and PSV 6-0 Ajax on 21 Nov 2023"),
])
def test_the_same_score_in_several_seasons_is_told_apart_by_its_date(ask, level, seasons, which):  # noqa: F811
    level(*seasons)
    body = ask(BIGGEST, "PSV biggest win")
    assert body["headline"] == f"PSV's biggest win in the last five seasons: {which}" and len(body["proof"]) == len(seasons)
    assert body["summary"] == "Top of the list: PSV 6-0 Ajax on 2025-11-21."


def test_equally_long_runs_in_several_seasons_are_counted(ask, level):  # noqa: F811
    level(2022, 2023, 2024, 2025)
    body = ask({**RUN, "stat": "wins", "competition": "ger.1"}, "PSV longest winning run in the Bundesliga")
    assert body["card"]["line"] == "On 21 Nov 2025. It is the latest of 4 runs this long. The two before it were on 21 Nov 2024 and on 21 Nov 2023."


def test_a_computed_record_reached_in_several_seasons_names_the_three_latest(ask_sql, level):  # noqa: F811
    level(2022, 2023, 2024, 2025)
    body = ask_sql("Ann Bee most goals in a game", (None, GAME.format("").replace("with ties", "only")), headline="Ann Bee scored {1.goals} against {1.opponent}")
    assert body["headline"] == ("Ann Bee scored 6 against Ajax. 4 games are level. The three most recent are against Ajax on 21 Nov 2025, against Ajax on 21 Nov 2024 "
                                "and against Ajax on 21 Nov 2023."), ask_sql.problems()
    assert body["card"]["line"] == "In the last five seasons. League and Champions League games only." and len(body["proof"]) == 4


def test_a_best_season_reached_more_than_once_names_each(ask_sql, level):  # noqa: F811
    level(2022, 2023)
    sql = "select season, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by season order by goals desc limit 1"
    body = ask_sql("Ann Bee best season for goals", (None, sql), headline="Ann Bee scored {1.goals} in {1.season} and {2.season}")
    assert body["headline"] in ("Ann Bee scored 6 in 2022/23 and 2023/24", "Ann Bee scored 6 in 2023/24 and 2022/23"), ask_sql.problems()
    assert len(body["proof"]) == 2 and body["card"]["line"].startswith("In the last five seasons.")
