"""Everything the fan named is used in the Answer. The stand-in AI leaves it out, on the small league of test_blanks."""
import json

import pytest
from fastapi.testclient import TestClient

from app import answer, db
from app.main import app, get_client
from tests.stand_in import StandInAI
from tests.test_blanks import AJAX, PSV, GOALS, HERS, MEETINGS, PAIR, RECORD, TOP, ask, ask_sql, computed, cup, play, q  # noqa: F401

THIS = " and season = 2026"
RANKING = q("team_ranking", stat="goals", limit=5)
RANKED = "select player, sum(goals) as goals from player_matches_ai where {} and goals is not null group by player_id, player order by goals desc fetch first 1 rows with ties"
AGAINST_MOST = "select opponent, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by opponent order by goals desc fetch first 1 rows with ties"


def last_trace(conn):
    return conn.execute("select trace from questions order by id desc limit 1").fetchone()["trace"]


# Verified queries: code fills what has one meaning

@pytest.mark.parametrize("request_, question, headline", [
    (GOALS, "Ann Bee league goals this season", "4 goals this season in the league"),
    (GOALS, "Ann Bee goals in the prem this season", "2 goals this season in the Premier League"),
    (GOALS, "Ann Bee away goals this season", "1 goal away from home this season"),
    (GOALS, "Ann Bee goals away from home this season", "1 goal away from home this season"),
    (GOALS, "Ann Bee league goals at home this season", "3 goals at home this season in the league"),
    (RECORD, "PSV home record in La Liga", "at home this season in La Liga"),
    ({**TOP, "competition": None}, "Top scorers in the league", "All five leagues, most goals this season"),
    (RANKING, "Which team has the most away goals in the Champions League?", "away from home this season in the Champions League"),
])
def test_code_fills_a_competition_the_league_and_home_or_away(ask, cup, request_, question, headline):  # noqa: F811
    body = ask(request_, question)
    assert headline in body.get("headline", "") or headline in body.get("message", ""), body
    assert not computed(ask)


@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("request_, question", [
    (GOALS, "Ann Bee goals for Ajax"), (GOALS, "Ann Bee goals against Ajax this season"), ({**GOALS, "team": "Ajax"}, "Ann Bee goals for Ajax against PSV"),
    ({**GOALS, "team": "Ajax"}, "Ann Bee goals against Ajax"), (GOALS, "Who has Ann Bee scored against most?"), (GOALS, "Ann Bee goals and those of Cy Dee"),
    (TOP, "PSV top scorer in the Premier League"), (RECORD, "PSV record in games with Ajax"), ({**MEETINGS, "opponent": None}, "PSV v Ajax"), (MEETINGS, "PSV v Ajax at home"),
    ({**GOALS, "competition": "esp.1"}, "Ann Bee goals in the Premier League"), ({**GOALS, "competition": "uefa.champions"}, "Ann Bee league goals"), ({**GOALS, "venue": "home"}, "Ann Bee away goals"),
    ({**GOALS, "competition": "eng.1"}, "Ann Bee goals in the Premier League and La Liga"), (GOALS, "Ann Bee goals outside the Premier League"),
    ({**GOALS, "competition": "eng.1"}, "Ann Bee goals outside the Premier League"), ({**GOALS, "competition": "esp.1"}, "Ann Bee goals outside the Premier League and La Liga"),
    ({**GOALS, "competition": "league"}, "Ann Bee goals outside the league"), (GOALS, "Ann Bee goals away from the Premier League"),
    (GOALS, "Ann Bee goals for PSV altogether"), (TOP, "Is Ann Bee PSV's top scorer?"), (RANKING, "Which team has the most goals against Ajax?"),
    ({**MEETINGS, "venue": "away"}, "PSV home record against Ajax"), ({**MEETINGS, "venue": "home"}, "PSV away to Ajax, last 5"), ({**MEETINGS, "team": "Ajax", "opponent": "PSV", "venue": "home"}, "PSV home record against Ajax"),
    ({**GOALS, "season": "this"}, "Ann Bee goals in 2024/25 and 2025/26"), (q("player_by_season", player="Ann Bee", stat="goals"), "Ann Bee away goals each season"),
])
def test_anything_else_left_out_of_a_verified_query_gets_a_computed_answer(ask, request_, question):  # noqa: F811
    assert "headline" not in ask(request_, question)
    assert computed(ask)


# Computed Answers: the one retry is told what was left out

