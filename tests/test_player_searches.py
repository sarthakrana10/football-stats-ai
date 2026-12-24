"""A player season by season, rates, big games and favourite opponents, on the small league of test_blanks."""
import pytest

from app import db
from app.verified import library
from tests.test_blanks import ask, computed, q  # noqa: F401

SEASONS = q("player_by_season", player="Ann Bee", stat="goals", season="every")
RATE = q("rate_ranking", stat="goals_per90", competition="esp.1", limit=10)
BIG = q("big_games", player="Ann Bee", stat="goals", at_least=1)
FAVOURITE = q("favourite_opponents", player="Ann Bee", stat="goals")


def played(conn, match, **minutes_and_shots):
    db.save_detailed(conn, match, {pid: {"minutes": m, "totalShots": shots} for pid, (m, shots) in minutes_and_shots.items()})


@pytest.fixture
def rates(ask, conn):  # noqa: F811
    """In La Liga Ann scores 2 in 180 minutes with 5 shots. Cy plays 20 of 90."""
    played(conn, "86", x1=(90, 4), x2=(20, 1))
    played(conn, "87", x1=(90, 1))
    db.refresh_ai_views(conn)


def test_the_library_has_seventeen_searches():
    assert len(library.DEFINITIONS) == 17


# Season by season

def test_a_player_gets_one_row_for_each_covered_season(ask):  # noqa: F811
    body = ask(SEASONS, "Ann Bee goals each season")
    assert [(r["season"], r["games"], r["goals"]) for r in body["proof"]] == [("2022/23", "n/a", "n/a"), ("2023/24", "n/a", "n/a"), ("2024/25", 1, 4), ("2025/26", 2, 3), ("2026/27", 4, 4)]
    assert body["headline"] == "Ann Bee (PSV): goals in the last five seasons: 2022/23 n/a, 2023/24 n/a, 2024/25 4, 2025/26 3, 2026/27 4"
    assert body["card"]["say"] == "Ann Bee's most goals in a season: 4, in 2024/25 and 2026/27."
    assert [g["value"] for g in body["card"]["strip"]] == ["–", "–", 4, 3, 4]


def test_goals_and_assists_stay_two_counts_in_each_season(ask):  # noqa: F811
    body = ask({**SEASONS, "stat": None, "competition": "eng.1"}, "Ann Bee season by season in the Premier League")
    assert [(r["goals"], r["assists"]) for r in body["proof"]][2:] == [(4, 0), (2, 0), (2, 1)]
    assert body["headline"].endswith("2024/25 4 and 0, 2025/26 2 and 0, 2026/27 2 and 1")
    assert body["card"]["say"] == "Ann Bee's most goals and assists in a season in the Premier League: 4, in 2024/25."
    assert "Stat: goals and assists" in body["assumptions"]


def test_detailed_stats_are_not_available_before_they_start(ask, rates):  # noqa: F811
    body = ask({**SEASONS, "stat": "shots"}, "Ann Bee shots each season")
    assert [(r["shots"], r["games counted"]) for r in body["proof"]] == [("n/a", "n/a"), ("n/a", "n/a"), ("n/a", 0), ("n/a", 0), (5, 2)]
    assert body["headline"].endswith("2024/25 n/a, 2025/26 n/a, 2026/27 5 from 2 of 4 games")
    assert body["card"]["strip"][-1]["note"] == "2 of 4 games"
    assert body["coverage_note"] == "The data has shots from 2026/27 on, so this has none for earlier seasons."
    assert ask({**SEASONS, "stat": "xg"}, "Ann Bee xG each season")["message"] == "Ann Bee's xG isn't available in the last five seasons."


