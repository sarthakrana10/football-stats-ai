"""Who won a League or the Champions League, on the small league of test_blanks. Ann won the Premier League with Ajax in 2024/25, and with PSV in 2025/26, when she also won La Liga."""
import json
from datetime import date

import pytest

from app import answer, card, db
from tests.test_blanks import AJAX, PSV, UTD, ask, computed, play, q  # noqa: F401
from tests.test_where_the_data_starts import NO_EARLIER

TITLES = q("titles")
ANNS, PREMIER = {**TITLES, "player": "Ann Bee"}, {**TITLES, "competition": "eng.1"}
BEFORE, AFTER = date(2027, 6, 14), date(2027, 6, 15)
BUNDESLIGA = {**TITLES, "competition": "ger.1"}
EUROPE = {**TITLES, "competition": "uefa.champions"}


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


@pytest.fixture
def finals(conn, ask):  # noqa: F811
    """PSV win the 2022/23 final, and Ajax the next one. PSV are level with Manchester United in the 2025/26 one, after Ann played for them in the group. Nothing is held for 2024/25."""
    play(conn, 201, 2022, 9, UTD, PSV, (0, 1), [], "uefa.champions")
    play(conn, 202, 2023, 9, AJAX, PSV, (2, 0), [("x2", "Cy Dee", AJAX, 0, 0)], "uefa.champions")
    play(conn, 203, 2025, 1, UTD, PSV, (5, 0), [("x1", "Ann Bee", PSV, 0, 0), ("x3", "Vic Zed", UTD, 0, 0)], "uefa.champions")
    play(conn, 204, 2025, 20, PSV, UTD, (1, 1), [], "uefa.champions")
    return ask


@pytest.fixture
def penalties(conn, finals):
    db.save_shootout(conn, {"id": "8204", "home_shootout": 4, "away_shootout": 3})
    return finals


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
    assert say(body) == "Manchester United haven't won any of the five leagues I cover since 2022/23."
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

@pytest.mark.parametrize("request_, question, text, day, season", [(*case, *when) for *case, whens in [
    ({"player": "Ann Bee", "competition": "esp.1"}, "Has Ann Bee ever won La Liga", "Yes, since 2022/23, Ann Bee has won La Liga once, with PSV in 2025/26.",
     [(BEFORE, None), (BEFORE, "every"), (AFTER, None)]),
    ({"team": "Manchester United", "competition": "esp.1"}, "Have Manchester United ever won La Liga", "No, since 2022/23, Manchester United haven't won La Liga.",
     [(BEFORE, None), (BEFORE, "every")]),
    ({"competition": "esp.1"}, "Which club has won the most La Liga titles in history", "Since 2022/23, ",
     [(BEFORE, None), (BEFORE, "every"), (AFTER, None), (AFTER, "every")]),
] for when in whens])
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


# The Champions League

def test_the_last_match_of_the_season_decides_it_after_a_shootout(penalties):
    body = penalties({**EUROPE, "season": "last"}, "Who won the last Champions League final")
    assert say(body) == "PSV won the Champions League in 2025/26." and not computed(penalties)
    assert body["card"]["line"] == "The final was PSV 1-1 Manchester United, and PSV won 4-3 on penalties."
    [row] = body["proof"]
    assert {k: v for k, v in row.items() if k != "url"} == {
        "season": "2025/26", "winner": "PSV", "date": "2025-11-20", "competition": "Champions League", "home": "PSV", "score": "1-1", "away": "Manchester United",
        "result": "Draw (PSV won 4-3 on penalties)"}


def test_an_away_side_can_win_the_final_and_the_shootout(conn, finals):
    assert say(finals({**EUROPE, "season": 2022}, "Who won the Champions League in 2022/23")) == "PSV won the Champions League in 2022/23."
    db.save_shootout(conn, {"id": "8204", "home_shootout": 2, "away_shootout": 3})
    body = finals({**EUROPE, "season": "last"}, "Who won the Champions League last season")
    assert say(body) == "Manchester United won the Champions League in 2025/26." and body["card"]["line"].endswith("Manchester United won 3-2 on penalties.")


