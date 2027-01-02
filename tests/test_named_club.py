"""Questions about what a player did for a club the question names, on the small league of test_blanks. Ann scored 3 for PSV in 2025/26 and 4 this season."""
import pytest

from tests.test_blanks import AJAX, GOALS, HERS, UTD, ask, ask_sql, computed, play  # noqa: F401
from tests.test_club_not_played import FOR, GONE, HAM, LAST
from tests.test_name_the_seasons import THIS_ONE

FOR_PSV = {**GOALS, "team": "PSV"}


# Verified Answers

def test_a_club_he_still_plays_for_counts_every_season_with_a_button_for_this_one(ask):  # noqa: F811
    body = ask(FOR_PSV, "Ann Bee goals for PSV")
    assert body["card"]["say"] == "Ann Bee has 7 goals for PSV in the last five seasons."
    assert "3 in 2025/26, 4 in 2026/27" in body["card"]["line"]
    assert body["card"]["chips"][0] == THIS_ONE and not computed(ask)


def test_this_season_read_by_the_ai_is_this_season(ask):  # noqa: F811
    assert ask({**FOR_PSV, "season": "this"}, "How many is Ann Bee scoring for PSV?")["card"]["say"] == "Ann Bee has 4 goals for PSV this season."


@pytest.mark.parametrize("stat, words", [("minutes", "minutes"), ("xg", "xG"), ("shots", "shots")])
def test_a_stat_that_starts_this_season_is_this_seasons_for_a_club_he_still_plays_for(ask, stat, words):  # noqa: F811
    body = ask({**FOR_PSV, "stat": stat}, f"Ann Bee {words} for PSV")
    assert body["card"]["say"].endswith("for PSV this season.") and "last five seasons" not in str(body) and " games" not in body["card"]["say"]


# Computed Answers

STARTED = "Ann Bee goals for PSV in games she started"
PSV_SQL = HERS.format(" and team = 'PSV' and started{}")
THIS = " and season = 2026"


def test_a_computed_answer_counts_every_season_too(ask_sql):  # noqa: F811
    body = ask_sql(STARTED, (None, PSV_SQL.format("")))
    assert (body["headline"], ask_sql.problems()) == ("Since 2022/23, 7 goals", [])
    assert ask_sql(STARTED, (None, PSV_SQL.format(THIS)), (None, PSV_SQL.format("")))["headline"] == "Since 2022/23, 7 goals"
    assert "leaves out 2022, 2023, 2024, 2025" in ask_sql.problems()[0]


@pytest.mark.parametrize("seasons, question", [(None, f"{STARTED} this season"), ([2026], f"{STARTED} right now")])
def test_a_computed_answer_about_this_season_stays_so(ask_sql, seasons, question):  # noqa: F811
    assert (ask_sql(question, (seasons, PSV_SQL.format(THIS)))["headline"], ask_sql.problems()) == ("4 goals", [])


def test_a_computed_answer_on_a_stat_that_starts_this_season_stays_so(ask_sql, conn):  # noqa: F811
    conn.execute("""insert into detailed_stats (match_id, player_id, stats) values ('84', 'x1', '{"minutes": 90}')""")
    sql = "select sum(minutes) as minutes from player_matches_ai where player = 'Ann Bee' and team = 'PSV' and started and season = 2026"
    body = ask_sql("Ann Bee minutes for PSV in games she started", (None, sql), headline="{1.minutes} minutes")
    assert (body.get("headline"), ask_sql.problems()) == ("90 minutes", [])


def test_two_players_at_two_clubs_are_counted_over_the_same_seasons(ask_sql):  # noqa: F811
    sql = """select player, sum(goals) as goals from player_matches_ai where (player = 'Ann Bee' and team = 'PSV' or player = 'Cy Dee' and team = 'Ajax'){}
             group by player_id, player order by goals desc"""
    body = ask_sql("Who scored more, Ann Bee for PSV or Cy Dee for Ajax?", (None, sql.format(THIS)), (None, sql.format("")), headline="{1.player} has more goals")
    assert [(r["player"], r["goals"]) for r in body["proof"]] == [("Ann Bee", 7), ("Cy Dee", 2)]
    assert "leaves out" in ask_sql.problems()[0]


# A club without a match this season

@pytest.fixture
def ham(ask, conn):  # noqa: F811
    """Joe scored 2 for West Ham in 2024/25, their last match, and plays for Manchester United now."""
    play(conn, 42, 2024, 12, HAM, FOR, (2, 0), [("y1", "Joe Kay", HAM, 2, 0), ("y3", "Sam Rye", HAM, 0, 0)])
    play(conn, 44, 2026, 14, UTD, AJAX, (2, 0), [("y1", "Joe Kay", UTD, 2, 0)])