def test_a_season_without_an_appearance_is_not_available_and_not_zero(ask):  # noqa: F811
    body = ask({**SEASONS, "player": "Cy Dee", "stat": "assists"}, "Cy Dee assists each season")
    assert body["headline"] == "Cy Dee (Ajax): assists in the last five seasons: 2022/23 n/a, 2023/24 n/a, 2024/25 3, 2025/26 0, 2026/27 2"
    assert body["summary"] == "Played in 2024/25, 2025/26 and 2026/27."
    assert [(g["value"], g["note"], g["hit"]) for g in body["card"]["strip"]] == [("–", "not available", False), ("–", "not available", False), (3, "1 game", True), (0, "1 game", False), (2, "3 games", False)]
    assert (body["card"]["tab"], body["card"]["chips"]) == ("Dee, by season", ["And goals?", "Cy Dee last 5 games"])
    assert ask({**SEASONS, "competition": "ita.1"}, "Ann Bee goals each season in Serie A")["message"] == "Ann Bee has no appearances in the last five seasons in Serie A."


# Rates

def test_a_rate_ranks_only_qualified_players_and_states_the_cutoff(ask, rates):  # noqa: F811
    body = ask(RATE, "Best goals per 90 in La Liga")
    assert [(r["rank"], r["player"], r["goals"], r["minutes"], r["goals per 90"]) for r in body["proof"]] == [(1, "Ann Bee", 2, 180, 1)]
    assert body["headline"] == "Best goals per 90 this season in La Liga: Ann Bee with 1"
    assert body["card"]["say"] == "Ann Bee has the best goals per 90 this season in La Liga, with 1."
    assert body["card"]["line"] == body["cutoff_note"] == "Only players with at least 30 minutes for each match their club has played in the competition."
    assert body["names"]["Ann Bee"] == "x1"


def test_a_player_tied_at_the_cut_off_is_included(ask, rates, conn):  # noqa: F811
    played(conn, "86", x1=(90, 4), x2=(45, 1))
    conn.execute("update appearances set stats = '{\"goalAssists\": 1}' where match_id = '86' and player_id = 'x2'")
    conn.execute("update appearances set stats = '{\"goalAssists\": 2}' where match_id in ('86', '87') and player_id = 'x1'")
    db.refresh_ai_views(conn)
    body = ask({**RATE, "stat": "assists_per90", "limit": 1}, "Best assists per 90 in La Liga")
    assert [(r["rank"], r["player"], r["assists per 90"]) for r in body["proof"]] == [(1, "Ann Bee", 2), (1, "Cy Dee", 2)]
    assert body["headline"] == "Best assists per 90 this season in La Liga: Ann Bee and Cy Dee with 2"
    assert body["summary"] == "Ann Bee and Cy Dee: 2 assists per 90."
    assert body["card"]["say"] == "Ann Bee and Cy Dee have the best assists per 90 this season in La Liga, with 2."


def test_a_button_about_the_best_player_carries_his_id(ask, rates, conn):  # noqa: F811
    conn.execute("update players set name = 'Ann Bee' where id = 'x2'")
    db.refresh_ai_views(conn)
    body = ask(RATE, "Best goals per 90 in La Liga")
    assert body["card"]["chips"] == ["Ann Bee last 5 games"] and body["names"]["Ann Bee"] == "x1"


def test_an_everyday_word_is_a_rate(ask, rates):  # noqa: F811
    body = ask({**RATE, "stat": "goals_per_shot"}, "Best finisher in La Liga")
    assert (body["proof"][0]["goals per shot"], body["proof"][0]["shots"]) == (0.4, 5)
    assert "Best finisher = goals per shot" in body["assumptions"]
    ask(RATE, "Best finisher in La Liga")
    assert computed(ask)


def test_a_percentage_is_shown_as_one(ask, conn):  # noqa: F811
    db.save_detailed(conn, "86", {"x1": {"minutes": 90, "totalPasses": 40, "accuratePasses": 30}})
    db.refresh_ai_views(conn)
    card = ask({**RATE, "stat": "pass_completion_pct"}, "Best passer in La Liga")["card"]
    assert (card["number"], card["unit"], card["say"]) == (75, "% pass completion", "Ann Bee has the best pass completion this season in La Liga, with 75%.")


def test_a_rate_in_an_earlier_season_is_not_available(ask, rates):  # noqa: F811
    assert ask({**RATE, "season": "last"}, "Best goals per 90 in La Liga last season")["message"] == "The data has goals per 90 from 2026/27 on, so this has none for earlier seasons."


