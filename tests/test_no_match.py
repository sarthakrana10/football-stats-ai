"""A date without a match, and other questions that find nothing, on the small league of test_blanks."""
from datetime import datetime, timezone

import pytest

from app import answer, db
from tests.test_blanks import AJAX, PSV, UTD, ask, ask_sql, play  # noqa: F401

CLUB = "select opponent, goals_for, goals_against from player_matches_ai where team = '{}' and match_date = '{}' fetch first 1 rows only"
HERS = "select goals from player_matches_ai where player = 'Ann Bee' and match_date = '{}'"
CUPS = "Domestic cups aren't in my data."


def last(conn):
    row = conn.execute("select answer_status, answer_type, failed_step, trace from questions order by id desc limit 1").fetchone()
    return row["answer_status"], sum(c["step"] == "compute" for c in row["trace"]["calls"])


@pytest.mark.parametrize("question, sql, message", [
    ("PSV's result on 10 November 2026", CLUB.format("PSV", "2026-11-10"),
     "I have no PSV match on 10 November 2026. They lost 2-1 to Ajax on 9 November and drew 1-1 at Manchester United on 12 November."),
    ("How did PSV do on 3 November 2026?", CLUB.format("PSV", "2026-11-03"),
     "I have no PSV match on 3 November 2026. They beat Ajax 3-1 on 1 November and drew 0-0 at Ajax on 5 November."),
    ("PSV's result on 1 December 2025", CLUB.format("PSV", "2025-12-01"),
     "I have no PSV match on 1 December 2025. They won 1-0 at Manchester United on 5 November and beat Ajax 3-1 on 1 November 2026."),
    # Before its first match and after its last.
    ("Ajax's result on 1 October 2024", CLUB.format("Ajax", "2024-10-01"),
     "I have no Ajax match on 1 October 2024. They beat Manchester United 4-0 on 1 November."),
    ("PSV's result on 30 November 2026", CLUB.format("PSV", "2026-11-30"),
     "I have no PSV match on 30 November 2026. They drew 1-1 at Manchester United on 12 November."),
    # Two clubs, on a day one of them played somebody else.
    ("PSV v Ajax on 12 November 2026", CLUB.format("PSV", "2026-11-12").replace("fetch", "and opponent = 'Ajax' fetch"),
     "I have no match between Ajax and PSV on 12 November 2026. The last one before that was PSV 1-2 Ajax on 9 November."),
    ("PSV v Ajax on 3 November 2026", CLUB.format("PSV", "2026-11-03").replace("fetch", "and opponent = 'Ajax' fetch"),
     "I have no match between Ajax and PSV on 3 November 2026. The last one before that was PSV 3-1 Ajax on 1 November, and the next was Ajax 0-0 PSV on 5 November."),
    # A player.
    ("How many goals did Ann Bee score on 10 November 2026?", HERS.format("2026-11-10"),
     "I have no Ann Bee match on 10 November 2026. The last one before that was PSV 1-2 Ajax on 9 November, and the next was Manchester United 1-1 PSV on 12 November."),
    ("Ann Bee goals against Ajax on 12 November 2026", HERS.format("2026-11-12") + " and opponent = 'Ajax'",
     "I have no Ann Bee match involving Ajax on 12 November 2026. The last one before that was PSV 1-2 Ajax on 9 November."),
])
def test_a_day_without_a_match_is_said_after_one_query_with_the_nearest_matches(ask_sql, conn, question, sql, message):  # noqa: F811
    assert ask_sql(question, (None, sql)) == {"message": f"{message} {CUPS}", "question_id": conn.execute("select max(id) as id from questions").fetchone()["id"]}
    assert last(conn) == ("no data", 1)


TOTAL = "select {} from player_matches_ai where {} and match_date = '{}'"


@pytest.mark.parametrize("total, who, question, message", [
    ("sum(goals) as goals", "player = 'Ann Bee'", "How many goals did Ann Bee score on 10 November 2026?", "I have no Ann Bee match on 10 November 2026."),
    ("count(*) as goals", "player = 'Ann Bee' and goals > 0", "How many goals did Ann Bee score on 10 November 2026?", "I have no Ann Bee match on 10 November 2026."),
    ("'Ann Bee' as player, coalesce(sum(goals), 0) as goals, count(*) > 0 as played", "player = 'Ann Bee'", "Ann Bee goals on 10 November 2026", "I have no Ann Bee match on 10 November 2026."),
    ("max(goals_for) as goals", "team = 'PSV'", "How many goals did PSV score on 10 November 2026?", "I have no PSV match on 10 November 2026."),
])
def test_a_total_for_a_day_without_a_match_is_no_match_and_not_zero(ask_sql, conn, total, who, question, message):  # noqa: F811
    assert ask_sql(question, (None, TOTAL.format(total, who, "2026-11-10")), headline="It was {1.goals}")["message"].startswith(message)
    assert last(conn) == ("no data", 1)


@pytest.mark.parametrize("total", ["sum(goals) as goals", "count(*) filter (where goals > 0) as goals"])
def test_a_zero_on_a_day_with_a_match_stays(ask_sql, conn, total):  # noqa: F811
    body = ask_sql("How many goals did Ann Bee score on 5 November 2026?", (None, TOTAL.format(total, "player = 'Ann Bee'", "2026-11-05")), headline="She scored {1.goals}")
    assert body["headline"] == "She scored 0" and last(conn) == ("answered", 1)


