"""Who won a League, on the small league of test_blanks. Ann won the Premier League with Ajax in 2024/25, and with PSV in 2025/26, when she also won La Liga."""
from datetime import date

import pytest

from app import answer
from tests.test_blanks import AJAX, PSV, UTD, ask, computed, play, q  # noqa: F401
from tests.test_where_the_data_starts import NO_EARLIER

TITLES = q("titles")
ANNS, PREMIER = {**TITLES, "player": "Ann Bee"}, {**TITLES, "competition": "eng.1"}
BEFORE, AFTER = date(2027, 6, 14), date(2027, 6, 15)
BUNDESLIGA = {**TITLES, "competition": "ger.1"}


@pytest.fixture(autouse=True)
def on(monkeypatch):
    """Sets the day. It starts on the last one that this season isn't finished."""
    def day(value):
        monkeypatch.setattr(answer, "today", lambda: value)
    day(BEFORE)
    return day


@pytest.fixture
def bundesliga(conn, ask):  # noqa: F811
    """2022/23 is level on points, and PSV win it on goal difference. Moe left them for Manchester United during it. Ajax win 2023/24, and Manchester United the next two."""
    moe, eve = lambda team: ("x5", "Moe Hop", team, 0, 0), ("x6", "Eve Fox", AJAX, 0, 0)
    play(conn, 101, 2022, 1, PSV, UTD, (3, 0), [moe(PSV)], "ger.1")
    play(conn, 102, 2022, 5, UTD, AJAX, (0, 1), [moe(UTD), eve], "ger.1")
    play(conn, 103, 2022, 9, AJAX, PSV, (2, 2), [eve], "ger.1")
    play(conn, 104, 2023, 1, AJAX, UTD, (1, 0), [moe(UTD)], "ger.1")
    play(conn, 105, 2024, 1, UTD, PSV, (1, 0), [], "ger.1")
    play(conn, 106, 2025, 1, UTD, PSV, (1, 0), [], "ger.1")
    return ask


def say(body):
    return body["card"]["say"]


# A player

def test_a_player_has_won_a_league_with_a_club(ask):  # noqa: F811
    body = ask({**ANNS, "competition": "esp.1"}, "Has Ann Bee won La Liga")
    assert say(body) == "Yes, Ann Bee has won La Liga once in the last five seasons, with PSV in 2025/26."
    assert body["headline"] == "Ann Bee has won La Liga once in the last five seasons, with PSV in 2025/26"
    assert (body["card"]["number"], body["card"]["unit"]) == (1, "league title")
    assert body["read_as"] == "Titles: Ann Bee (PSV), La Liga, 2022/23 to 2025/26" and body["answer_type"] == "verified"
    [row] = body["proof"]
    assert {k: v for k, v in row.items() if k != "url"} == {"season": "2025/26", "competition": "La Liga", "winner": "PSV", "points": 3, "goal difference": 1, "games": 1}
    assert "this season" not in " ".join(body["card"]["chips"]) and not computed(ask)


@pytest.mark.parametrize("request_, question, text", [
    ({"competition": "eng.1"}, "Has Ann Bee won the Premier League", "Yes, Ann Bee has won the Premier League twice in the last five seasons, with Ajax in 2024/25 and with PSV in 2025/26."),
    ({"competition": "league"}, "How many league titles does Ann Bee have",
     "Ann Bee has won 3 league titles in the last five seasons, the Premier League with Ajax in 2024/25 and with PSV in 2025/26, and La Liga with PSV in 2025/26."),
    ({"competition": "eng.1", "team": "PSV"}, "Has Ann Bee won the Premier League with PSV", "Yes, Ann Bee has won the Premier League once in the last five seasons, with PSV in 2025/26."),
    ({"competition": "eng.1", "season": "last"}, "Did Ann Bee win the Premier League last season", "Yes, Ann Bee won the Premier League with PSV in 2025/26."),
    ({"player": "Cy Dee", "competition": "eng.1", "season": "last"}, "Did Cy Dee win the Premier League last season", "No, Cy Dee didn't win the Premier League in 2025/26. PSV did."),
    ({"player": "Vic Zed", "competition": "eng.1"}, "Has Vic Zed won the Premier League", "No, Vic Zed hasn't won the Premier League since 2022/23."),
    # The 1 of the League's name isn't a number that was asked about, as in the next one, where the Yes would be about it.
    ({"player": "Zoe Kay", "competition": "fra.1"}, "Has Zoe Kay won Ligue 1", "Yes, Zoe Kay has won Ligue 1 once in the last five seasons, with Ajax in 2025/26."),
    ({"competition": "eng.1"}, "Has Ann Bee won the Premier League three times", "Ann Bee has won the Premier League twice in the last five seasons, with Ajax in 2024/25 and with PSV in 2025/26."),
])
def test_what_is_said_of_a_player(ask, conn, request_, question, text):  # noqa: F811
    play(conn, 111, 2025, 1, AJAX, UTD, (1, 0), [("x7", "Zoe Kay", AJAX, 0, 0)], "fra.1")
    assert say(ask({**ANNS, **request_}, question)) == text and not computed(ask)


def test_one_appearance_is_enough_and_leaving_during_the_season_changes_nothing(bundesliga):
    body = bundesliga({**BUNDESLIGA, "player": "Moe Hop"}, "Has Moe Hop won the Bundesliga?")
    assert say(body) == "Yes, Moe Hop has won the Bundesliga once in the last five seasons, with PSV in 2022/23."


# A club

