"""Players who are level within one game, on the small league of test_blanks."""
import pytest

from tests.test_blanks import PSV, UTD, ask, ask_sql, play  # noqa: F401


@pytest.fixture
def one_game(ask, conn):  # noqa: F811
    """Five players scored one each in PSV's biggest win."""
    play(conn, 40, 2026, 25, PSV, UTD, (5, 0), [(f"p{i}", f"Pal {c}ox", PSV, 1, 0) for i, c in enumerate("ABCDE")])
    # The more games without a goal, the better known.
    for games, i in enumerate((4, 1, 3), 3):
        for n in range(games):
            play(conn, 400 + 10 * i + n, 2025, 14 + n, PSV, UTD, (0, 0), [(f"p{i}", f"Pal {'ABCDE'[i]}ox", PSV, 0, 0)])


ONE_GAME = "select player, goals from player_matches_ai where team = 'PSV' and match_id = '840' and goals > 0 order by goals desc"


@pytest.mark.parametrize("sql", [
    ONE_GAME + " fetch first 1 rows with ties", ONE_GAME.replace("player,", "player, match_date,") + " limit 1", ONE_GAME.replace("player,", "player, opponent,") + " limit 1",
])
def test_players_tied_in_one_game_are_the_best_known(ask_sql, one_game, sql):  # noqa: F811
    body = ask_sql("Who scored the most goals in PSV's last match?", (None, sql), headline="{1.player} scored the most, with {1.goals} goal")
    assert body["headline"] == "5 players scored the most, with 1 goal. The three best known are Pal Dox, Pal Box and Pal Eox."


@pytest.mark.parametrize("match", ["match_id = '840'", "match_id = (select match_id from player_matches_ai where team = 'PSV' order by goals_for - goals_against desc limit 1)"])
def test_a_list_that_names_everyone_is_not_cut_to_three(ask_sql, one_game, match):  # noqa: F811
    everyone = "{1.player}, {2.player}, {3.player}, {4.player} and {5.player} scored"
    body = ask_sql("Who scored in PSV's biggest win?", (None, ONE_GAME.replace("match_id = '840'", match)), headline=everyone)
    assert sorted(body["headline"].removesuffix(" scored").replace(" and ", ", ").split(", ")) == [f"Pal {c}ox" for c in "ABCDE"]
    # One of the five would read as the only one.
    body = ask_sql("Who scored in PSV's biggest win?", (None, ONE_GAME), headline="{1.player} scored")
    assert body["headline"] == "5 players scored. The three best known are Pal Dox, Pal Box and Pal Eox."