@pytest.mark.parametrize("request_, question, text", [
    ({"team": "PSV"}, "How many Champions Leagues have PSV won", "PSV have won the Champions League twice in the last five seasons, in 2022/23 and 2025/26."),
    ({"team": "PSV"}, "Have PSV ever won the Champions League", "Yes, since 2022/23, PSV have won the Champions League twice, in 2022/23 and 2025/26."),
    ({"team": "Manchester United"}, "Have Manchester United ever won the Champions League", "No, since 2022/23, Manchester United haven't won the Champions League."),
    ({"team": "Manchester United", "season": "last"}, "Did Manchester United win the Champions League last season", "No, Manchester United didn't win the Champions League in 2025/26. PSV did."),
    ({"player": "Ann Bee"}, "Has Ann Bee won the Champions League", "Yes, Ann Bee has won the Champions League once in the last five seasons, with PSV in 2025/26."),
    ({"player": "Vic Zed"}, "Has Vic Zed won the Champions League", "No, Vic Zed hasn't won the Champions League since 2022/23."),
    ({}, "Which club has won the most Champions Leagues", "PSV have won the most Champions League titles in the last five seasons, with 2."),
])
def test_what_is_said_of_the_champions_league(penalties, request_, question, text):
    assert say(penalties({**EUROPE, **request_}, question)) == text and not computed(penalties)


def test_a_champions_league_title_is_not_a_league_title(penalties):
    card = penalties({**EUROPE, "team": "PSV"}, "How many Champions Leagues have PSV won")["card"]
    assert (card["number"], card["unit"]) == (2, "Champions League titles")
    assert say(penalties({**TITLES, "team": "PSV", "competition": "league"}, "How many league titles do PSV have")).startswith("PSV have won 2 league titles in the last five seasons, the Premier League in 2025/26, and La Liga")


@pytest.mark.parametrize("request_, question", [
    ({"season": "last"}, "Who won the Champions League last season"),
    ({"season": "last", "team": "Ajax"}, "Did Ajax win the Champions League last season"),
    ({}, "Which club has won the most Champions Leagues"),
    ({"team": "PSV"}, "How many Champions Leagues have PSV won"),
    ({"player": "Vic Zed"}, "Has Vic Zed won the Champions League"),
])
def test_a_level_final_without_a_shootout_score_is_never_guessed(finals, request_, question):
    body = finals({**EUROPE, **request_}, question)
    assert body["message"] == "I don't have the result of the 2025/26 Champions League final." and not computed(finals)


def test_a_missing_result_doesnt_matter_to_a_club_that_wasnt_in_that_final(finals):
    body = finals({**EUROPE, "team": "Ajax"}, "How many Champions Leagues have Ajax won")
    assert say(body) == "Ajax have won the Champions League once in the last five seasons, in 2023/24."


def test_the_champions_league_isnt_finished_before_15_june(conn, penalties, on):
    this = {**EUROPE, "season": "this"}
    body = penalties(this, "Who won the Champions League this season")
    assert body["message"] == "The 2026/27 season isn't finished yet." and body["card"]["chips"] == ["Champions League table"]
    play(conn, 205, 2026, 25, AJAX, PSV, (1, 0), [], "uefa.champions")
    on(AFTER)
    assert say(penalties(this, "Who won the Champions League this season")) == "Ajax won the Champions League in 2026/27."
    # The last final is then this season's, but last season is still the one before.
    last = {**EUROPE, "season": "last"}
    assert say(penalties(last, "Who won the last Champions League final")) == "Ajax won the Champions League in 2026/27."
    for question in ("Who won the Champions League last season", "Who won the Champions League last year"):
        assert say(penalties(last, question)) == "PSV won the Champions League in 2025/26."


@pytest.mark.parametrize("question, read", [
    ("Who won the 2024 Champions League final", 2024), ("Who won the 2024 Champions League final", None),
    *[(question, 2023) for question in (
        "Who won the 2024 Champions League final", "Who won the Champions League final in 2024", "Who won the Champions League final 2024", "Who won the final of the 2024 Champions League",
        "Who won the Champions League in 2024", "Who won the 2024 Champions League", "Which club won the Champions League in 2023/24",
    )],
])
def test_the_year_of_a_final_is_the_one_its_season_ends_in(penalties, question, read):
    assert say(penalties({**EUROPE, "season": read}, question)) == "Ajax won the Champions League in 2023/24."


