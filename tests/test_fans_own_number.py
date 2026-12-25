"""A number the fan typed, repeated in the sentence: allowed as a group or as what the query asks for, and never as a total."""
import pytest

from tests.test_rankings import accepted, ask, headline_rejected, schema  # noqa: F401

LEAGUE = "competition = 'eng.1' and season = 2026"
IN_A_GAME = f"select player, opponent, goals from player_matches_ai where {LEAGUE} and goals {{}}"
TOTAL = "select player, sum(goals) as goals from player_matches_ai where season = 2026 {} group by player_id, player"
GAMES = f"select count(*) as n from player_matches_ai where player = 'Star' and {LEAGUE} and goals = {{}}"


@pytest.mark.parametrize("question, said", [
    ("Star goals against the big six this season", "against the big six"),
    ("Star goals against the big 6 this season", "against the big six"),
    ("Star goals against big-six sides this season", "in Big 6 games"),
    ("Star goals against the bottom four this season", "against the bottom 4"),
    ("Star goals against the promoted three this season", "against the promoted three"),
])
def test_a_group_may_be_named_as_the_fan_did(ask, question, said):  # noqa: F811
    assert accepted(ask, question, TOTAL.format("and player = 'Star'"), headline="{1.player} has {1.goals} goals " + said)["headline"] == f"Star has 11 goals {said}"


@pytest.mark.parametrize("question, headline", [
    ("Star goals against the big six this season", "{1.player} has six goals"),
    ("Star goals against the big six this season", "{1.player} scored against the bottom six"),
    ("Star goals against teams outside the top half this season", "{1.player} scored against the bottom three"),
    ("Did Star finish bottom three times?", "{1.player} finished bottom three times"),
    ("Has Star scored 20 goals this season?", "Yes, {1.player} has scored 20 goals this season"),
    ("Has Star scored twenty this season?", "Yes, {1.player} scored 20"),
])
def test_the_fans_number_is_not_a_total(ask, question, headline):  # noqa: F811
    headline_rejected(ask, question, TOTAL.format("and player = 'Star'"), headline=headline)


@pytest.mark.parametrize("question, sql, headline, shown", [
    ("Has anyone scored 9 in a Premier League game this season?", IN_A_GAME.format("= 9"), "Yes, {1.player} scored nine in a game against {1.opponent}", "Yes, Star scored nine in a game against Blues"),
    ("Has anyone scored nine in a Premier League game this season?", IN_A_GAME.format("= 9"), "{1.player} scored 9 Premier League goals in a game", "Star scored 9 Premier League goals in a game"),
    # At least 9 was asked for, and the rows show it was 9.
    ("Has anyone scored 9 in a Premier League game this season?", IN_A_GAME.format(">= 9"), "Yes, {1.player} scored 9 against {1.opponent}", "Yes, Star scored 9 against Blues"),
    ("How many times has Star scored 9 in a Premier League game this season?", GAMES.format(9), "{1.n} game with 9 goals", "1 game with 9 goals"),
    ("Who has 11 goals this season?", TOTAL.format("") + " having sum(goals) = 11", "{1.player} has 11 goals this season", "Star has 11 goals this season"),
    ("Who has 11 goals this season?", f"with t as ({TOTAL.format('')}) select player from t where goals = 11", "{1.player} has eleven goals", "Star has eleven goals"),
    ("How many players have 5 goals in the Premier League this season?", f"select count(*) as n from player_seasons_ai where {LEAGUE} and goals = 5", "{1.n} players have 5 goals", "2 players have 5 goals"),
])
def test_what_the_query_asks_for_may_be_said(ask, question, sql, headline, shown):  # noqa: F811
    assert accepted(ask, question, sql, headline=headline)["headline"] == shown


HAS_20 = "Has Star scored 20 goals in the Premier League this season?"
YES_20 = "Yes, {1.player} has scored 20 goals"
STAR = f"select player, goals from player_seasons_ai where player = 'Star' and {LEAGUE}"


@pytest.mark.parametrize("condition", ["goals < 20", "goals <= 20", "goals <> 20", "(goals = 20 or goals = 9)", "not goals = 20", "goals in (9, 20)", "20 > goals"])
def test_a_condition_that_lets_in_other_numbers_does_not_allow_it(ask, condition):  # noqa: F811
    headline_rejected(ask, HAS_20, f"{STAR} and {condition}", headline=YES_20)