@pytest.mark.parametrize("condition", [
    "match_date between '2026-11-10' and date '2026-11-10'", "match_date >= '2026-11-10' and match_date < '2026-11-11'", "to_char(match_date, 'DD/MM/YYYY') = '10/11/2026'",
    "match_id in (select match_id from player_matches_ai where match_date = make_date(2026, 11, 10))", "season = 2026 and (match_date = '2026-11-10' and goals_for > 0)",
])
def test_one_day_is_seen_however_the_query_writes_it(ask_sql, conn, condition):  # noqa: F811
    sql = f"select opponent, goals_for from player_matches_ai where team = 'PSV' and {condition}"
    assert ask_sql("PSV's result on 10 November 2026", (None, sql))["message"].startswith("I have no PSV match on 10 November 2026.")
    assert last(conn) == ("no data", 1)


def test_a_wrong_query_for_a_day_with_a_match_is_tried_again(ask_sql, conn):  # noqa: F811
    question, right = "PSV's result on 9 November 2026", CLUB.format("PSV", "2026-11-09")
    # The wrong club, and the right one in a match it didn't play.
    for wrong in (CLUB.format("Manchester United", "2026-11-09"), right.replace("fetch", "and opponent = 'Manchester United' fetch")):
        assert ask_sql(question, (None, wrong), (None, right), headline="PSV lost {1.goals_for}-{1.goals_against} to {1.opponent}")["headline"] == "PSV lost 1-2 to Ajax"
        assert last(conn) == ("answered", 2)
    # It did play, so "nothing like that" would be wrong.
    never = right.replace("fetch", "and goals > 5 fetch")
    assert ask_sql(question, (None, never))["message"] == answer.COULDNT_VERIFY


def test_a_query_for_the_wrong_club_is_tried_again_on_a_day_without_a_match_too(ask_sql, conn):  # noqa: F811
    body = ask_sql("PSV's result on 10 November 2026", (None, CLUB.format("Ajax", "2026-11-10")), (None, CLUB.format("PSV", "2026-11-10")))
    assert body["message"].startswith("I have no PSV match on 10 November 2026.") and last(conn) == ("no data", 2)


def test_a_day_after_the_data_says_there_are_no_matches_that_late_yet(ask_sql, conn):  # noqa: F811
    db.mark_synced(conn, datetime(2026, 11, 20, 18, tzinfo=timezone.utc))
    assert ask_sql("PSV's result on 3 March 2027", (None, CLUB.format("PSV", "2027-03-03")))["message"] == "I have no matches as late as 3 March 2027 yet. My data goes up to 20 November 2026."
    assert last(conn) == ("no data", 1)
    # That day isn't over.
    assert ask_sql("PSV's result on 20 November 2026", (None, CLUB.format("PSV", "2026-11-20")))["message"].startswith("I have no PSV match on 20 November 2026 yet. They drew")


@pytest.mark.parametrize("question, seasons, sql, message", [
    ("Games in which Ann Bee scored six", "every", "select match_date, goals from player_matches_ai where player = 'Ann Bee' and goals = 6", " for 2022/23 to 2026/27."),
    ("Games this season in which Ann Bee scored six", None, "select opponent, goals from player_matches_ai where player = 'Ann Bee' and goals = 6 and season = 2026", " for 2026/27."),
    ("Games of Ann Bee in November 2023", None, "select opponent, goals from player_matches_ai where player = 'Ann Bee' and match_date between '2023-11-01' and '2023-11-30'", ". It covers 2022/23 to 2026/27."),
])
def test_two_sound_queries_that_find_nothing_say_so_with_the_seasons(ask_sql, conn, question, seasons, sql, message):  # noqa: F811
    assert ask_sql(question, (seasons, sql))["message"] == f"I found nothing like that in my data{message}"
    assert last(conn) == ("no data", 2)


@pytest.mark.parametrize("question, first, second", [
    # Leaves out Ajax, both times or once.
    ("Games against Ajax in which Ann Bee scored six", "", ""), ("Games against Ajax in which Ann Bee scored six", "", " and opponent = 'Ajax'"), ("Games against Ajax in which Ann Bee scored six", " and opponent = 'Ajax'", ""),
])
def test_couldnt_verify_stays_for_a_failed_check(ask_sql, conn, question, first, second):  # noqa: F811
    sql = "select match_date, goals from player_matches_ai where player = 'Ann Bee' and goals = 6"
    assert ask_sql(question, ("every", sql + first), ("every", sql + second))["message"] == answer.COULDNT_VERIFY
    assert last(conn) == ("couldn't verify", 2)


def test_a_club_total_from_the_season_table_that_finds_nothing_is_a_failed_check(ask_sql):  # noqa: F811
    """That table has a player's whole season under his latest team, so finding nothing in it proves nothing."""
    sql = "select player, goals from player_seasons_ai where player = 'Ann Bee' and team = 'Ajax' and season = 2025"
    assert ask_sql("Ann Bee goals for Ajax in 2025/26", ([2025], sql))["message"] == answer.COULDNT_VERIFY