@pytest.mark.parametrize("request_, question", [
    ({**RATE, "competition": None}, "Best goals per 90"), ({**RATE, "team": "Ajax"}, "Best goals per 90 at Ajax"), (RATE, "Worst goals per 90 in La Liga"),
    ({**RATE, "season": "every"}, "Best goals per 90 in La Liga ever"), (RATE, "Best goals per 90 in La Liga with at least 500 minutes"), (RATE, "Best goals per 90 among La Liga defenders"), ({**RATE, "stat": "goals"}, "Best goals per 90 in La Liga"),
])
def test_a_rate_the_search_cannot_rank_gets_a_computed_answer(ask, request_, question):  # noqa: F811
    ask(request_, question)
    assert computed(ask)


# Big games

def test_a_hat_trick_is_three_or_more_goals(ask):  # noqa: F811
    body = ask({**BIG, "at_least": 3, "season": "every"}, "How many hat-tricks has Ann Bee scored ever?")
    assert body["headline"] == "Ann Bee (PSV): 1 hat-trick in 7 games in the last five seasons"
    assert [(r["season"], r["goals"], r["opponent"]) for r in body["proof"]] == [("2024/25", 4, "Manchester United (H)")]
    assert (body["card"]["number"], body["card"]["unit"], body["card"]["say"]) == (1, "hat-trick", "Ann Bee has 1 hat-trick in 7 games in the last five seasons.")
    assert body["proof"][0]["url"].endswith("/gameId/81")


def test_no_big_games_is_none_and_not_an_error(ask):  # noqa: F811
    body = ask({**BIG, "at_least": 3}, "How many hat-tricks has Ann Bee scored this season?")
    assert (body["card"]["number"], body["card"]["say"], body["proof"]) == (0, "Ann Bee has no hat-tricks in 4 games this season.", [])
    assert (body["headline"], body["summary"]) == ("Ann Bee (PSV): 0 hat-tricks in 4 games this season", None)
    assert (body["card"]["tab"], body["card"]["unit"]) == ("Bee hat-tricks", "hat-tricks")


def test_games_with_a_stat_are_counted(ask):  # noqa: F811
    body = ask(BIG, "In how many games has Ann Bee scored?")
    assert body["headline"] == "Ann Bee (PSV): 3 games with 1 or more goals in 4 games this season"
    assert [g["value"] for g in body["card"]["strip"]] == [2, 1, 1]
    assert body["summary"] == "Latest: against Manchester United (A) on 2026-11-12."
    assert (body["card"]["tab"], body["card"]["number"], body["card"]["unit"]) == ("Bee big games", 3, "games")
    assert body["card"]["say"] == "Ann Bee has 3 games with 1 or more goals in 4 games this season."
    assert body["read_as"] == "Big games: Ann Bee (PSV), goals, 1 or more in a game, all competitions, 2026/27"
    both = ask({**BIG, "stat": "goals_and_assists", "at_least": 3}, "Games where Ann Bee had 3 or more goals and assists")
    assert [(r["goals"], r["assists"]) for r in both["proof"]] == [(2, 1)]


def test_games_without_the_stat_are_not_counted_as_zero(ask, rates):  # noqa: F811
    body = ask({**BIG, "stat": "shots", "at_least": 2}, "How many games has Ann Bee had 2 or more shots in?")
    assert body["headline"] == "Ann Bee (PSV): 1 game with 2 or more shots from 2 of 4 games this season"
    assert ask({**BIG, "stat": "shots", "season": "last"}, "Games with a shot for Ann Bee last season")["message"] == "Ann Bee's shots aren't available in 2025/26."
    assert ask({**BIG, "competition": "ita.1"}, "In how many Serie A games has Ann Bee scored?")["message"] == "Ann Bee has no appearances this season in Serie A yet."


