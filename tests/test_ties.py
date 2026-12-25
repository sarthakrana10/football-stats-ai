"""Who is named, and how many are counted, when several are tied for first."""
import pytest

from app import answer, db
from tests.test_blanks import PSV, play, q
from tests.test_blanks import ask as ask_verified  # noqa: F401
from tests.test_rankings import accepted, ai_schema, ask, headline_rejected  # noqa: F401

IN_A_GAME = "select player, opponent, match_date, goals from player_matches_ai where season = 2026 and competition = '{}' order by goals desc {}"
TOTALS = "select player, sum(goals) as goals from player_matches_ai where season = 2026 and competition = '{}' group by player_id, player order by goals desc {}"
TIES, LIMIT_1, BY_DATE = "fetch first 1 rows with ties", "limit 1", ", match_date desc limit 3"
# How many games with 3 goals each competition has, newest last.
GAMES = {"ita.1": ["Al", "Bo"], "ger.1": ["Al", "Bo", "Al"], "fra.1": ["Al", "Bo", "Cy", "Di"], "esp.1": ["Al", *(f"P{i:02}" for i in range(1, 14)), "Al"]}


def add_ties(conn):
    conn.execute("insert into teams values ('r', 'Reds'), ('b', 'Blues'), ('g', 'Greens')")
    conn.execute("insert into players values ('op', 'Opponent')")
    people = sorted({name for names in GAMES.values() for name in names})
    for name in people:
        conn.execute("insert into players values (%s, %s)", (name.lower(), name))
    for competition, names in GAMES.items():
        for day, name in enumerate(names, 1):
            match = f"{competition}{day}"
            conn.execute("insert into matches select %s, %s, 2026, make_date(2026, 9, %s), 'r', %s, 3, 0", (match, competition, day, "bg"[day % 2]))
            conn.execute("""insert into appearances values (%s, %s, 'r', true, '{"totalGoals": 3}')""", (match, name.lower()))
            conn.execute("""insert into appearances values (%s, 'op', %s, true, '{"totalGoals": 0}')""", (match, "bg"[day % 2]))
    # The more games without a goal, the better known.
    for games, name in enumerate(["P05", "P03", "P11"], 20):
        for i in range(games):
            conn.execute("insert into matches select %s, 'eng.1', 2026, make_date(2026, 8, 1) + %s, 'r', 'b', 0, 0", (f"{name}{i}", i))
            conn.execute("""insert into appearances values (%s, %s, 'r', true, '{"totalGoals": 0}')""", (f"{name}{i}", name.lower()))


@pytest.fixture(scope="module")
def schema():
    with ai_schema(add_ties) as name:
        yield name


def without_al(sql):
    return sql.replace(" where", " where player <> 'Al' and")


@pytest.mark.parametrize("end", [TIES, LIMIT_1, BY_DATE])
def test_a_big_tie_says_how_many_and_names_the_three_most_recent_games(ask, end):  # noqa: F811
    body = accepted(ask, "Most goals in a La Liga game this season", IN_A_GAME.format("esp.1", end), headline="{1.player} scored {1.goals} against {1.opponent}")
    assert body["headline"] == ("15 games are level on 3 goals in La Liga. The three most recent are Al against Greens on 15 Sep 2026, "
                                "P13 against Blues on 14 Sep 2026 and P12 against Greens on 13 Sep 2026.")
    assert len(body["proof"]) == 15 and set(body["proof"][0]) == {"player", "opponent", "match_date", "goals"}
    assert (body["card"]["number"], body["card"]["unit"]) == (3, "goals")


def test_who_counts_the_players_and_not_their_games(ask):  # noqa: F811
    body = accepted(ask, "Who scored the most goals in a La Liga game this season?", IN_A_GAME.format("esp.1", LIMIT_1), headline="{1.player} scored the most goals in a game, with {1.goals}")
    assert body["headline"] == "14 players scored the most goals in a game, with 3. The three most recent are Al, P13 and P12."
    assert len(body["proof"]) == 15


def test_four_games_are_more_than_are_named(ask):  # noqa: F811
    body = accepted(ask, "Most goals in a Ligue 1 game this season", IN_A_GAME.format("fra.1", LIMIT_1), headline="The most goals in a game is {1.goals}")
    assert body["headline"] == ("The most goals in a game is 3. 4 games are level. The three most recent are Di against Blues on 4 Sep 2026, "
                                "Cy against Greens on 3 Sep 2026 and Bo against Blues on 2 Sep 2026.")


def test_the_date_is_found_when_the_query_leaves_it_out(ask):  # noqa: F811
    sql = "select player, goals from player_matches_ai where season = 2026 and competition = 'fra.1' order by goals desc limit 1"
    body = accepted(ask, "Most goals in a Ligue 1 game this season", sql)
    assert body["headline"].endswith("The three most recent are Di on 4 Sep 2026, Cy on 3 Sep 2026 and Bo on 2 Sep 2026.")
    assert set(body["proof"][0]) == {"player", "goals"}