@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("question, dropped, right, told", [
    ("Ann Bee goals against Ajax this season", THIS, " and opponent = 'Ajax'" + THIS, "Ajax"),
    ("Ann Bee goals for PSV this season", THIS, " and team = 'PSV'" + THIS, "PSV"),
    ("Ann Bee goals in the prem this season", THIS, " and competition = 'eng.1'" + THIS, "competition = 'eng.1'"),
    ("Ann Bee goals in the prem this season", " and competition in ('eng.1', 'uefa.champions')" + THIS, " and competition = 'eng.1'" + THIS, "competition = 'eng.1'"),
    ("Ann Bee league goals this season", THIS, " and competition <> 'uefa.champions'" + THIS, "uefa.champions"),
    ("Ann Bee league goals this season", " and competition = 'uefa.champions'" + THIS, " and competition in ('eng.1', 'esp.1')" + THIS, "uefa.champions"),
    ("Ann Bee home goals this season", THIS, " and at_home" + THIS, "home matches"),
    ("Ann Bee goals away from home this season", THIS, " and not at_home" + THIS, "away matches"),
    ("Ann Bee goals in 2024/25", THIS, " and season = 2024", "season 2024"),
])
def test_what_a_computed_query_leaves_out_is_told_to_the_one_retry(ask_sql, ask, conn, question, dropped, right, told):  # noqa: F811
    assert "headline" in ask_sql(question, (None, HERS.format(dropped)), (None, HERS.format(right)))
    assert len(ask_sql.problems()) == 1 and told in ask_sql.problems()[0]
    assert ask_sql(question, (None, HERS.format(dropped)))["message"] == answer.COULDNT_VERIFY
    assert len(ask_sql.problems()) == 1
    rejected = last_trace(conn)["rejected"]
    assert len(rejected) == 2 and all(("season" if "season " in told else "everything used") in r["check"] and told in r["reason"] for r in rejected)


@pytest.mark.parametrize("question, sql, told", [
    ("Ann Bee away goals this season", HERS.format(" and at_home" + THIS), "Filter on not at_home"),
    ("Ann Bee home goals against Ajax", HERS.format(" and opponent = 'Ajax' and at_home = false"), "Filter on at_home"),
    ("Ann Bee goals outside the Premier League", HERS.format(" and competition = 'eng.1'"), "competition not in ('eng.1')"),
    ("Ann Bee goals outside the Premier League", HERS.format(""), "competition not in ('eng.1')"),
    ("Ann Bee wins against Manchester United", "select sum(case when goals_for > goals_against then 1 when goals_for = goals_against then 0 end) as goals, max(case when goals_for > goals_against then 'W' else 'D' end) as last "
     "from player_matches_ai where player = 'Ann Bee'", "Manchester United"),
    ("Which team scored most goals against Ajax?", "select team, sum(goals) as goals from player_matches_ai group by team order by goals desc", "Ajax"),
    ("Is Ann Bee PSV's top scorer?", RANKED.format("season = 2026"), "PSV"),
    ("Has Ann Bee scored more than Cy Dee?", HERS.format("") + " order by goals desc", "Cy Dee"),
])
def test_a_query_that_does_the_opposite_or_something_else_is_turned_down(ask_sql, question, sql, told):  # noqa: F811
    assert "headline" not in ask_sql(question, ("every", sql))
    assert told in ask_sql.problems()[0]


def test_a_player_left_out_of_a_computed_query_is_told_too(ask_sql):  # noqa: F811
    ask_sql("Did Ann Bee and Cy Dee both score this season?", (None, HERS.format(THIS)))
    assert "Cy Dee" in ask_sql.problems()[0] and "Ann Bee" not in ask_sql.problems()[0]


def test_a_name_that_is_only_shown_is_not_used(ask_sql):  # noqa: F811
    ask_sql("Ann Bee goals for PSV", ("every", "select player, min(team) as team, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by player_id, player"))
    assert "PSV" in ask_sql.problems()[0]
    ask_sql("Ann Bee goals against Ajax", ("every", "select 'Ajax' as opponent, sum(goals) as goals from player_matches_ai where player = 'Ann Bee'"))
    assert "Ajax" in ask_sql.problems()[0]


# Right answers still pass