@pytest.mark.parametrize("request_, question", [
    (BIG, "In how many games has Ann Bee scored exactly 1 goal?"), (BIG, "How many games in a row has Ann Bee scored in?"), (BIG, "In how many games has Ann Bee failed to score?"),
    (BIG, "In how many games has Ann Bee not scored?"), (BIG, "In how many games has Ann Bee scored just one goal?"), (BIG, "How many games has Ann Bee scored in against Ajax?"),
    (SEASONS, "In which season did Ann Bee score the fewest goals?"), (FAVOURITE, "Who does Ann Bee score most goals per game against?"),
    ({**BIG, "player": None}, "Who has scored the most hat-tricks?"), ({**BIG, "at_least": None}, "Ann Bee big games"), ({**BIG, "venue": "home"}, "In how many home games has Ann Bee scored?"),
    (q("top_players", stat="goals", limit=10), "Who has the most hat-tricks?"), (BIG, "How many hat-tricks has Ann Bee scored?"),
    (q("player_season_stat", player="Ann Bee", stat="goals", at_least=2), "How many goals has Ann Bee scored in games with 2 or more goals?"),
])
def test_games_the_search_cannot_count_get_a_computed_answer(ask, request_, question):  # noqa: F811
    ask(request_, question)
    assert computed(ask)


# Favourite opponents

def test_the_opponents_a_player_scores_against_most(ask):  # noqa: F811
    body = ask(FAVOURITE, "Who does Ann Bee score against most?")
    assert [(r["rank"], r["opponent"], r["games"], r["goals"]) for r in body["proof"]] == [(1, "Manchester United", 3, 6), (2, "Ajax", 4, 5)]
    assert body["headline"] == "Ann Bee (PSV): most goals in the last five seasons: 6 against Manchester United"
    assert body["card"]["say"] == "Ann Bee's most goals against one club in the last five seasons: 6, against Manchester United."
    assert "Seasons: 2022/23 to 2026/27" in body["assumptions"]
    assert body["summary"] == "3 games against Manchester United."
    assert (body["card"]["number"], body["card"]["unit"]) == (6, "goals")
    assert body["card"]["bars"] == [{"name": "Manchester United", "value": 6}, {"name": "Ajax", "value": 5}]
    assert body["card"]["chips"] == ["Ann Bee goals against Manchester United", "Ann Bee last 5 games"]


def test_goals_and_assists_against_a_club_are_added_up(ask):  # noqa: F811
    body = ask({**FAVOURITE, "stat": "goals_and_assists"}, "Who does Ann Bee have the most goals and assists against?")
    assert [(r["opponent"], r["goals"], r["assists"]) for r in body["proof"]] == [("Ajax", 5, 1), ("Manchester United", 6, 0)]
    assert body["headline"] == "Ann Bee (PSV): most goals and assists in the last five seasons: 6 against Ajax and Manchester United"
    assert [b["value"] for b in body["card"]["bars"]] == [6, 6]


def test_opponents_level_on_the_stat_are_all_named(ask):  # noqa: F811
    body = ask({**FAVOURITE, "season": "this", "competition": "esp.1"}, "Who does Ann Bee score against most this season in La Liga?")
    assert [(r["rank"], r["opponent"]) for r in body["proof"]] == [(1, "Ajax"), (1, "Manchester United")]
    assert body["card"]["say"] == "Ann Bee's most goals against one club this season in La Liga: 1, against Ajax and Manchester United."
    assert (body["card"]["unit"], body["summary"]) == ("goal", "1 game against Ajax.")


def test_opponents_count_only_the_games_that_have_the_stat(ask, rates):  # noqa: F811
    body = ask({**FAVOURITE, "stat": "shots"}, "Who does Ann Bee have the most shots against?")
    assert [(r["opponent"], r["games"], r["shots"]) for r in body["proof"]] == [("Ajax", 1, 4), ("Manchester United", 1, 1)]
    assert body["headline"].endswith("4 against Ajax from 2 of 7 games")
    assert ask({**FAVOURITE, "stat": "xg"}, "Who does Ann Bee have the most xG against?")["message"] == "Ann Bee's xG isn't available in the last five seasons."


def test_no_goals_against_anyone_is_a_plain_sentence(ask):  # noqa: F811
    assert ask({**FAVOURITE, "player": "Cy Dee", "season": "this", "competition": "esp.1"}, "Who does Cy Dee score against most this season in La Liga?")["message"] == "Cy Dee has no goals this season in La Liga yet."
    ask(FAVOURITE, "Who has Ann Bee never scored against?")
    assert computed(ask)