@pytest.mark.parametrize("read", [2024, 2025, 2026, None])
def test_the_year_of_a_league_is_its_first_unless_that_season_isnt_finished(ask, on, read):  # noqa: F811
    request = {**PREMIER, "season": read}
    assert say(ask(request, "Who won the Premier League in 2026")) == "PSV won the Premier League in 2025/26."
    assert say(ask(request, "Who won the Premier League in 2024")) == "Ajax won the Premier League in 2024/25."
    assert ask(request, "Who won the Premier League in 2027")["message"] == ask(request, "Who won the Premier League in 2026/27")["message"] == "The 2026/27 season isn't finished yet."
    on(AFTER)
    assert say(ask(request, "Who won the Premier League in 2027")).endswith(" won the Premier League in 2026/27.")


def test_a_year_after_since_is_left_as_it_was(ask):  # noqa: F811
    ask({**PREMIER, "season": 2023}, "Who won the Premier League since 2023")
    assert computed(ask)


def test_the_year_of_a_final_changes_no_other_query(penalties):
    penalties(q("top_players", stat="goals", competition="uefa.champions"), "Top scorers in the 2026 Champions League final")
    assert computed(penalties)


@pytest.mark.parametrize("question, sent", [
    ("Who scored for PSV in the 2026 Champions League final?", "Who scored for PSV in the 2025/26 Champions League final?"),
    ("ucl final 2024 scorers", "ucl final 2023/24 scorers"),
    ("cl final 2024 scorers", "cl final 2023/24 scorers"),
    ("champs league semi final 2024 scorers", "champs league semi final 2023/24 scorers"),
    ("Who scored in the 2026 Champions League finals", "Who scored in the 2025/26 Champions League finals"),
    ("Top scorers in the Champions League in 2024", "Top scorers in the Champions League in 2024"),
    ("Goals since the 2024 Champions League final", "Goals since the 2024 Champions League final"),
])
def test_a_computed_answer_gets_the_season_of_a_final(penalties, question, sent):
    penalties(q("none"), question)
    assert next(json.loads(text) for system, text in penalties.ai.sent if system == answer.COMPUTE)["question"] == sent


def test_scorers_in_a_final_before_the_data_need_no_query(penalties):
    assert penalties(q("none"), "Who scored in the 2005 Champions League final")["message"] == "I don't have 2004/05. My data covers 2022/23 to 2026/27."
    assert not computed(penalties)


def test_each_season_still_needs_a_computed_answer_for_other_queries(ask):  # noqa: F811
    ask(q("biggest_results", team="PSV", stat="wins"), "PSV biggest win each season")
    assert computed(ask)


def test_a_final_before_the_data_is_said_to_be_missing(penalties):
    assert penalties({**EUROPE, "season": 2022}, "Who won the 2022 Champions League final")["message"] == "I don't have 2021/22. My data covers 2022/23 to 2026/27."


# What it leaves to a Computed Answer

@pytest.mark.parametrize("request_, question", [
    (TITLES, "Which club has won the most trophies"), (TITLES, "Which player has won the most league titles"), (PREMIER, "Which club has won the fewest Premier League titles"),
    ({**PREMIER, "season": "last"}, "Who were the Premier League runners-up last season"), (PREMIER, "Which club won the Premier League three seasons in a row"),
    (PREMIER, "Which clubs have never won the Premier League"), (PREMIER, "Which English club has won the most Premier League points"),
    ({**TITLES, "team": "PSV", "competition": "league"}, "How many league cups have PSV won"), ({**TITLES, "competition": "league", "season": "last"}, "Who won the League Cup last season"),
    ({**PREMIER, "team": "PSV", "season": "last"}, "Did PSV win the Premier League and the FA Cup last season"), ({**PREMIER, "season": "last"}, "Who won the last final"),
    ({**PREMIER, "team": "PSV", "season": "last"}, "Did PSV win the double last season"), ({**PREMIER, "team": "PSV", "season": "last"}, "Did PSV win the Premier League unbeaten last season"),
    ({**PREMIER, "team": "PSV"}, "Did PSV win the Premier League under Klopp"), ({**PREMIER, "player": "Ann Bee", "season": "last"}, "Did Ann Bee win the Premier League golden boot last season"),
])
def test_what_it_does_not_count(ask, request_, question):  # noqa: F811
    ask(request_, question)
    assert computed(ask)