@pytest.mark.parametrize("question, sql", [
    ("Ann Bee goals for clubs other than Ajax", HERS.format(" and team <> 'Ajax'")),
    ("Ann Bee goals home and away this season", HERS.format(THIS)),
    ("Ann Bee goals against Ajax", HERS.format(" and opponent ilike '%ajax%'")),
    ("Did Ann Bee score more for PSV or Ajax?", HERS.format(" and team in ('PSV', 'Ajax')")),
    ("Did Ann Bee score more for PSV or Ajax?", "select sum(goals) filter (where team = 'PSV') as goals, sum(case when team = 'Ajax' then goals end) as ajax from player_matches_ai where player = 'Ann Bee'"),
    ("Did Ann Bee score more for PSV or Ajax?", "with clubs as (select 'PSV' as club union all select 'Ajax') select sum(goals) as goals from player_matches_ai join clubs on team = club where player = 'Ann Bee'"),
    ("Did Ann Bee score more for PSV or Ajax?", "select team, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by team order by goals desc"),
    ("Who has Ann Bee scored against most?", AGAINST_MOST),
    ("Ann Bee goals outside the Champions League", HERS.format(" and competition in ('eng.1', 'esp.1', 'ger.1', 'ita.1', 'fra.1')")),
    ("Ann Bee goals outside the Premier League", HERS.format(" and not competition = 'eng.1'")),
    ("Ann Bee goals in the Premier League and La Liga", HERS.format(" and (competition = 'eng.1' or competition = 'esp.1')")),
    ("Ann Bee league and Champions League goals together", HERS.format("")),
    ("Ann Bee goals in the Premier League", HERS.format(" and competition = any(array['eng.1'])")),
    ("Ann Bee goals in the Premier League", "select sum(goals) as goals from (select goals, competition as c from player_matches_ai where player = 'Ann Bee') m where c = 'eng.1'"),
    ("Which league has Ann Bee scored most goals in?", "select competition, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by competition order by goals desc fetch first 1 rows with ties"),
    ("How many goals is Ann Bee away from Cy Dee?", "select sum(goals) filter (where player = 'Ann Bee') - sum(goals) filter (where player = 'Cy Dee') as goals from player_matches_ai where player in ('Ann Bee', 'Cy Dee')"),
    ("Is Cy Dee the top scorer against Manchester United?", RANKED.format("opponent = 'Manchester United'")),
    ("PSV's Ann Bee goals", HERS.format("")), ("Goals of PSV striker Ann Bee", HERS.format("")),
    ("Did Ann Bee score more for PSV or Ajax?", "select sum(m.goals) as goals from unnest(array['PSV', 'Ajax']) as t(club) join player_matches_ai m on m.team = t.club where m.player = 'Ann Bee'"),
    ("Did Ann Bee score more for PSV or Ajax?", HERS.format(" and team ~* '^(psv|ajax)$'")), ("Ann Bee goals against Manchester United", HERS.format(" and opponent ilike 'man%united'")),
    ("Ann Bee goals in the Premier League", "select sum(case competition when 'eng.1' then goals else 0 end) as goals from player_matches_ai where player = 'Ann Bee'"),
    ("What is the highest scoring league?", "select competition, sum(goals) as goals from player_matches_ai group by competition order by goals desc fetch first 1 rows with ties"),
    ("Goals in all competitions of Premier League star Ann Bee", HERS.format("")), ("How many goals away is Ann Bee from 20 goals?", "select 20 - sum(goals) as goals from player_matches_ai where player = 'Ann Bee'"),
    ("Ann Bee goals outside the Premier League", "select sum(goals) - sum(goals) filter (where competition = 'eng.1') as goals from player_matches_ai where player = 'Ann Bee'"),
    ("Goals conceded at home by PSV", "select sum(goals) as goals from player_matches_ai where opponent = 'PSV' and not at_home"),
    ("Ann Bee away goals", "select sum(goals) as goals from (select goals, at_home as h from player_matches_ai where player = 'Ann Bee') m where h = false"),
])
def test_a_right_computed_query_passes(ask_sql, question, sql):  # noqa: F811
    body = ask_sql(question, ("every", sql))
    assert ask_sql.problems() == [] and "headline" in body, (body, ask_sql.problems())