@pytest.mark.parametrize("question, sql, headline", [
    # At least 5, and it was 9.
    ("Has Star scored 5 goals in the Premier League this season?", f"{STAR} and goals >= 5", "Yes, {1.player} has scored 5 goals"),
    # In a subquery, a CTE or a join that doesn't limit the rows.
    (HAS_20, f"{STAR} and not exists (select 1 from player_seasons_ai where goals = 20)", YES_20),
    (HAS_20, f"with t as (select player_id from player_seasons_ai where goals = 20) {STAR}", YES_20),
    (HAS_20, f"with t as (select player_id as id from player_seasons_ai where goals = 20) select player, goals from player_seasons_ai left join t on id = player_id where player = 'Star' and {LEAGUE}", YES_20),
    # The players with a game of 9 goals, and then the total.
    ("Has Star scored 9 goals this season?", TOTAL.format("and player_id in (select player_id from player_matches_ai where goals = 9)"), "Yes, {1.player} has scored 9 goals"),
    # Counts nothing, and still gives a row.
    ("Has Star scored 20 in a Premier League game this season?", GAMES.format(20), "Yes, Star scored 20 goals in a game"),
    # Only counted in one column.
    (HAS_20, f"select player, sum(goals) as goals, count(*) filter (where goals = 20) as n from player_seasons_ai where player = 'Star' and {LEAGUE} group by player_id, player", YES_20),
    # One game, or one competition, is not his season.
    ("Has Star scored 9 goals this season?", "select player, goals from player_matches_ai where player = 'Star' and season = 2026 and goals = 9", "Yes, {1.player} has 9 goals this season"),
    ("Has Star scored 9 goals this season?", "select player, goals from player_seasons_ai where player = 'Star' and season = 2026 and goals = 9", "Yes, {1.player} has 9 goals this season"),
    # Another stat, or the number is for something else.
    ("Has Star had 10 shots and scored 10 goals this season?", "select player, sum(goals) as goals from player_matches_ai where season = 2026 and player = 'Star' group by player_id, player having count(*) = 12", "{1.player} has 12 goals"),
    ("Has Star scored 30 goals in the Premier League this season?", f"{STAR} and shots = 30", "Yes, {1.player} has scored 30 goals"),
    ("Has Star scored 1 goal in a Premier League game this season?", f"select player, opponent from player_matches_ai where player = 'Star' and {LEAGUE} and goals_for = 1", "Yes, {1.player} scored 1 goal against {1.opponent}"),
    # What the number is said to be.
    ("Has anyone scored 9 in a Premier League game this season?", IN_A_GAME.format("= 9"), "{1.player} scored more than 9 goals against {1.opponent}"),
    ("Has anyone scored 9 in a Premier League game this season?", IN_A_GAME.format("= 9"), "{1.player} averages 9 goals a game"),
    ("Has anyone scored 9 in a Premier League game this season?", IN_A_GAME.format("= 9"), "{1.player} scored {1.goals}9 goals against {1.opponent}"),
    # Not typed by the fan.
    ("Most goals in a Premier League game this season", IN_A_GAME.format("= 9"), "{1.player} scored 9 against {1.opponent}"),
])
def test_a_number_the_query_does_not_prove_is_refused(ask, question, sql, headline):  # noqa: F811
    headline_rejected(ask, question, sql, headline=headline)


@pytest.mark.parametrize("question, sql, headline, shown", [
    ("Which teams have won a Premier League game with 1 goal this season?", f"select team, count(*) as n from (select distinct match_id, team, goals_for from player_matches_ai where {LEAGUE}) m where goals_for = 1 group by team",
     "{1.team} scored 1 in {1.n} games", "Reds scored 1 in 10 games"),
    ("Who had 30 shots in a Premier League game this season?", f"select player, opponent from player_matches_ai where {LEAGUE} and shots = 30", "{1.player} had thirty shots against {1.opponent}", "Star had thirty shots against Blues"),
    ("Who has 10 games in the Premier League this season?", f"select player, apps from player_seasons_ai where {LEAGUE} and apps = 10 and player = 'Star'", "{1.player} has played 10 games", "Star has played 10 games"),
])
def test_other_stats_the_query_asks_for_may_be_said(ask, question, sql, headline, shown):  # noqa: F811
    assert accepted(ask, question, sql, headline=headline)["headline"] == shown


@pytest.mark.parametrize("headline", ["{1.team} scored 1 goal against {1.opponent}", "{1.team} conceded 2 against {1.opponent}"])
def test_goals_against_are_only_said_to_be_conceded(ask, headline):  # noqa: F811
    sql = f"select distinct match_id, team, opponent from player_matches_ai where {LEAGUE} and team = 'Blues' and goals_against = 1"
    headline_rejected(ask, "Have Blues let in 1 goal in a Premier League game this season?", sql, headline=headline)
    accepted(ask, "Have Blues let in 1 goal in a Premier League game this season?", f"{sql} fetch first 1 rows only", headline="{1.team} conceded one goal against {1.opponent}")