def test_two_games_are_both_named(ask):  # noqa: F811
    assert accepted(ask, "Who scored the most goals in a Serie A game this season?", IN_A_GAME.format("ita.1", LIMIT_1), headline="{1.player} and {2.player} scored {1.goals}")["headline"] in (
        "Al and Bo scored 3", "Bo and Al scored 3")
    headline_rejected(ask, "Who scored the most goals in a Serie A game this season?", IN_A_GAME.format("ita.1", LIMIT_1), headline="{1.player} scored {1.goals}")


def test_two_games_by_one_player_are_both_named(ask):  # noqa: F811
    body = accepted(ask, "Al's most goals in a Bundesliga game this season", IN_A_GAME.format("ger.1", LIMIT_1).replace(" where", " where player = 'Al' and"), headline="{1.player} scored {1.goals}")
    assert body["headline"] == "Al scored 3. It happened in 2 games: against Greens on 3 Sep 2026 and against Greens on 1 Sep 2026."
    body = accepted(ask, "Who scored the most goals in a Bundesliga game this season?", IN_A_GAME.format("ger.1", BY_DATE), headline="Two players share the record with {1.goals}")
    assert body["headline"] == ("Two players share the record with 3. Al and Bo are level. It happened in 3 games: Al against Greens on 3 Sep 2026, "
                                "Bo against Blues on 2 Sep 2026 and Al against Greens on 1 Sep 2026.")


@pytest.mark.parametrize("said, fine", [("Two players share", True), ("Three games share", True), ("The three are tied on", True), ("Three players share", False), ("Four games share", False)])
def test_a_headline_may_say_how_many_are_tied_if_it_is_right(ask, said, fine):  # noqa: F811
    (accepted if fine else headline_rejected)(ask, "Most goals in a Bundesliga game this season", IN_A_GAME.format("ger.1", TIES), headline=said + " the record")


def test_a_wrong_count_of_a_big_tie_is_never_shown(ask):  # noqa: F811
    sql = TOTALS.format("fra.1", TIES)
    assert accepted(ask, "Most goals in Ligue 1", sql, headline="Three players share the record")["headline"].startswith("4 players are level on 3 goals in Ligue 1. The three")
    assert accepted(ask, "Most goals in Ligue 1", sql, headline="Four players share the record")["headline"].startswith("Four players share the record. The three")


@pytest.mark.parametrize("end", [TIES, LIMIT_1, ", player limit 5"])
def test_totals_name_the_three_best_known(ask, end):  # noqa: F811
    body = accepted(ask, "Most goals in La Liga", without_al(TOTALS.format("esp.1", end)), headline="{1.player} leads La Liga with {1.goals} goals")
    assert body["headline"] == "13 players lead La Liga with 3 goals. The three best known are P11, P03 and P05."
    assert len(body["proof"]) == 13


def test_two_and_three_totals_are_all_named(ask):  # noqa: F811
    three = TOTALS.format("fra.1", LIMIT_1).replace(" where", " where player <> 'Al' and")
    accepted(ask, "Most goals in Ligue 1", three, headline="{1.player}, {2.player} and {3.player} lead with {1.goals}")
    headline_rejected(ask, "Most goals in Ligue 1", three, headline="{1.player} and {2.player} lead with {1.goals}")
    two = TOTALS.format("ita.1", LIMIT_1)
    assert accepted(ask, "Most goals in Serie A", two, headline="The top scorers have {1.goals}")["headline"].startswith("The top scorers have 3. ")


def test_the_most_in_a_subquery_is_a_tie_too(ask):  # noqa: F811
    sql = ("select player, opponent, match_date, goals from player_matches_ai where season = 2026 and competition = 'fra.1' "
           "and goals = (select max(goals) from player_matches_ai where competition = 'fra.1')")
    assert accepted(ask, "Most goals in a Ligue 1 game this season", sql)["headline"].startswith("Done. 4 games are level. The three most recent are Di against")


def test_games_from_a_distinct_query_without_a_date_are_named_too(ask):  # noqa: F811
    sql = ("select distinct match_id, team, opponent, goals_for, goals_against, goals_for - goals_against as margin from player_matches_ai "
           "where season = 2026 and competition = 'fra.1' and team = 'Reds' order by margin desc limit 1")
    body = accepted(ask, "Reds' biggest win in Ligue 1 this season", sql, headline="{1.team} won by {1.margin}")
    assert body["headline"] == ("Reds won by 3. 4 games are level. The three most recent are against Blues on 4 Sep 2026, "
                                "against Greens on 3 Sep 2026 and against Blues on 2 Sep 2026.")
    assert len(body["proof"]) == 4 and "its_date" not in body["proof"][0]


def test_a_match_with_a_row_for_each_club_counts_once(ask):  # noqa: F811
    sql = ("select distinct match_id, team, opponent, match_date, goals_for + goals_against as total from player_matches_ai "
           "where season = 2026 and competition = 'fra.1' order by total desc limit 1")
    body = accepted(ask, "Highest-scoring match in Ligue 1 this season", sql, headline="It had {1.total} goals")
    assert body["headline"].startswith("It had 3 goals. 4 games are level. The three most recent are ")
    assert [f"on {day} Sep 2026" in body["headline"] for day in (4, 3, 2, 1)] == [True, True, True, False]