@pytest.mark.parametrize("request_, question", [
    ({"season": "last"}, "Who lost the last Champions League final"), ({"season": "last"}, "Who scored in the last Champions League final"),
    ({"season": "last"}, "Who was in the last Champions League final"), ({}, "Which English club has won the most Champions Leagues"),
    ({"season": "last", "team": "PSV"}, "Did PSV lose the Champions League final last season"), ({"season": "last", "team": "PSV"}, "Did PSV reach the Champions League final last season"),
    ({"season": 2022, "team": "PSV"}, "Did PSV win the 2022/23 Champions League final on penalties"), ({"season": "last"}, "Who won the last Champions League final by the biggest margin"),
])
def test_a_final_is_only_asked_for_its_winner(penalties, request_, question):
    penalties({**EUROPE, **request_}, question)
    assert computed(penalties)


@pytest.mark.parametrize("request_, question", [
    (PREMIER, "Which English club has won the most Premier League titles"), (PREMIER, "Tell me who won the Premeir League in each season"),
    (PREMIER, "How many times has each club won the Premier League"), ({**TITLES, "player": "Ann Bee", "competition": "league"}, "What titles has Ann Bee won in her career"),
    ({**TITLES, "team": "PSV", "competition": "league"}, "How many league titles have PSV won since 2022/23"), ({**PREMIER, "season": "last"}, "Who were crowned Premier League champions last season"),
    ({**PREMIER, "season": "last"}, "Who were the prem winners last year"), (EUROPE, "How many Champions Leagues does each club have"),
])
def test_a_plain_question_needs_no_computed_answer(penalties, request_, question):
    assert say(penalties(request_, question)) and not computed(penalties)


@pytest.mark.parametrize("question", ["When did Ajax last win the Premier League", "When did Ajax win their last Premier League title", "When was the last time Ajax won the Premier League"])
def test_a_last_win_can_be_in_any_season(ask, question):  # noqa: F811
    assert say(ask({**PREMIER, "team": "Ajax", "season": "last"}, question)) == "Ajax have won the Premier League once in the last five seasons, in 2024/25."


def test_no_league_title_is_only_said_of_the_leagues_the_app_covers(ask):  # noqa: F811
    zed = {**TITLES, "player": "Vic Zed"}
    for competition in (None, "league"):
        assert say(ask({**zed, "competition": competition}, "Has Vic Zed won a league title")) == "No, Vic Zed hasn't won any of the five leagues I cover since 2022/23."
    assert say(ask({**zed, "season": "last"}, "Did Vic Zed win a league title last season")) == "No, Vic Zed didn't win any of the five leagues I cover in 2025/26."


def test_a_league_without_a_finished_season_is_said_to_have_none(ask):  # noqa: F811
    assert ask({**TITLES, "competition": "fra.1"}, "Who won Ligue 1")["message"] == "I don't have a finished season of Ligue 1."


@pytest.mark.parametrize("day, last", [(BEFORE, 2025), (AFTER, 2026)])
def test_a_computed_answer_is_told_which_season_finished_last(ask, on, day, last):  # noqa: F811
    on(day)
    ask(q("none"), "Which teams were relegated in the last 3 seasons?")
    assert next(json.loads(sent) for system, sent in ask.ai.sent if system == answer.COMPUTE)["last_finished_season"] == last


@pytest.mark.parametrize("question", ["Most hat-tricks in the last 3 seasons", "Which club has won the most games in the last 3 seasons?"])
def test_a_question_about_any_season_isnt_told(ask, question):  # noqa: F811
    ask(q("none"), question)
    assert "last_finished_season" not in next(json.loads(sent) for system, sent in ask.ai.sent if system == answer.COMPUTE)


@pytest.mark.parametrize("text, shown", [
    ("{1.n} goals", "1 goal"), ("{1.n} matches and {1.n} losses", "1 match and 1 loss"), ("{1.n} own goals", "1 own goal"), ("{2.n} goals", "11 goals"), ("won 2-{1.n} wins", "won 2-1 wins"), ("{2.n} Ligue 1 goals", "11 Ligue 1 goals"),
])
def test_one_of_something_is_singular(text, shown):
    assert answer.filled(text, [{"n": 1}, {"n": 11}]) == shown


@pytest.mark.parametrize("n, unit", [(1, "goal"), (2, "goals")])
def test_the_big_number_is_singular_too(n, unit):
    assert card.computed_card("{1.n} goals in the final", f"{n} {unit} in the final", [{"n": n}])["unit"] == unit