def test_a_club_without_a_title_is_never_said_to_have_none_at_all(ask):  # noqa: F811
    body = ask({**TITLES, "team": "Manchester United", "competition": "league"}, "How many league titles do Manchester United have")
    assert say(body) == "Manchester United haven't won a league title since 2022/23."
    assert [r["winner"] for r in body["proof"]] == ["Ajax", "PSV", "PSV"] and not computed(ask)


def test_a_club_of_one_league_hasnt_won_that_one(bundesliga):
    request = {**TITLES, "team": "Ajax", "competition": "ger.1"}
    assert say(bundesliga({**request, "season": "last"}, "Did Ajax win the Bundesliga last season")) == "No, Ajax didn't win the Bundesliga in 2025/26. Manchester United did."
    assert say(bundesliga(request, "How many Bundesliga titles do Ajax have")) == "Ajax have won the Bundesliga once in the last five seasons, in 2023/24."


# A League

def test_who_won_a_league_last_season_needs_no_computed_answer(ask):  # noqa: F811
    body = ask({**PREMIER, "season": "last"}, "Who won the Premier League last season")
    assert say(body) == "PSV won the Premier League in 2025/26." and "Season: " not in str(body["assumptions"]) and not computed(ask)


def test_without_a_league_every_one_is_named(ask):  # noqa: F811
    body = ask({**TITLES, "competition": "league", "season": "last"}, "Who won the league last season")
    assert say(body) == "In 2025/26, PSV won the Premier League and PSV won La Liga."


def test_goal_difference_decides_a_league_level_on_points(bundesliga):
    body = bundesliga({**BUNDESLIGA, "season": 2022}, "Who won the Bundesliga in 2022/23")
    assert say(body) == "PSV won the Bundesliga in 2022/23."
    assert (body["proof"][0]["points"], body["proof"][0]["goal difference"]) == (4, 3)


def test_the_most_titles_are_counted_for_each_club(bundesliga):
    body = bundesliga(BUNDESLIGA, "Which club has won the most Bundesliga titles")
    assert say(body) == "Manchester United have won the most Bundesliga titles in the last five seasons, with 2."
    assert body["card"]["line"] == "The winners were PSV in 2022/23, Ajax in 2023/24 and Manchester United in 2024/25 and 2025/26."
    assert body["card"]["bars"] == [{"name": "Manchester United", "value": 2}, {"name": "Ajax", "value": 1}, {"name": "PSV", "value": 1}]
    assert [r["season"] for r in body["proof"]] == ["2022/23", "2023/24", "2024/25", "2025/26"]


def test_clubs_level_on_titles_are_all_named(ask):  # noqa: F811
    assert say(ask(PREMIER, "Which club has won the most Premier League titles")) == "Ajax and PSV have won the most Premier League titles in the last five seasons, with 1 each."


# All-time words, for which this season doesn't have to be finished

@pytest.mark.parametrize("day", [BEFORE, AFTER])
@pytest.mark.parametrize("season", [None, "every"])
@pytest.mark.parametrize("request_, question, text", [
    ({"player": "Ann Bee", "competition": "esp.1"}, "Has Ann Bee ever won La Liga", "Yes, since 2022/23, Ann Bee has won La Liga once, with PSV in 2025/26."),
    ({"team": "Manchester United", "competition": "esp.1"}, "Have Manchester United ever won La Liga", "No, since 2022/23, Manchester United haven't won La Liga."),
    ({"competition": "esp.1"}, "Which club has won the most La Liga titles in history", "Since 2022/23, "),
])
def test_an_all_time_question_is_told_where_the_data_starts(ask, on, day, season, request_, question, text):  # noqa: F811
    on(day)
    body = ask({**TITLES, **request_, "season": season}, question)
    assert say(body).startswith(text) and body["card"]["line"].startswith(NO_EARLIER)
    assert "last five seasons" not in str(body["card"]) and "coverage_note" not in body and not computed(ask)


# This season

def test_a_season_that_isnt_finished_has_no_winner_yet(ask):  # noqa: F811
    body = ask({**PREMIER, "season": "this"}, "Who won the Premier League this season")
    assert body["message"] == "The 2026/27 season isn't finished yet." and body["card"]["chips"] == ["Premier League table"]
    assert ask({**ANNS, "competition": "league", "season": "this"}, "Has Ann Bee won the league this season")["card"]["chips"] == ["Premier League table", "La Liga table"]


def test_it_counts_from_15_june(ask, on):  # noqa: F811
    laliga = {**TITLES, "competition": "esp.1"}
    assert [r["season"] for r in ask(laliga, "La Liga winners")["proof"]] == ["2025/26"]
    on(AFTER)
    assert say(ask({**laliga, "season": "this"}, "Who won La Liga this season")) == "Ajax won La Liga in 2026/27."
    assert [r["season"] for r in ask(laliga, "La Liga winners")["proof"]] == ["2025/26", "2026/27"]


# What it leaves to a Computed Answer

@pytest.mark.parametrize("request_, question", [
    ({**TITLES, "competition": "uefa.champions"}, "Who won the Champions League last season"), (TITLES, "Who won the Champions League last season"),
    (TITLES, "Which club has won the most trophies"), (TITLES, "Which player has won the most league titles"), (PREMIER, "Which club has won the fewest Premier League titles"),
    ({**PREMIER, "season": "last"}, "Who were the Premier League runners-up last season"), (PREMIER, "Which club won the Premier League three seasons in a row"),
])
def test_what_it_does_not_count(ask, request_, question):  # noqa: F811
    ask(request_, question)
    assert computed(ask)


def test_a_league_without_a_finished_season_is_said_to_have_none(ask):  # noqa: F811
    assert ask({**TITLES, "competition": "fra.1"}, "Who won Ligue 1")["message"] == "I don't have a finished season of Ligue 1."