def test_competitions_that_are_level_are_all_named(ask):  # noqa: F811
    sql = "select competition, sum(goals) as goals from player_matches_ai where season = 2026 and player = 'Al' and competition in ('ita.1', 'fra.1') group by competition order by goals desc limit 1"
    body = accepted(ask, "Which competition has Al the most goals in this season?", sql, headline="{1.competition} and {2.competition}, with {1.goals}")
    assert sorted(body["headline"].removesuffix(", with 3").split(" and ")) == ["Ligue 1", "Serie A"]


def test_a_ranking_without_a_limit_is_still_a_tie(ask):  # noqa: F811
    body = accepted(ask, "Ligue 1 scoring this season", TOTALS.format("fra.1", ""), headline="{1.player} leads Ligue 1 with {1.goals} goals")
    assert body["headline"].startswith("4 players lead Ligue 1 with 3 goals. The three best known are ")


# Verified queries

@pytest.fixture
def league(ask_verified, conn):  # noqa: F811
    def add(n, goals=1):
        for i in range(n):
            other = (f"9{i}", f"Club {i:02}")
            play(conn, 200 + i, 2026, i + 1, PSV, other, (goals, 0), [(f"z{i}", f"Player {i:02}", PSV, goals, 0)], "fra.1")
        # The last one is the best known.
        play(conn, 299, 2026, 28, PSV, (f"9{n - 1}", f"Club {n - 1:02}"), (0, 0), [(f"z{n - 1}", f"Player {n - 1:02}", PSV, 0, 9)], "ita.1")
        db.refresh_ai_views(conn)
        answer.names.index = None
        return ask_verified
    yield add
    answer.names.index = None


TOP = q("top_players", stat="goals", competition="fra.1", limit=1)


@pytest.mark.parametrize("n, who", [
    (2, "Player 00 and Player 01 lead"), (3, "Player 00, Player 01 and Player 02 lead"),
    (4, "4 players, including Player 03, Player 00 and Player 01, lead"), (15, "15 players, including Player 14, Player 00 and Player 01, lead"),
])
def test_a_leaderboard_names_up_to_three(league, n, who):
    body = league(n)(TOP, "Top scorer in Ligue 1")
    assert body["card"]["say"] == f"{who} Ligue 1 with 1 goal this season."
    assert len(body["proof"]) == n


@pytest.mark.parametrize("n, which", [
    (3, "PSV 5-0 Club 02, PSV 5-0 Club 01 and PSV 5-0 Club 00"),
    (4, "4 matches. The three most recent are PSV 5-0 Club 03, PSV 5-0 Club 02 and PSV 5-0 Club 01"),
    (15, "15 matches. The three most recent are PSV 5-0 Club 14, PSV 5-0 Club 13 and PSV 5-0 Club 12"),
])
def test_the_biggest_results_name_up_to_three(league, n, which):
    body = league(n, 5)(q("biggest_results", team="PSV", stat="wins", competition="fra.1", limit=1), "PSV's biggest win in Ligue 1 this season")
    assert body["headline"] == f"PSV's biggest win this season in Ligue 1: {which}"
    assert len(body["proof"]) == n


def test_the_opponents_of_a_player_name_up_to_three(ask_verified, conn):  # noqa: F811
    for i in range(4):
        play(conn, 200 + i, 2026, i + 1, PSV, (f"9{i}", f"Club {i:02}"), (4, 0), [("x1", "Ann Bee", PSV, 4, 0)], "fra.1")
    body = ask_verified(q("favourite_opponents", player="Ann Bee", stat="goals", competition="fra.1"), "Who does Ann Bee score against most in Ligue 1?")
    assert ": 4, against 4 clubs, including Club 0" in body["card"]["say"] and body["card"]["say"].endswith(".") and ",." not in body["card"]["say"]


def test_a_run_as_long_as_many_others_gives_three(ask_verified, conn):  # noqa: F811
    for i in range(8):
        play(conn, 200 + i, 2026, i + 1, PSV, ("91", "Club"), (0, 1) if i % 2 else (1, 0), [("x1", "Ann Bee", PSV, 0, 0)], "fra.1")
    body = ask_verified(q("team_streak", team="PSV", stat="wins", competition="fra.1"), "PSV's longest winning run this season in Ligue 1")
    assert body["card"]["line"] == "On 7 Nov 2026. It is the latest of 4 runs this long. The two before it were on 5 Nov 2026 and on 3 Nov 2026."
    assert len(body["proof"]) == 4


def test_a_players_best_seasons_are_all_named(ask_verified, conn):  # noqa: F811
    for season in range(2023, 2027):
        play(conn, 200 + season, season, 1, PSV, ("91", "Club"), (4, 0), [("z1", "Zed Poe", PSV, 4, 0)], "fra.1")
    body = ask_verified(q("player_by_season", player="Zed Poe", stat="goals", season="every"), "Zed Poe goals each season")
    assert body["card"]["say"] == "Zed Poe's most goals in a season: 4, in 4 seasons, most recently 2026/27, 2025/26 and 2024/25."
