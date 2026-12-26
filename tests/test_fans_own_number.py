"""A number the fan typed, repeated in the sentence: allowed as a group or as what the query asks for, and never as a total."""
import pytest

from tests.test_rankings import accepted, ask, headline_rejected, schema  # noqa: F401

LEAGUE = "competition = 'eng.1' and season = 2026"
IN_A_GAME = f"select player, opponent, goals from player_matches_ai where {LEAGUE} and goals {{}}"
TOTAL = "select player, sum(goals) as goals from player_matches_ai where season = 2026 {} group by player_id, player"
GAMES = f"select count(*) as n from player_matches_ai where player = 'Star' and {LEAGUE} and goals = {{}}"

STAR = f"select player, goals from player_seasons_ai where player = 'Star' and {LEAGUE}"
IN_A_SEASON = "select player, season, goals from player_seasons_ai where player = 'Star' and competition = 'eng.1' and goals = 9"
ALL_TIME = "select player, sum(goals) as goals from player_matches_ai where player = 'Star' group by player_id, player having sum(goals) = 15"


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
    ("Star goals against the big six this season", "{1.player} has a big six goals"),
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
    ("Has Star scored 9 goals in the Premier League this season?", f"{STAR} and goals = 9", "Yes, {1.player} has scored 9 goals", "Yes, Star has scored 9 goals"),
    ("Has Star scored 9 this season?", f"{STAR} and goals = 9", "Yes, {1.player} has scored 9 Premier League goals this season.", "Yes, Star has scored 9 Premier League goals this season."),
    ("Has Star scored 9 Premier League goals in a season?", IN_A_SEASON, "Yes, {1.player} scored nine goals in {1.season}", "Yes, since 2022/23, Star scored nine goals in 2026/27"),
    ("Has Star scored 15 goals in the last five seasons?", ALL_TIME, "Yes, {1.player} has 15 goals in the last five seasons", "Yes, Star has 15 goals in the last five seasons"),
    ("Has Star played 12 games this season?", TOTAL.format("and player = 'Star'") + " having count(*) = 12", "Yes, {1.player} has played 12 games this season", "Yes, Star has played 12 games this season"),
    ("Has Star scored 9 in a Premier League game this season?", IN_A_GAME.format("= 9"), "Yes, {1.player} scored 9 against {1.opponent} this season", "Yes, Star scored 9 against Blues this season"),
    ("How many players have 5 goals in the Premier League this season?", f"select count(*) as n from player_seasons_ai where {LEAGUE} and goals = 5", "{1.n} players have 5 goals", "2 players have 5 goals"),
])
def test_what_the_query_asks_for_may_be_said(ask, question, sql, headline, shown):  # noqa: F811
    assert accepted(ask, question, sql, headline=headline)["headline"] == shown


HAS_20 = "Has Star scored 20 goals in the Premier League this season?"
YES_20 = "Yes, {1.player} has scored 20 goals"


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
     "{1.team} had {1.n} games with 1 goal", "Reds had 10 games with 1 goal"),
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


NINE, IN_GAME, FIVE = "Has Star scored 9 goals this season?", "Has Star scored 9 in a Premier League game this season?", "Has Star scored 9 Premier League goals in the last five seasons?"
HAS_9, IN_A_GAME_9 = "Yes, {1.player} has 9 goals this season", IN_A_GAME.format("= 9")
BY = "select player, sum(goals) as goals from player_matches_ai where player = 'Star' and {} group by player_id, player{} having sum(goals) = {}"


