import copy
import json
import pathlib
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import answer, db, espn
from app.main import app, get_client, get_conn
from tests.stand_in import StandInAI, post_picking

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAMPIONS = json.loads((FIXTURES / "champions" / "401915285.json").read_text())

QUESTIONS = {
    "Haaland season goals": {"opponent": None, "query": "player_season_stat", "player": "Haaland", "stat": "goals", "games": None, "team": None, "competition": None, "limit": None},
    "Haaland season goals in the Champions League": {"opponent": None, "query": "player_season_stat", "player": "Haaland", "stat": "goals", "games": None, "team": None, "competition": "uefa.champions", "limit": None},
    "Haaland last 5": {"opponent": None, "query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5, "team": None, "competition": None, "limit": None},
    "Colwill last 1": {"opponent": None, "query": "player_recent_form", "player": "Levi Colwill", "stat": "goals", "games": 1, "team": None, "competition": None, "limit": None},
    "Top scorer": {"opponent": None, "query": "top_players", "player": None, "stat": "goals", "games": None, "team": None, "competition": "eng.1", "limit": 1},
    "City form": {"opponent": None, "query": "team_recent_form", "team": "Manchester City", "player": None, "stat": None, "games": 2, "competition": None, "limit": None},
    "City v": {"query": "head_to_head", "team": "Manchester City", "opponent": None, "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "City v Leeds": {"query": "head_to_head", "team": "Manchester City", "opponent": "Leeds United", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "City v Barcelona": {"query": "head_to_head", "team": "Manchester City", "opponent": "Barcelona", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "Barcelona v City": {"query": "head_to_head", "team": "Barcelona", "opponent": "Manchester City", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "City v Nobody": {"query": "head_to_head", "team": "Manchester City", "opponent": "Nobody FC", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "City v City": {"query": "head_to_head", "team": "Manchester City", "opponent": "Manchester City", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "City v Arsenal": {"query": "head_to_head", "team": "Manchester City", "opponent": "Arsenal", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "Leeds v Barcelona": {"query": "head_to_head", "team": "Leeds United", "opponent": "Barcelona", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "Leeds last 5": {"opponent": None, "query": "team_recent_form", "team": "Leeds United", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "Barcelona at home v City this season": {"query": "head_to_head", "team": "Barcelona", "opponent": "Manchester City", "player": None, "stat": None, "games": 5, "competition": None, "limit": None, "season": "this", "venue": "home"},
    "Barcelona away v City this season": {"query": "head_to_head", "team": "Barcelona", "opponent": "Manchester City", "player": None, "stat": None, "games": 5, "competition": None, "limit": None, "season": "this", "venue": "away"},
    "City v nobody named": {"query": "head_to_head", "team": "Manchester City", "opponent": None, "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
}


def without_id(body):
    return {k: v for k, v in body.items() if k != "question_id"}


@pytest.fixture
def ask(conn, monkeypatch):
    conn.execute("savepoint test_competitions")
    db.save_match(conn, *espn.parse_match(copy.deepcopy(CHAMPIONS)))
    today = {"value": date(2026, 12, 12)}
    monkeypatch.setattr(answer, "today", lambda: today["value"])
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda question: QUESTIONS[question])
    client = TestClient(app)

    def post(question, on=None):
        if on:
            today["value"] = on
        return without_id(post_picking(client, {"question": question}).json())

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_competitions")


def next_season_match(conn):
    s = copy.deepcopy(CHAMPIONS)
    s["header"]["id"] = "900001"
    s["header"]["season"]["year"] = 2027
    s["header"]["competitions"][0]["date"] = "2027-08-20T19:00Z"
    db.save_match(conn, *espn.parse_match(s))


def test_champions_league_appearance_counts_in_recent_form(ask):
    body = ask("Haaland last 5")
    assert body["headline"] == "Erling Haaland (Manchester City): 5 goals in his last 5 games"
    assert [(r["date"], r["competition"]) for r in body["proof"]] == [
        ("2026-12-12", "Premier League"),
        ("2026-12-08", "Champions League"),
        ("2026-12-05", "Premier League"),
        ("2026-12-02", "Premier League"),
        ("2026-11-29", "Premier League"),
    ]
    assert body["proof"][1]["opponent"] == "Barcelona (A)"


def test_current_season_is_open_until_the_summer(ask):
    assert ask("Haaland last 5")["season"] == "2026/27"
    assert ask("Haaland last 5", date(2027, 6, 30))["season"] == "2026/27"


def test_finished_season_is_labelled_finished(ask):
    assert ask("Haaland last 5", date(2027, 7, 15))["season"] == "2026/27 (finished)"


def test_season_switches_over_with_the_first_match_of_the_new_season(ask, conn):
    on = date(2027, 8, 25)
    assert ask("Colwill last 1", on)["season"] == "2026/27 (finished)"
    next_season_match(conn)
    assert ask("Haaland last 5", on)["season"] == "2026/27 to 2027/28"
    assert ask("Colwill last 1", on)["season"] == "2026/27 (finished)"


def test_top_players_label_a_finished_season(ask):
    assert ask("Top scorer")["season"] == "2026/27"
    assert ask("Top scorer", date(2027, 7, 15))["season"] == "2026/27 (finished)"


def shootout_match(home, away, shootout_home, shootout_away):
    s = copy.deepcopy(CHAMPIONS)
    for c in s["header"]["competitions"][0]["competitors"]:
        side = c["homeAway"]
        c["score"] = str(home if side == "home" else away)
        c["shootoutScore"] = shootout_home if side == "home" else shootout_away
    return s


def test_shootout_counts_as_a_draw_with_the_shootout_noted(ask, conn):
    db.save_match(conn, *espn.parse_match(shootout_match(1, 1, 3, 4)))
    body = ask("City form")
    assert body["headline"] == "Manchester City: 0 wins, 2 draws and 0 losses in their last 2 matches"
    assert [(r["opponent"], r["venue"], r["score"], r["result"]) for r in body["proof"]] == [
        ("Chelsea", "Home", "3-3", "Draw"),
        ("Barcelona", "Away", "1-1", "Draw (won 4-3 on penalties)"),
    ]


def test_the_card_and_summary_of_recent_form_show_a_shootout_as_a_draw(ask, conn):
    db.save_match(conn, *espn.parse_match(shootout_match(1, 1, 3, 4)))
    conn.execute("update matches set kickoff = '2026-12-20T19:00Z' where id = '401915285'")
    body = ask("City form")
    assert body["summary"] == "Latest: Draw (won 4-3 on penalties) against Barcelona (Away), 1-1, on 2026-12-20."
    card = body["card"]
    assert (card["number"], card["unit"], card["line"]) == (0, "wins", "In 2026/27. League and Champions League games only.")
    assert card["say"] == "Manchester City have no wins, 2 draws and no losses in their last 2 matches."
    assert card["strip"][-1] == {"value": "Drew", "name": "Barcelona", "hit": False, "note": "1-1, won 4-3 on penalties"}


def test_fewer_matches_than_asked_for_says_so_in_the_headline_and_on_the_card(ask):
    body = ask("Leeds last 5")
    assert body["headline"] == "Leeds United: 0 wins, 0 draws and 1 loss in their last 1 match (only 1 in the last five seasons)"
    assert body["card"]["say"] == "Leeds United have no wins, no draws and 1 loss in their last match."
    assert body["card"]["line"] == "Only 1 in the last five seasons. League and Champions League games only."


def test_lost_shootout_is_a_draw_too(ask, conn):
    db.save_match(conn, *espn.parse_match(shootout_match(1, 1, 5, 4)))
    body = ask("City form")
    assert body["proof"][1]["result"] == "Draw (lost 5-4 on penalties)"


def test_season_stat_gives_the_total_and_the_split(ask):
    body = ask("Haaland season goals")
    assert body["headline"] == "Erling Haaland (Manchester City): 5 goals this season (4 Premier League, 1 Champions League)"
    assert body["season"] == "2026/27"
    assert len(body["proof"]) == 6
    assert sum(r["goals"] for r in body["proof"]) == 5
    assert body["proof"][1]["competition"] == "Champions League"


def test_season_stat_for_one_competition_counts_only_that_competition(ask):
    body = ask("Haaland season goals in the Champions League")
    assert body["headline"] == "Erling Haaland (Manchester City): 1 goal this season in the Champions League"
    assert [(r["date"], r["goals"]) for r in body["proof"]] == [("2026-12-08", 1)]


def earlier_leeds_win(conn):
    s = json.loads((FIXTURES / "401879218.json").read_text())
    s["header"]["id"] = "900002"
    s["header"]["competitions"][0]["date"] = "2026-10-01T15:00Z"
    for c in s["header"]["competitions"][0]["competitors"]:
        home = c["homeAway"] == "away"
        c["homeAway"] = "home" if home else "away"
        c["score"] = "1" if home else "0"
    db.save_match(conn, *espn.parse_match(s))


def test_head_to_head_counts_each_teams_wins_and_the_draws(ask, conn):
    earlier_leeds_win(conn)
    body = ask("City v Leeds")
    assert body["headline"] == "Manchester City 1 win, Leeds United 1 win and 0 draws in their last 2 meetings (only 2 in the last five seasons)"
    assert [(r["date"], r["home"], r["score"], r["away"], r["result"]) for r in body["proof"]] == [
        ("2026-12-02", "Manchester City", "2-0", "Leeds United", "Manchester City win"),
        ("2026-10-01", "Leeds United", "1-0", "Manchester City", "Leeds United win"),
    ]
    assert body["proof"][0]["url"] == "https://www.espn.com/soccer/match/_/gameId/401879218"
    assert body["season"] == "2026/27"
    assert body["summary"] == "Latest meeting: Manchester City 2-0 Leeds United on 2026-12-02."


def test_head_to_head_draw_is_counted(ask):
    body = ask("City v Arsenal")
    assert body["headline"] == "Manchester City 0 wins, Arsenal 0 wins and 1 draw in their last meeting (only 1 in the last five seasons)"
    assert body["proof"][0]["result"] == "Draw"


def test_head_to_head_is_the_same_whichever_team_comes_first(ask):
    forward, reverse = ask("City v Barcelona"), ask("Barcelona v City")
    assert forward["proof"] == reverse["proof"]
    assert reverse["headline"].startswith("Barcelona 1 win, Manchester City 0 wins")


def test_head_to_head_shootout_is_a_draw_with_the_shootout_noted(ask, conn):
    db.save_match(conn, *espn.parse_match(shootout_match(1, 1, 3, 4)))
    body = ask("City v Barcelona")
    assert body["headline"] == "Manchester City 0 wins, Barcelona 0 wins and 1 draw in their last meeting (only 1 in the last five seasons)"
    assert body["proof"][0]["result"] == "Draw (Manchester City won 4-3 on penalties)"
    assert body["proof"][0]["competition"] == "Champions League"


def test_the_card_of_a_single_meeting_decided_by_a_shootout_calls_it_a_draw(ask, conn):
    db.save_match(conn, *espn.parse_match(shootout_match(1, 1, 3, 4)))
    body = ask("City v Barcelona")
    assert body["summary"] == "Latest meeting: Barcelona 1-1 Manchester City on 2026-12-08."
    assert body["card"] == {
        "tab": "Manchester City v Barcelona", "say": "They drew their last meeting.",
        "versus": [{"name": "Manchester City", "value": 0}, {"name": "Barcelona", "value": 0}],
        "line": "Manchester City no wins, Barcelona no wins, 1 draw. Only 1 in the last five seasons. League and Champions League games only.",
        "chips": ["Manchester City last 5 games", "Barcelona last 5 games"],
        "strip": [{"value": "1-1", "name": "Barcelona v Manchester City", "note": "2026", "hit": False}],
    }


def test_the_card_of_the_only_meeting_of_a_season_at_one_teams_ground(ask):
    body = ask("Barcelona at home v City this season")
    assert body["headline"] == "Barcelona 1 win, Manchester City 0 wins and 0 draws in their 1 meeting with Barcelona at home this season"
    assert body["card"]["say"] == "Barcelona won their only meeting with Barcelona at home this season."
    assert ask("Barcelona away v City this season")["message"] == "Barcelona and Manchester City have not met with Barcelona away this season yet."


def test_head_to_head_with_no_meetings(ask):
    assert ask("City v Nobody") == {
        "message": answer.nobody("Nobody FC")
    }


def test_head_to_head_between_teams_that_have_not_met(ask):
    assert ask("Leeds v Barcelona") == {
        "message": "Leeds United and Barcelona have not met in the covered competitions over the last five seasons."
    }


def test_head_to_head_needs_two_different_teams(ask):
    assert ask("City v City") == {"message": "Please name two different teams."}
    assert "two teams" in ask("City v nobody named")["message"]


def test_head_to_head_with_one_team_suggests_a_question_that_works(ask):
    message = ask("City v")["message"]
    example = message.split('"')[1]
    assert example == "Show the last 5 Liverpool vs Manchester City results"