BEST = "select season, sum(goals) as goals from player_matches_ai where team = 'West Ham United' group by season order by goals desc fetch first 1 rows with ties"


BEST_MAX = "select max(g) as goals from (select sum(goals) as g from player_matches_ai where team = 'West Ham United' group by season) s"


@pytest.mark.usefixtures("ham")
@pytest.mark.parametrize("sql", [BEST, BEST.replace("select season", "select season as year"), BEST_MAX])
def test_a_clubs_best_season_says_that_it_has_not_played_in_this_one(ask_sql, sql):  # noqa: F811
    body = ask_sql("West Ham United best season for goals by starters", ("every", sql), headline="West Ham United scored {1.goals} goals")
    assert body["card"]["line"].count(GONE) == 1, ask_sql.problems()


@pytest.mark.usefixtures("ham")
def test_so_does_a_players(ask_sql):  # noqa: F811
    body = ask_sql("Sam Rye best season for games as a starter", ("every", BEST.replace("team = 'West Ham United'", "player = 'Sam Rye'").replace("sum(goals) as goals", "count(*) as goals")), headline="{1.goals} games")
    assert "Sam Rye hasn't played this season." in body["card"]["line"], ask_sql.problems()


JOE = "select sum(goals) as goals from player_matches_ai where player = 'Joe Kay' and team = 'West Ham United' and started{}"


@pytest.mark.usefixtures("ham")
@pytest.mark.parametrize("question, seasons, calls", [("Joe Kay goals as a starter for West Ham United this season", None, 2), ("Joe Kay goals as a starter for West Ham United this campaign", [2026], 2)])
def test_a_players_goals_as_a_starter_for_the_club_this_season_get_its_reply(ask_sql, ask, question, seasons, calls):  # noqa: F811
    body = ask_sql(question, (seasons, JOE.format(THIS)))
    assert (body["message"], body["card"]["chips"], len(ask.ai.sent)) == (GONE, [LAST], calls)


@pytest.mark.usefixtures("ham")
@pytest.mark.parametrize("team, says", [("team", GONE), ("opponent", "Sam Rye hasn't played this season.")])
def test_so_does_a_player_who_has_not_played_either(ask_sql, team, says):  # noqa: F811
    sql = JOE.format(THIS).replace("Joe Kay", "Sam Rye").replace("team =", f"{team} =")
    assert ask_sql(f"Sam Rye goals as a starter {'for' if team == 'team' else 'against'} West Ham United this season", (None, sql))["message"] == says, ask_sql.problems()


@pytest.mark.usefixtures("ham")
@pytest.mark.parametrize("question, sql", [
    ("Joe Kay goals as a starter for West Ham United", JOE.format("")),
    ("Goals as a starter this season by former West Ham United player Joe Kay", "select sum(goals) as goals from player_matches_ai where player = 'Joe Kay' and season = 2026 and started and 'West Ham United' <> team"),
    *[(f"Joe Kay goals as a starter this season {since} West Ham United", "select sum(goals) as goals from player_matches_ai where player = 'Joe Kay' and season = 2026 and started and 'West Ham United' <> team")
      for since in ("since leaving", "after his move from", "for the club that took him from")],
    ("Joe Kay goals as a starter for Manchester United this season, after West Ham United", JOE.format(THIS).replace("team = 'West Ham United'", "team in ('Manchester United', 'West Ham United')")),
])
def test_other_questions_that_name_the_club_are_answered(ask_sql, question, sql):  # noqa: F811
    assert ask_sql(question, (None, sql)).get("headline", "").endswith("2 goals"), ask_sql.problems()


@pytest.mark.parametrize("shown, seasons", [
    ("sum(minutes) / nullif(sum(goals), 0) as rate", "every"), ("sum(minutes) / nullif(sum(goals), 0) as rate", None),
    ("sum(goals) as goals, sum(minutes) as rate", "every"), ("sum(minutes) / count(*) as rate", "every"),
])
def test_minutes_of_this_season_are_never_put_beside_goals_or_games_of_all_five(ask_sql, conn, shown, seasons):  # noqa: F811
    conn.execute("""insert into detailed_stats (match_id, player_id, stats) values ('84', 'x1', '{"minutes": 90}')""")
    sql = f"select {shown} from player_matches_ai where player = 'Ann Bee' and team = 'PSV' and started"
    body = ask_sql("Ann Bee minutes and goals for PSV in games she started", (seasons, sql), (seasons, f"{sql} and season = 2026"), headline="{1.rate} it is")
    assert "headline" in body and "2026" in ask_sql.problems()[0]
    assert body["card"]["line"].startswith("In 2026/27.")