@pytest.mark.parametrize("request_, question", [
    (GOALS, "Ann Bee goals home and away"), (MEETINGS, "PSV Ajax"), (PAIR, "Compare Ann Bee and Cy Dee goals"), (GOALS, "How many goals has Ann Bee given away this season?"),
    (q("favourite_opponents", player="Ann Bee", stat="goals"), "Who has Ann Bee scored against most?"), ({**MEETINGS, "team": "Ajax", "opponent": "PSV", "venue": "away"}, "PSV v Ajax at home"),
    ({**GOALS, "team": "Ajax", "against": "Manchester United"}, "Ann Bee goals for Ajax against Man Utd"),
    ({**TOP, "team": "PSV", "competition": None}, "Is Ann Bee PSV's top scorer?"), (TOP, "Is Cy Dee the top scorer in the Premier League?"), (RANKING, "Have PSV scored the most goals?"),
    (GOALS, "PSV's Ann Bee goals this season"), (PAIR, "Compare PSV's Ann Bee and Ajax's Cy Dee goals"), (PAIR, "Ajax's Cy Dee v PSV's Ann Bee goals"),
    (MEETINGS | {"venue": "home"}, "PSV home record against Ajax"), (MEETINGS | {"venue": "away"}, "Ajax home record against PSV"),
    ({**GOALS, "competition": "league"}, "Ann Bee goals outside the Champions League"),
])
def test_a_right_verified_query_passes(ask, request_, question):  # noqa: F811
    assert "headline" in ask(request_, question) and not computed(ask)


@pytest.mark.parametrize("question", ["How many goals has Premier League star Ann Bee scored in all competitions?", "How many goals away is Ann Bee from 10 goals?", "Has Ann Bee scored in 20/21 matches?"])
def test_a_competition_a_venue_or_numbers_that_limit_nothing_do_not_change_the_total(ask, question):  # noqa: F811
    assert "4 goals this season (2 Premier League, 2 La Liga)" in ask(GOALS, question)["headline"]


def test_a_team_in_the_table_is_used(ask, monkeypatch):  # noqa: F811
    rows = [{"team": name, "team_id": id, "stats": {"rank": str(rank), "points": "3"}} for rank, (id, name) in enumerate([AJAX, PSV], 1)]
    monkeypatch.setattr(db, "standings", lambda conn, competition: {"season": 2026, "groups": [{"name": "All", "rows": rows}]})
    assert ask(q("competition_table", competition="eng.1"), "Where are PSV in the Premier League table?")["headline"] == "Premier League table"


def test_a_name_answered_none_of_these_is_not_checked(ask):  # noqa: F811
    ask(GOALS, "Ann Bee goals")
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda *_: GOALS)
    body = TestClient(app).post("/api/ask", json={"question": "Ann Bee goals, says Jaxon", "chosen": {"Ann Bee": "x1", "Jaxon": None}}).json()
    assert "4 goals this season" in body["headline"]


# A Follow-up, and the log

def test_a_follow_up_is_checked_by_its_rewritten_question(ask, conn):  # noqa: F811
    ask(GOALS, "Ann Bee goals")
    ai = StandInAI(lambda *_: GOALS, {"and in the league, away?": "Ann Bee league goals away from home", "and against Ajax?": "Ann Bee goals against Ajax"})
    app.dependency_overrides[get_client] = lambda: ai
    follow_up = {"earlier": [{"question": "Ann Bee goals", "headline": "Ann Bee has 4 goals"}], "known": {"Ann Bee": "x1"}}
    body = TestClient(app).post("/api/ask", json={"question": "and in the league, away?", **follow_up}).json()
    assert "1 goal away from home this season in the league" in body["headline"]
    body = TestClient(app).post("/api/ask", json={"question": "and against Ajax?", "chosen": {"Ajax": "802"}, **follow_up}).json()
    assert "headline" not in body and answer.COMPUTE in [system for system, _ in ai.sent]


def test_a_follow_up_to_league_goals_still_counts_the_league(ask, cup):  # noqa: F811
    ask(GOALS, "Ann Bee goals")
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda *_: {**GOALS, "competition": "league", "season": "last"}, {"and last season?": "Ann Bee league goals last season"})
    follow_up = {"earlier": [{"question": "Ann Bee league goals", "headline": "Ann Bee has 4 goals in the league"}], "known": {"Ann Bee": "x1"}}
    assert "3 goals in 2025/26 in the league" in TestClient(app).post("/api/ask", json={"question": "and last season?", **follow_up}).json()["headline"]


def test_the_log_says_which_check_rejected_a_query_and_why(ask, conn):  # noqa: F811
    ask(GOALS, "Ann Bee goals against Ajax this season")
    first = last_trace(conn)["rejected"][0]
    assert first["check"] == "everything used" and "Ajax" in first["reason"] and first["query"] == "player_season_stat"
    ask(GOALS, "Ann Bee goals")
    assert last_trace(conn)["rejected"] == []