@pytest.mark.parametrize("question, sql, headline", [
    # A season's goals are not those of five, nor one competition's those of all.
    (FIVE, IN_A_SEASON, "Yes, {1.player} has 9 goals in the last five seasons"),
    (FIVE, IN_A_SEASON, "Yes, {1.player} has 9 goals"),
    (FIVE, BY.replace("player,", "player, season,", 1).format("competition = 'eng.1'", ", season", 9), "Yes, {1.player} has 9 goals in the last five seasons"),
    ("Has Star scored 9 goals in a season?", IN_A_SEASON, "Yes, {1.player} has scored 9 goals in a season"),
    (NINE, BY.format("season = 2026", ", competition", 9), HAS_9),
    (NINE, BY.format(LEAGUE, "", 9), HAS_9),
    ("Has Star scored 11 goals this season?", BY.format("season = 2026", ", team", 11), "Yes, {1.player} has 11 goals this season"),
    (NINE, BY.format("season = 2026 and competition like 'eng%'", "", 9), HAS_9),
    # Some of his games.
    (NINE, BY.format("season = 2026 and opponent = 'Blues'", "", 9), HAS_9),
    (NINE, BY.format("season = 2026 and at_home and shots > 9", "", 9), HAS_9),
    (NINE, "select player, sum(goals) as goals from (select * from player_matches_ai where player = 'Star' and season = 2026 order by goals desc limit 1) m group by player_id, player having sum(goals) = 9", HAS_9),
    ("Has Star scored 11 goals this season?", BY.format("season = 2026", "", 11), "Yes, {1.player} has 11 goals this season against Blues"),
    ("Has Star scored 11 goals this season?", BY.format("season = 2026", "", 11), "Yes, {1.player} scored 11 goals in a game"),
    ("Has Star scored 11 goals this season?", BY.format("season = 2026", "", 11), "Against Blues, {1.player} has 11 goals"),
    ("Has Star scored 11 goals this season?", BY.format("season = 2026", "", 11), "Yes, {1.player} has 11 Premier League goals"),
    ("Has Star scored in 1 game this season?", "select player from player_matches_ai where player = 'Star' and season = 2026 and goals > 8 group by player_id, player having count(*) = 1", "{1.player} has played 1 game this season"),
    # What he did in one game, said of more or of none.
    (NINE, "select player, opponent, goals from player_matches_ai where player = 'Star' and season = 2026 and goals = 9", HAS_9 + ", after scoring against {1.opponent}"),
    (NINE, "select player, opponent, goals from player_matches_ai where player = 'Star' and season = 2026 and goals = 9", "Yes, {1.player} has 9 goals against {1.opponent}"),
    (IN_GAME, IN_A_GAME_9, "{1.player} has 9 goals in every game this season"),
    (IN_GAME, IN_A_GAME_9, "{1.player} has never scored 9 goals in a game"),
    (IN_GAME, IN_A_GAME_9, "{1.player} hasn’t scored 9 goals in a game"),
    (IN_GAME, IN_A_GAME_9, "{1.player} fell just short of 9 goals against {1.opponent}"),
    (IN_GAME, IN_A_GAME_9, "{1.player} scored 9 goals in a game twice"),
    ("How many games has Star had 0 goals in this season?", GAMES.format(0), "Star has 0 goals in {1.n} games this season"),
    ("Has Star scored 9 in a Premier League game this season?", GAMES.format(9), "Star scored 9 in {1.n} games"),
    (IN_GAME, IN_A_GAME_9.replace("goals from", "goals, 3 as n from"), "{1.player} scored 9 goals against {1.opponent} in {1.n} games"),
    # An opponent or a month may be several games.
    (IN_GAME, BY.format(LEAGUE, ", opponent", 9).replace("player,", "player, opponent,", 1), "{1.player} scored 9 goals in a game against {1.opponent}"),
    (IN_GAME, BY.format(LEAGUE, ", extract(month from match_date)", 9), "{1.player} scored 9 goals in a game"),
])
def test_one_part_is_not_said_to_be_the_whole(ask, question, sql, headline):  # noqa: F811
    headline_rejected(ask, question, sql, headline=headline)


@pytest.mark.parametrize("having", [">= 11", "= 11"])
def test_a_column_without_a_name_does_not_break_it(ask, having):  # noqa: F811
    sql = f"select player, sum(goals) from player_matches_ai where player = 'Star' and season = 2026 group by player_id, player having sum(goals) {having}"
    assert ask("Has Star scored 11 goals this season?", sql, headline="Yes, {1.player} has scored {1.sum} goals")["headline"] == "Yes, Star has scored 11 goals"
