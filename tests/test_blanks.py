"""The season, venue, opponent, club and competition blanks, on a small league worked out by hand."""
import json

import pytest
from fastapi.testclient import TestClient

from app import answer, db
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI, post_picking

BLANK = dict.fromkeys(("player", "team", "opponent", "stat", "games", "competition", "limit", "season", "venue", "against"))
PSV, AJAX, UTD = ("801", "PSV"), ("802", "Ajax"), ("803", "Manchester United")


def q(query, **blanks):
    return {**BLANK, "query": query, **blanks}


def play(conn, number, season, day, home, away, score, players, competition="eng.1"):
    match = {
        "id": f"8{number}", "competition": competition, "season": season, "kickoff": f"{season}-11-{day:02}T15:00Z",
        "home_team_id": home[0], "away_team_id": away[0], "home_score": score[0], "away_score": score[1],
        "home_shootout": None, "away_shootout": None,
    }
    db.save_match(conn, match, [home, away], [
        {"player_id": pid, "player_name": name, "team_id": team[0], "started": True, "stats": {"totalGoals": goals, "goalAssists": assists}}
        for pid, name, team, goals, assists in players
    ])


def save_league(conn):
    """Ann plays for Ajax in 2024/25 and for PSV after that. Cy is always at Ajax."""
    ann, cy = lambda team, *counts: ("x1", "Ann Bee", team, *counts), lambda *counts: ("x2", "Cy Dee", AJAX, *counts)
    play(conn, 1, 2024, 1, AJAX, UTD, (4, 0), [ann(AJAX, 4, 0), cy(0, 3)])
    play(conn, 2, 2025, 1, PSV, AJAX, (2, 1), [ann(PSV, 2, 0), cy(1, 0)])
    play(conn, 3, 2025, 5, UTD, PSV, (0, 1), [ann(PSV, 1, 0)], "esp.1")
    play(conn, 4, 2026, 1, PSV, AJAX, (3, 1), [ann(PSV, 2, 1), cy(1, 0)])
    play(conn, 5, 2026, 5, AJAX, PSV, (0, 0), [ann(PSV, 0, 0), cy(0, 0)])
    play(conn, 6, 2026, 9, PSV, AJAX, (1, 2), [ann(PSV, 1, 0), cy(0, 2)], "esp.1")
    play(conn, 7, 2026, 12, UTD, PSV, (1, 1), [ann(PSV, 1, 0)], "esp.1")
    db.save_match(conn, {"id": "88", "competition": "eng.1", "season": 2026, "kickoff": "2026-11-20T15:00Z", "home_team_id": "803", "away_team_id": "802",
                         "home_score": 0, "away_score": 0, "home_shootout": None, "away_shootout": None}, [UTD, AJAX],
                  [{"player_id": "x3", "player_name": "Vic Zed", "team_id": "803", "started": True, "stats": {}}])


@pytest.fixture
def ask(conn, saved_league):
    conn.execute("savepoint test_blanks")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: []

    def post(request, question):
        post.ai = StandInAI(lambda *_: request)
        app.dependency_overrides[get_client] = lambda: post.ai
        return post_picking(TestClient(app), {"question": question}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_blanks")


def computed(ask):
    return any(system == answer.COMPUTE for system, _ in ask.ai.sent)


GOALS = q("player_season_stat", player="Ann Bee", stat="goals")
RECORD = q("team_season_record", team="PSV")
MEETINGS = q("head_to_head", team="PSV", opponent="Ajax", games=5)
PAIR = q("player_comparison", player="Ann Bee", opponent="Cy Dee", stat="goals")
TOP = q("top_players", stat="goals", competition="eng.1", limit=5)


# Season

def test_a_past_season_is_named_everywhere(ask):
    body = ask({**GOALS, "season": "last"}, "Ann Bee goals last season")
    assert body["headline"] == "Ann Bee (PSV): 3 goals in 2025/26 (2 Premier League, 1 La Liga)"
    assert body["card"]["say"] == "Ann Bee has 3 goals in 2025/26."
    assert (body["card"]["number"], body["card"]["unit"]) == (3, "goals")
    assert body["read_as"] == "Player season stat: Ann Bee (PSV), goals, all competitions, 2025/26"
    assert body["season"] == "2025/26 (finished)"
    assert body["assumptions"] == ["All competitions"]
    assert "And in his last 5 games?" not in body["card"]["chips"]


@pytest.mark.parametrize("season, question, total", [
    ("this", "Ann Bee goals this season", "4 goals this season"),
    ("before last", "Ann Bee goals the season before last", "4 goals in 2024/25"),
    (2024, "Ann Bee goals in 2024/25", "4 goals in 2024/25"),
    (2025, "Ann Bee goals in 2025", "3 goals in 2025/26"),
    ("this", "Ann Bee goals last season", "3 goals in 2025/26"),
    (None, "Ann Bee goals in 24/25", "4 goals in 2024/25"),
])
def test_code_turns_the_words_into_a_season(ask, season, question, total):
    assert total in ask({**GOALS, "season": season}, question)["headline"]


def test_no_season_named_means_this_one_and_says_so(ask):
    body = ask(GOALS, "Ann Bee goals")
    assert "4 goals this season" in body["headline"] and "Season: 2026/27" in body["assumptions"]


def test_every_season_is_split_by_season(ask):
    body = ask({**GOALS, "season": "every"}, "Ann Bee goals in every season")
    assert body["headline"] == "Ann Bee (PSV): 11 goals in the last five seasons (4 2024/25, 3 2025/26, 4 2026/27)"
    assert body["card"]["line"] == "In 7 games. 4 in 2024/25, 3 in 2025/26, 4 in 2026/27. League and Champions League games only."
    assert body["season"] == "2022/23 to 2026/27"
    assert {r["season"] for r in body["proof"]} == {"2024/25", "2025/26", "2026/27"}


def test_a_club_record_in_a_past_and_in_every_season(ask):
    body = ask({**RECORD, "season": "last"}, "PSV record last season")
    assert body["headline"] == "PSV: 2 wins, 0 draws and 0 losses, 3 goals for and 1 against, 1 clean sheet in 2025/26"
    assert body["card"]["say"] == "PSV have 2 wins, no draws and no losses in 2025/26."
    assert body["proof"][0]["url"].endswith("/season/2025")
    body = ask({**RECORD, "season": "every"}, "PSV record in every season")
    assert [(r["season"], r["played"], r["won"]) for r in body["proof"]] == [("2025/26", 2, 2), ("2026/27", 4, 1), ("All seasons", 6, 3)]
    assert body["summary"] == "Played in 2025/26 and 2026/27."


def test_top_players_and_a_comparison_in_a_past_season(ask):
    top = ask({**TOP, "season": "last"}, "Top 5 scorers in the Premier League last season")
    assert top["headline"] == "Premier League, most goals in 2025/26: top 2"
    assert top["card"]["say"] == "Ann Bee leads the Premier League with 2 goals in 2025/26."
    pair = ask({**PAIR, "season": "before last"}, "Compare goals of Ann Bee and Cy Dee two seasons ago")
    assert pair["headline"] == "Ann Bee (PSV): 4 goals; Cy Dee (Ajax): 0 goals in 2024/25"
    assert pair["card"]["say"] == "Ann Bee has more goals in 2024/25."
    every = ask({**PAIR, "season": "every"}, "Compare goals of Ann Bee and Cy Dee in every season")
    assert [(r["season"], r["goals"]) for r in every["proof"] if r["player"] == "Ann Bee"] == [("2024/25", 4), ("2025/26", 3), ("2026/27", 4), ("All seasons", 11)]


def test_meetings_in_one_season_are_all_counted(ask):
    body = ask({**MEETINGS, "season": "this"}, "PSV v Ajax this season")
    assert body["headline"] == "PSV 1 win, Ajax 1 win and 1 draw in their 3 meetings this season"
    assert body["card"]["say"] == "PSV and Ajax are level in their 3 meetings this season."
    last = ask({**MEETINGS, "season": "last"}, "PSV v Ajax last season")
    assert last["headline"] == "PSV 1 win, Ajax 0 wins and 0 draws in their 1 meeting in 2025/26"
    assert last["card"]["say"] == "PSV won their only meeting in 2025/26."
    latest = ask({**MEETINGS, "season": "this", "games": 1}, "Who won the most recent PSV v Ajax match this season?")
    assert latest["headline"] == "PSV 0 wins, Ajax 1 win and 0 draws in their last meeting this season"
    assert ask({**MEETINGS, "season": "last"}, "Last 5 PSV v Ajax in 2025/26")["headline"].endswith("in their last meeting in 2025/26")
    assert ask({**MEETINGS, "games": 2}, "Last 2 PSV v Ajax")["headline"].endswith("in their last 2 meetings")


@pytest.mark.parametrize("question", [
    "Ann Bee goals since 2025/26", "Ann Bee goals since last season", "Ann Bee goals in October", "Ann Bee goals in May", "Ann Bee goals on 1 March",
    "Ann Bee goals in the last 3 seasons", "Ann Bee goals this and last season", "Ann Bee goals last season and this season", "Ann Bee goals before Christmas",
    "Ann Bee goals between 2023/24 and 2025/26", "Ann Bee goals last month",
    "Ann Bee goals from 2024 to 2026", "Ann Bee goals in 2024 and 2025", "Ann Bee goals between 2024 and 2025", "Ann Bee goals from 2024 onwards",
    "Ann Bee goals in the last couple of seasons", "Ann Bee goals in the last two league seasons", "Ann Bee goals over three seasons",
    "Ann Bee goals this season compared to last", "Ann Bee goals in Oct", "Ann Bee goals on 10/11/2025", "Ann Bee goals in the second half of the season", "Ann Bee goals next season",
])
def test_a_range_month_or_date_gets_a_computed_answer(ask, question):
    ask({**GOALS, "season": "last"}, question)
    assert computed(ask)


@pytest.mark.parametrize("season, against, question", [
    (None, None, "Ann Bee career goals"), (None, None, "Ann Bee goals in 2025"), (None, None, "Ann Bee goals last term"), (None, None, "Ann Bee goals in the previous season"),
    (None, "Ajax", "Ann Bee goals against Ajax in 2025"), ("this", "Ajax", "Ann Bee career goals against Ajax"),
])
def test_a_season_the_ai_left_out_is_never_answered_as_another(ask, season, against, question):
    ask({**GOALS, "season": season, "against": against}, question)
    assert computed(ask)


def test_a_query_without_a_season_blank_still_sends_other_seasons_on(ask):
    ask(q("team_recent_form", team="PSV", games=5), "PSV last 5 games last season")
    assert computed(ask)
    ask(q("team_recent_form", team="PSV", games=5, season="last"), "PSV last 5 games")
    assert computed(ask)


def test_detailed_stats_before_they_start_are_not_available(ask):
    body = ask({**GOALS, "stat": "xg", "season": "last"}, "Ann Bee xG last season")
    assert body["headline"] == "Ann Bee (PSV): xG is n/a in 2025/26"
    assert {r["xG"] for r in body["proof"]} == {"n/a"}
    assert body["card"]["say"] == "Ann Bee's xG isn't available in 2025/26."
    assert body["coverage_note"] == "The data has xG from 2026/27 on, so this has none for earlier seasons."


def test_a_season_total_adds_up_its_parts_and_a_recent_one_its_games(ask, conn):
    """These come to 0.715, which is rounded up or down by the order they are added in."""
    for match, xg in (("85", 0.46), ("86", 0.25), ("87", 0.005)):
        db.save_detailed(conn, match, {"x1": {"expectedGoals": xg}})
    assert ask({**GOALS, "stat": "xg"}, "Ann Bee xG")["headline"].startswith("Ann Bee (PSV): 0.72 xG from 3 of 4 games")
    assert ask(q("player_recent_form", player="Ann Bee", stat="xg", games=3), "Ann Bee xG last 3")["headline"].startswith("Ann Bee (PSV): 0.71 xG in")


# Home or away

def test_away_goals_are_said_to_be_away(ask):
    body = ask({**GOALS, "venue": "away"}, "Ann Bee away goals")
    assert body["headline"] == "Ann Bee (PSV): 1 goal away from home this season (0 Premier League, 1 La Liga)"
    assert (body["card"]["say"], body["card"]["unit"]) == ("Ann Bee has 1 goal away from home this season.", "goal")
    assert body["read_as"].endswith("2026/27, away only")
    assert {r["opponent"] for r in body["proof"]} == {"Ajax (A)", "Manchester United (A)"}


def test_the_last_away_games_are_not_the_away_ones_among_the_last_games(ask):
    body = ask(q("player_recent_form", player="Ann Bee", stat="goals", games=2, venue="away"), "Ann Bee goals in his last 2 away games")
    assert body["headline"] == "Ann Bee (PSV): 1 goal in his last 2 games away from home"
    assert [r["date"] for r in body["proof"]] == ["2026-11-12", "2026-11-05"]
    club = ask(q("team_recent_form", team="PSV", games=3, venue="away"), "PSV last 3 away games")
    assert club["headline"] == "PSV: 1 win, 2 draws and 0 losses in their last 3 matches away from home"
    assert club["card"]["say"] == "PSV have 1 win, 2 draws and no losses in their last 3 matches away from home."


def test_venue_works_with_season_and_competition(ask):
    body = ask({**RECORD, "venue": "home", "season": "this", "competition": "esp.1"}, "PSV home record in La Liga this season")
    assert body["headline"] == "PSV: 0 wins, 0 draws and 1 loss, 1 goal for and 2 against, 0 clean sheets at home this season in La Liga"
    assert body["card"]["say"] == "PSV have no wins, no draws and 1 loss at home this season in La Liga."
    sheets = ask({**RECORD, "venue": "home"}, "How many clean sheets have PSV kept at home?")["card"]
    assert sheets["say"] == "PSV have kept no clean sheets at home this season."


def test_venue_on_rankings_comparisons_and_meetings(ask):
    top = ask({**TOP, "venue": "away", "competition": "esp.1"}, "Top 5 away scorers in La Liga")
    assert top["headline"] == "La Liga, most goals away from home this season: top 1"
    assert top["card"]["say"] == "Ann Bee leads La Liga with 1 goal away from home this season."
    pair = ask({**PAIR, "venue": "home"}, "Compare Ann Bee and Cy Dee home goals")
    assert pair["headline"] == "Ann Bee (PSV): 3 goals; Cy Dee (Ajax): 0 goals at home this season"
    assert pair["card"]["say"] == "Ann Bee has more goals at home this season."
    meetings = ask({**MEETINGS, "venue": "away"}, "PSV away record against Ajax")
    assert [r["home"] for r in meetings["proof"]] == ["Ajax"]
    assert meetings["headline"] == "PSV 0 wins, Ajax 0 wins and 1 draw in their last meeting with PSV away (only 1 in the last five seasons)"
    assert meetings["card"]["say"] == "They drew their last meeting with PSV away."


# Against a club, one club's players, and the competition blank

def test_goals_against_a_club_cover_every_season_and_say_so(ask):
    body = ask({**GOALS, "against": "Ajax"}, "How many goals does Ann Bee have against Ajax")
    assert body["headline"] == "Ann Bee (PSV): 5 goals against Ajax in the last five seasons (2 2025/26, 3 2026/27)"
    assert body["card"]["say"] == "Ann Bee has 5 goals against Ajax in the last five seasons."
    assert body["read_as"].endswith("2022/23 to 2026/27, against Ajax")
    assert "Seasons: 2022/23 to 2026/27" in body["assumptions"]
    assert body["request"]["against"] == "Ajax"
    now = ask({**GOALS, "against": "Ajax", "season": "this"}, "Ann Bee goals against Ajax this season")
    assert "3 goals against Ajax this season" in now["headline"]


def test_a_nickname_works_in_the_club_blanks(ask):
    assert "2 goals against Manchester United" in ask({**GOALS, "against": "Manchester United", "competition": "esp.1"}, "Ann Bee La Liga goals against Man Utd")["headline"]
    assert ask({**TOP, "team": "Manchester United", "competition": None}, "Man Utd top scorer")["message"] == "No goals recorded for Manchester United this season yet."


def test_a_club_nobody_picked_is_asked_about(ask, conn):
    request = {**GOALS, "against": "Ajax"}
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda *_: request)
    body = TestClient(app).post("/api/ask", json={"question": "Ann Bee goals against Ajaxx", "chosen": {"Ann Bee": "x1"}}).json()
    assert [o["name"] for c in body["candidates"] for o in c["options"]] == ["Ajax"]


def test_recent_games_and_comparisons_against_a_club(ask):
    recent = ask(q("player_recent_form", player="Ann Bee", stat="goals", games=2, against="Manchester United"), "Ann Bee goals in his last 2 games against Manchester United")
    assert recent["headline"] == "Ann Bee (PSV): 2 goals in his last 2 games against Manchester United"
    pair = ask({**PAIR, "against": "Manchester United"}, "Compare Ann Bee and Cy Dee goals against Manchester United")
    assert pair["headline"] == "Ann Bee (PSV): 6 goals; Cy Dee (Ajax): 0 goals against Manchester United in the last five seasons"
    assert pair["card"]["say"] == "Ann Bee has more goals against Manchester United in the last five seasons."


def test_no_matches_against_a_club_is_a_plain_sentence(ask):
    assert ask({**GOALS, "player": "Cy Dee", "against": "Ajax"}, "Cy Dee goals against Ajax")["message"] == "Cy Dee has no appearances against Ajax in the last five seasons."
    recent = q("player_recent_form", player="Cy Dee", stat="goals", games=5, against="Ajax")
    assert ask(recent, "Cy Dee last 5 games against Ajax")["message"] == "Cy Dee has no appearances against Ajax in the last five seasons."


def test_a_comparison_says_when_one_player_never_faced_the_club(ask):
    body = ask({**PAIR, "against": "PSV"}, "Compare Ann Bee and Cy Dee goals against PSV")
    assert body["coverage_note"] == "Ann Bee has no appearances against PSV in the last five seasons."


def test_a_clubs_scorers_count_only_goals_for_that_club(ask):
    ajax = ask({**TOP, "team": "Ajax", "competition": None, "season": "every"}, "Ajax top scorers ever")
    assert [(r["player"], r["total"]) for r in ajax["proof"]] == [("Ann Bee", 4), ("Cy Dee", 2)]
    assert ajax["headline"] == "Ajax, most goals in the last five seasons: top 2"
    assert ajax["card"]["say"] == "Since 2022/23, Ann Bee leads Ajax with 4 goals."
    psv = ask({**TOP, "team": "PSV", "competition": "esp.1"}, "PSV top scorer in La Liga")
    assert (psv["headline"], psv["proof"][0]["total"]) == ("PSV, most goals this season in La Liga: top 1", 2)
    assert psv["read_as"] == "Top players: goals, PSV, La Liga, top 5, 2026/27"
    assert psv["card"]["chips"] == ["What about all five seasons?", "Ann Bee last 5 games", "PSV last 5 games"]


def test_top_players_without_a_competition_counts_them_all(ask):
    body = ask({**TOP, "competition": None, "season": "last"}, "Top scorers last season")
    assert body["headline"] == "All competitions, most goals in 2025/26: top 2"
    assert body["card"]["say"] == "Ann Bee leads with 3 goals in 2025/26 in all competitions."
    assert "All competitions" in body["assumptions"]


def test_the_competition_blank_on_recent_games_and_meetings(ask):
    form = ask(q("team_recent_form", team="PSV", games=3, competition="esp.1"), "PSV last 3 La Liga games")
    assert form["headline"] == "PSV: 1 win, 1 draw and 1 loss in their last 3 matches in La Liga"
    player = ask(q("player_recent_form", player="Ann Bee", stat="goals", games=2, competition="eng.1"), "Ann Bee last 2 Premier League games")
    assert player["headline"] == "Ann Bee (PSV): 2 goals in his last 2 games in the Premier League"
    meetings = ask({**MEETINGS, "competition": "esp.1"}, "PSV v Ajax in La Liga")
    assert meetings["headline"].endswith("in their last meeting in La Liga (only 1 in the last five seasons)")


@pytest.mark.parametrize("request_, question", [
    ({**GOALS, "against": "top 6"}, "Ann Bee goals against the top 6"),
    (GOALS, "Ann Bee goals against the top six"),
    ({**RECORD, "against": "Ajax"}, "PSV record against Ajax"),
    (q("player_recent_form", player="Ann Bee", stat="goals", games=5, team="Ajax"), "Ann Bee goals in the last 5 games for Ajax"),
    ({**PAIR, "team": "Ajax"}, "Compare Ann Bee and Cy Dee goals for Ajax"),
    ({**GOALS, "opponent": "Ajax"}, "Ann Bee goals against Ajax"),
])
def test_a_condition_with_no_blank_gets_a_computed_answer(ask, request_, question):
    ask(request_, question)
    assert computed(ask)


# One club for a player's total

EVER_FOR_AJAX = {**GOALS, "team": "Ajax", "season": "every"}


def test_a_players_total_for_one_club_leaves_out_his_others_and_names_it(ask):
    body = ask(EVER_FOR_AJAX, "Ann Bee goals for Ajax in the last five seasons")
    assert body["headline"] == "Ann Bee (PSV): 4 goals for Ajax in the last five seasons"
    assert body["summary"] == "Most goals in a game for Ajax: 4, against Manchester United (H) on 2024-11-01."
    assert body["card"]["say"] == "Ann Bee has 4 goals for Ajax in the last five seasons."
    assert (body["card"]["number"], body["card"]["line"]) == (4, "In 1 game. League and Champions League games only.")
    assert body["read_as"] == "Player season stat: Ann Bee (PSV), for Ajax, goals, all competitions, 2022/23 to 2026/27"
    assert len(body["proof"]) == 1 and not computed(ask)
    assert "11 goals in the last five seasons" in ask({**EVER_FOR_AJAX, "team": None}, "Ann Bee goals in the last five seasons")["headline"]


@pytest.mark.parametrize("blanks, question, total", [
    ({"team": "PSV", "season": "last"}, "Ann Bee goals for PSV last season", "3 goals for PSV in 2025/26"),
    ({"team": "PSV", "competition": "eng.1"}, "Ann Bee Premier League goals for PSV this season", "2 goals for PSV this season in the Premier League"),
    ({"team": "PSV", "venue": "away"}, "Ann Bee away goals for PSV this season", "1 goal for PSV away from home this season"),
    ({"team": "PSV", "against": "Manchester United"}, "Ann Bee goals for PSV against Manchester United", "2 goals for PSV against Manchester United in the last five seasons"),
    ({"team": "Ajax", "against": "Manchester United"}, "Ann Bee goals for Ajax against Manchester United", "4 goals for Ajax against Manchester United in the last five seasons"),
])
def test_one_club_works_with_every_other_condition(ask, blanks, question, total):
    assert f"Ann Bee (PSV): {total}" in ask({**GOALS, **blanks}, question)["headline"]
    assert not computed(ask)


def test_no_goals_for_a_club_is_not_the_same_as_no_games_for_it(ask):
    none = ask({**GOALS, "team": "PSV", "stat": "assists", "season": "last"}, "Ann Bee assists for PSV last season")
    assert none["headline"].startswith("Ann Bee (PSV): 0 assists for PSV in 2025/26") and none["summary"] == "No assists in these games for PSV."
    never = ask({**EVER_FOR_AJAX, "team": "Manchester United"}, "Ann Bee goals for Manchester United in the last five seasons")
    assert never["message"] == "Ann Bee has no appearances for Manchester United in the last five seasons." and "headline" not in never


def test_a_club_with_a_number_in_its_name_keeps_its_summary(ask, conn):
    schalke = ("804", "Schalke 04")
    play(conn, 94, 2022, 3, schalke, UTD, (2, 0), [("x1", "Ann Bee", schalke, 2, 0), ("x9", "Rob Oak", schalke, 0, 0)], "ger.1")
    body = ask({**EVER_FOR_AJAX, "team": "Schalke 04"}, "Ann Bee goals for Schalke 04 in the last five seasons")
    assert body["summary"] == "Most goals in a game for Schalke 04: 2, against Manchester United (H) on 2022-11-03."


def test_the_club_he_played_for_is_picked_among_teams_only(ask):
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda *_: EVER_FOR_AJAX)
    body = TestClient(app).post("/api/ask", json={"question": "Ann Bee goals for Ajaxx in the last five seasons", "chosen": {"Ann Bee": "x1"}}).json()
    assert [o["name"] for c in body["candidates"] for o in c["options"]] == ["Ajax"]
    assert "headline" not in ask({**EVER_FOR_AJAX, "team": "Cy Dee"}, "Ann Bee goals for Cy Dee in the last five seasons")


# League

@pytest.fixture
def cup(ask, conn):
    """A big Champions League win for PSV, which no question about the league may count."""
    play(conn, 93, 2026, 22, PSV, UTD, (5, 0), [("x1", "Ann Bee", PSV, 5, 0)], "uefa.champions")


def test_league_goals_leave_out_the_champions_league_and_name_each_league(ask, cup):
    body = ask({**GOALS, "competition": "league"}, "Ann Bee league goals this season")
    assert body["headline"] == "Ann Bee (PSV): 4 goals this season in the league (2 Premier League, 2 La Liga)"
    assert body["card"]["say"] == "Ann Bee has 4 goals this season in the league."
    assert body["card"]["line"] == "In 4 games. 2 in the Premier League, 2 in La Liga."
    assert body["read_as"] == "Player season stat: Ann Bee (PSV), goals, the league, 2026/27"
    assert "All competitions" not in body["assumptions"]
    assert "9 goals this season" in ask(GOALS, "Ann Bee goals this season")["headline"]


@pytest.mark.parametrize("request_, question, headline", [
    (q("player_recent_form", player="Ann Bee", stat="goals", games=1), "Ann Bee goals in the last league game", "Ann Bee (PSV): 1 goal in his last 1 game in the league"),
    (PAIR, "Compare Ann Bee and Cy Dee league goals", "Ann Bee (PSV): 4 goals; Cy Dee (Ajax): 1 goal this season in the league"),
    (q("player_by_season", player="Ann Bee", stat="goals", season="every"), "Ann Bee league goals each season", "in the last five seasons in the league: 2022/23 n/a, 2023/24 n/a, 2024/25 4, 2025/26 3, 2026/27 4"),
    (q("big_games", player="Ann Bee", stat="goals", at_least=3), "Ann Bee league hat-tricks", "Ann Bee (PSV): 0 hat-tricks in 4 games this season in the league"),
    (q("favourite_opponents", player="Ann Bee", stat="goals", season="this"), "Who has Ann Bee scored most league goals against this season", "this season in the league: 3 against Ajax"),
    (q("team_recent_form", team="PSV", games=1), "PSV last league game", "PSV: 0 wins, 1 draw and 0 losses in their last 1 match in the league"),
    (RECORD, "PSV league record", "PSV: 1 win, 2 draws and 1 loss, 5 goals for and 4 against, 1 clean sheet this season in the league"),
    (MEETINGS, "PSV v Ajax in the league", "PSV 2 wins, Ajax 1 win and 1 draw in their last 4 meetings in the league (only 4 in the last five seasons)"),
    (q("team_comparison", team="PSV", opponent="Ajax"), "Compare PSV and Ajax in the league", "2 clean sheets this season in the league"),
    (q("team_ranking", stat="goals", limit=1), "Most league goals by a team", "Most goals this season across the five leagues: Manchester City with 9"),
    (q("team_ranking", stat="goals_conceded", limit=5), "Fewest league goals conceded", "Fewest goals conceded this season across the five leagues"),
    (q("team_by_season", team="PSV", stat="goals", season="every"), "PSV league goals each season", "2024/25 n/a, 2025/26 3, 2026/27 5"),
    (q("biggest_results", team="PSV", stat="wins", limit=1), "PSV biggest league win", "PSV's biggest win in the last five seasons in the league: PSV 3-1 Ajax"),
    (q("team_streak", team="PSV", stat="wins"), "PSV longest league winning run", "PSV's longest winning run in the last five seasons in the league: 3 matches"),
    (q("biggest_results", stat="wins", limit=1), "Biggest league win", "The biggest win in the last five seasons across the five leagues: "),
    ({**TOP, "team": "PSV"}, "PSV top league scorer", "PSV, most goals this season in the league: top 1"),
    (TOP, "Top scorers in the league", "All five leagues, most goals this season: top 5"),
])
def test_every_query_with_a_competition_blank_takes_the_league(ask, cup, request_, question, headline):
    body = ask({**request_, "competition": "league"}, question)
    assert headline in body["headline"], body["headline"]
    one = request_["player"] or request_["team"]
    assert ("in the league" if one else "across the five leagues") in body["card"]["say"] and "all competitions" not in body["card"]["say"]
    assert ("the league" if one else "all five leagues") in body["read_as"]
    assert "Champions League" not in str(body["proof"]) and "/league/league" not in str(body["proof"])


@pytest.mark.parametrize("request_, question, headline", [
    (GOALS, "Ann Bee goals this season", "Ann Bee (PSV): 9 goals this season (2 Premier League, 2 La Liga, 5 Champions League)"),
    (GOALS, "How many goals has Ann Bee scored in all competitions?", "9 goals this season (2 Premier League"),
    (GOALS, "How many goals has Premier League star Ann Bee scored in all competitions?", "9 goals this season (2 Premier League"),
    (GOALS, "Ann Bee goals this season, not assists", "9 goals this season (2 Premier League"),
    (PAIR, "Who has more goals, Ann Bee or Cy Dee?", "Ann Bee (PSV): 9 goals; Cy Dee (Ajax): 1 goal this season"),
    (RECORD, "How have PSV done this season?", "PSV: 2 wins, 2 draws and 1 loss, 10 goals for and 4 against, 2 clean sheets this season"),
    ({**TOP, "team": "PSV"}, "PSV top scorer", "PSV, most goals this season: top 1"),
    (q("team_ranking", stat="goals", limit=1), "Which team has the most goals?", "Most goals this season: PSV with 10"),
])
def test_a_league_the_ai_adds_by_itself_is_not_used(ask, cup, request_, question, headline):
    body = ask({**request_, "competition": "league"}, question)
    assert headline in body["headline"] and "league" not in body["headline"] and not computed(ask), body["headline"]


@pytest.mark.parametrize("question", [
    "Ann Bee domestic goals", "Ann Bee's top-flight goals", "Ann Bee goals in the top division", "Ann Bee legue goals", "Ann Bee goals across the leagues", "Ann Bee goals, not counting Europe",
    "Ann Bee goals in all competitions, but not the Champions League", "Ann Bee goals in England", "Ann Bee domestc goals", "Ann Bee goals in the big five",
])
def test_other_words_for_the_league_leave_it_to_the_ai(ask, cup, question):
    assert "4 goals this season in the league" in ask({**GOALS, "competition": "league"}, question)["headline"]


def test_a_club_record_asked_for_in_points_keeps_the_league(ask, cup):
    assert "this season in the league" in ask({**RECORD, "stat": "points", "competition": "league"}, "How many points have PSV got this season?")["headline"]


def test_a_competition_the_ai_reads_in_the_question_is_left_alone(ask, cup):
    assert "2 goals this season in the Premier League" in ask({**GOALS, "competition": "eng.1"}, "Ann Bee goals in England")["headline"]


def test_a_comparison_adds_up_the_leagues_and_not_all_competitions(ask, cup):
    proof = ask({**PAIR, "competition": "league"}, "Compare Ann Bee and Cy Dee league goals")["proof"]
    assert [(r["competition"], r["goals"]) for r in proof if r["player"] == "Ann Bee"] == [("Premier League", 2), ("La Liga", 2), ("All leagues", 4)]


def test_nothing_in_the_league_is_a_plain_sentence(ask):
    assert ask({**TOP, "team": "Manchester United", "competition": "league"}, "Man Utd top league scorer")["message"] == "No goals recorded for Manchester United this season in the league yet."


def test_a_table_and_a_rate_ranking_need_one_competition(ask):
    assert ask(q("competition_table", competition="league"), "Show me the league table")["message"] == 'Please name a competition, for example "Show me the Premier League table".'
    assert not computed(ask)
    ask(q("rate_ranking", stat="goals_per90", competition="league", limit=10), "Best goals per 90 in the league")
    assert computed(ask)


@pytest.mark.usefixtures("read_by_ai")
def test_the_ai_is_told_what_league_means_on_both_routes(ask):
    ask(q("none"), "Ann Bee league shots this season")
    told = {system for system, _ in ask.ai.sent}
    assert {answer.PICK, answer.COMPUTE} <= told
    assert all("five domestic leagues (eng.1, esp.1, ger.1, ita.1, fra.1) and never the Champions League" in system for system in told)


# The seasons the fan meant. None of these wordings is in a word list in the code.

WHOLE_TOTALS = [
    "How many goals did Ann Bee score altogether for Ajax?", "Ann Bee goals over her whole spell at Ajax", "Ann Bee's complete goal tally for Ajax",
    "Add up everything Ann Bee scored for Ajax",
]
HERS = "select player, sum(goals) as goals from player_matches_ai where player = 'Ann Bee'{} group by player_id, player"
BOTH_CLUBS = "select team, sum(goals) as goals from player_matches_ai where player = 'Ann Bee'{} group by team order by goals desc"


@pytest.fixture
def ask_sql(ask, conn):
    """Asks a question that gets a Computed Answer, with each reply as (what the AI says of the seasons, its query)."""
    def post(question, *tries, headline="{1.goals} goals", repair=""):
        for view in ("player_matches_ai", "player_seasons_ai"):
            conn.execute(f"refresh materialized view {view}")
        app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: conn.execute(sql).fetchall()
        return ask({**q("none"), "computed": [{"seasons": seasons, "sql": sql, "headline": headline} for seasons, sql in tries], "repair": repair}, question)

    post.problems = lambda: [json.loads(sent).get("problem") for system, sent in ask.ai.sent if system == answer.COMPUTE][1:]
    return post


@pytest.mark.parametrize("question, season", [*[(question, "every") for question in WHOLE_TOTALS], *[(question, None) for question in WHOLE_TOTALS if "spell" not in question]])
def test_a_total_for_a_club_he_has_left_covers_every_season(ask, question, season):
    body = ask({**GOALS, "team": "Ajax", "season": season}, question)
    assert body["headline"] == "Ann Bee (PSV): 4 goals for Ajax in the last five seasons"
    assert "Seasons: 2022/23 to 2026/27" in body["assumptions"] and not computed(ask)


def test_a_whole_total_for_his_present_club_covers_every_season(ask):
    assert "7 goals for PSV in the last five seasons" in ask({**GOALS, "team": "PSV", "season": "every"}, "How many goals did Ann Bee score altogether for PSV?")["headline"]


@pytest.mark.parametrize("season", ["every", "this", None])
def test_a_season_the_question_names_wins_over_the_ai(ask, season):
    assert "3 goals in 2025/26" in ask({**GOALS, "season": season}, "Ann Bee goals altogether in 2025/26")["headline"]
    assert ask({**GOALS, "team": "Ajax", "season": season}, "Ann Bee goals for Ajax this season")["message"] == "Ann Bee has no appearances for Ajax this season yet."


@pytest.mark.parametrize("question, seasons", [*[(question, "every") for question in WHOLE_TOTALS], *[(question, None) for question in WHOLE_TOTALS if "spell" not in question]])
def test_a_computed_total_for_a_club_he_has_left_covers_every_season(ask_sql, question, seasons):
    body = ask_sql(question, (seasons, HERS.format(" and team = 'Ajax'")))
    assert (body["headline"], ask_sql.problems()) == ("Since 2022/23, 4 goals", [])
    assert "Seasons: 2022/23 to 2026/27" in body["assumptions"]


@pytest.mark.usefixtures("read_by_ai")
def test_a_computed_whole_total_is_never_this_seasons(ask_sql):
    question, this, whole = "How many goals did Ann Bee score altogether for PSV?", HERS.format(" and team = 'PSV' and season = 2026"), HERS.format(" and team = 'PSV'")
    assert ask_sql(question, ("every", whole))["headline"] == "Since 2022/23, 7 goals" and not ask_sql.problems()
    assert ask_sql(question, ("every", this), ("every", whole))["headline"] == "Since 2022/23, 7 goals"
    assert "leaves out 2022, 2023, 2024, 2025" in ask_sql.problems()[0]
    assert ask_sql(question, ("every", this))["message"] == answer.COULDNT_VERIFY
    # The club he plays for is named, so every season counts also if the AI says "not said".
    assert ask_sql(question, (None, whole))["headline"] == "Since 2022/23, 7 goals" and not ask_sql.problems()
    # Without a club its query and "not said" don't agree, so it is asked which it is.
    assert ask_sql("Ann Bee goals", (None, whole), (None, this))["headline"] == "4 goals"
    assert 'set "seasons" to "every"' in ask_sql.problems()[0]


@pytest.mark.parametrize("seasons", ["every", None])
def test_a_comparison_of_his_two_clubs_covers_every_season(ask_sql, seasons):
    question = "Did Ann Bee score more for PSV or Ajax?"
    body = ask_sql(question, (seasons, BOTH_CLUBS.format(" and season = 2026")), (seasons, BOTH_CLUBS.format("")))
    assert [(r["team"], r["goals"]) for r in body["proof"]] == [("PSV", 7), ("Ajax", 4)]
    assert "leaves out 2022, 2023, 2024, 2025" in ask_sql.problems()[0]


def test_a_named_season_wins_over_the_ai_in_a_computed_answer(ask_sql):
    last = HERS.format(" and season = 2025")
    assert ask_sql("Ann Bee goals altogether in 2025/26", ("every", HERS.format("")), ("every", last))["headline"] == "3 goals"
    assert "season 2025" in ask_sql.problems()[0]
    assert ask_sql("Ann Bee goals in 2025", ([2025], HERS.format(" and season in (2024, 2026)")), ([2025], last))["headline"] == "3 goals"


@pytest.mark.parametrize("where, whole", [
    (" and season >= 2022", True), (" and season between 2022 and 2026", True), (" and season in (2022, 2023, 2024, 2025, 2026)", True),
    (" and season > 2026 - 1", False), (" and season in (2025, 2026)", False), (" and season <> 2024", False), (" and not season = 2024", False),
])
def test_every_way_of_leaving_out_a_season_is_seen(ask_sql, where, whole):
    ask_sql("Ann Bee's complete goal tally", ("every", HERS.format(where)))
    assert bool(ask_sql.problems()) is not whole


@pytest.mark.parametrize("sql, whole", [
    ("select sum(goals) as goals from (select * from player_matches_ai where player = 'Ann Bee' and season = 2026) m", False),
    ("with m as (select * from player_matches_ai where player = 'Ann Bee') select sum(goals) as goals from m where season = 2026", False),
    ("select (select sum(goals) from player_matches_ai where player = 'Ann Bee' and season = 2026) as goals", False),
    ("select 'PSV' as team, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' and season = 2026 union all select 'Ajax', 4", False),
    ("select season, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by season order by goals desc fetch first 1 rows with ties", True),
])
def test_the_seasons_are_read_from_the_whole_query(ask_sql, sql, whole):
    ask_sql("Ann Bee's complete goal tally", ("every", sql), headline="Done")
    assert bool(ask_sql.problems()) is not whole


def test_a_date_or_a_range_needs_no_season(ask_sql):
    for question, where in (("Ann Bee goals since 2025/26", " and season >= 2025"), ("Ann Bee goals for Ajax in November", " and team = 'Ajax' and extract(month from match_date) = 11"),
                            ("Ann Bee goals against Ajax the other day", " and opponent = 'Ajax' and season = 2026 and match_date >= '2026-11-05'")):
        assert "headline" in ask_sql(question, (None, HERS.format(where))) and not ask_sql.problems()


def test_someone_else_at_the_club_now_does_not_make_it_every_season(ask_sql):
    sql = "select player, sum(goals) as goals from player_matches_ai where (player = 'Ann Bee' or player = 'Cy Dee' and team = 'Ajax') and season = 2026 group by player_id, player order by player"
    assert "headline" in ask_sql("Ann Bee goals and those of Cy Dee at Ajax", (None, sql)) and not ask_sql.problems()


def test_the_ai_is_told_what_every_season_means_on_both_routes():
    assert answer.EVERY in answer.PICK and answer.EVERY in answer.COMPUTE
    assert "seasons" in answer.Computed.model_json_schema()["required"]


def test_this_season_from_the_ai_is_this_season_also_for_a_club_he_has_left(ask):
    assert ask({**GOALS, "team": "Ajax", "season": "this"}, "Ann Bee goals for Ajax this campaign")["message"] == "Ann Bee has no appearances for Ajax this season yet."


@pytest.mark.parametrize("question, sql, headline", [
    ("Ann Bee goals against Ajax this campaign", HERS.format(" and opponent = 'Ajax' and season = 2026"), "3 goals"),
    ("Who scored in the last match between PSV and Ajax?",
     "select player, goals from player_matches_ai where team = 'PSV' and opponent = 'Ajax' and season = 2026 and goals > 0 order by match_date desc fetch first 1 rows only", "1 goal"),
])
def test_this_season_from_the_ai_is_a_season_named_in_a_computed_answer(ask_sql, question, sql, headline):
    assert (ask_sql(question, ([2026], sql)).get("headline"), ask_sql.problems()) == (headline, [])


def test_a_computed_answer_covers_this_season_only_when_the_ai_says_so(ask_sql):
    against = HERS.format(" and opponent = 'Ajax'{}")
    assert ask_sql("Ann Bee goals against Ajax this campaign", ([2026], against.format("")), ([2026], against.format(" and season = 2026")))["headline"] == "3 goals"
    assert "season 2026" in ask_sql.problems()[0]


BOTH_PLAYERS = "select player, sum(goals) as goals from player_matches_ai where player in ('Ann Bee', 'Cy Dee') and team = 'Ajax'{} group by player_id, player order by goals desc"


def test_one_of_two_players_has_left_the_club_both_played_for(ask_sql):
    body = ask_sql("Who scored more for Ajax, Ann Bee or Cy Dee?", (None, BOTH_PLAYERS.format(" and season = 2026")), (None, BOTH_PLAYERS.format("")))
    assert [(r["player"], r["goals"]) for r in body["proof"]] == [("Ann Bee", 4), ("Cy Dee", 2)]
    assert "leaves out 2022, 2023, 2024, 2025" in ask_sql.problems()[0]


@pytest.mark.parametrize("where, whole", [
    (" and season = (select max(season) from player_matches_ai)", False),
    (" and season < (select max(season) from player_matches_ai)", False),
    (" and season >= (select min(season) from player_matches_ai where season >= 2022)", True),
    (" and match_id in (select match_id from player_matches_ai where season = 2026)", False),
    (" and season in (select season from player_seasons_ai where season > 2024)", False),
    (" and match_id in (select match_id from player_matches_ai where opponent = 'Ajax')", True),
    (" and player_id in (select player_id from player_seasons_ai where season = 2026)", True),
])
def test_a_season_left_out_through_another_query_is_seen(ask_sql, where, whole):
    ask_sql("Ann Bee's complete goal tally", ("every", HERS.format(where)))
    assert bool(ask_sql.problems()) is not whole


@pytest.mark.usefixtures("read_by_ai")
def test_more_than_this_season_is_seen_when_no_season_was_meant(ask_sql):
    this = HERS.format(" and season = 2026")
    assert ask_sql("Ann Bee goals", (None, HERS.format(" and season >= 2024")), (None, this))["headline"] == "4 goals"
    assert "season 2026" in ask_sql.problems()[0]


@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("sql", [
    HERS.format(" and season = (select max(season) from player_matches_ai)"),
    HERS.format(" and season >= 2026"),
    "with m as (select * from player_matches_ai where season >= 2024) select sum(goals) as goals from m where player = 'Ann Bee' and season = 2026",
    "select sum(m.goals) as goals from player_matches_ai m join (select distinct player_id from player_seasons_ai where player = 'Ann Bee') p on p.player_id = m.player_id where m.season = 2026",
])
def test_every_way_of_taking_only_this_season_is_right(ask_sql, sql):
    assert (ask_sql("Ann Bee goals", (None, sql)).get("headline"), ask_sql.problems()) == ("4 goals", [])


@pytest.mark.parametrize("players, right", [
    ("player = 'Ann Bee' or player = 'Ann B'", True), ("player in ('Ann Bee', 'Ann B')", True), ("player = 'Ann Bee' or player = 'Cy Dee'", False),
])
def test_two_spellings_of_one_player_are_one_player(ask_sql, players, right):
    ask_sql("Ann Bee and Cy Dee matches this season" if not right else "Ann Bee matches this season", ([2026], f"select count(*) as goals from player_matches_ai where ({players}) and season = 2026"))
    assert bool(ask_sql.problems()) is not right


# A season the app doesn't have

def test_a_season_the_app_does_not_have_is_said_before_any_pick_or_ai_call(ask, conn):
    client, asks = TestClient(app), lambda: conn.execute("select count(*) as n from asks").fetchone()["n"]
    ask(GOALS, "Ann Bee goals")
    ask.ai.sent.clear()
    before = asks()
    body = client.post("/api/ask", json={"question": "Bee goals for Man Utd in 2007/08"}).json()
    assert body.pop("question_id") and body == {"message": "I don't have 2007/08. My data covers 2022/23 to 2026/27."}
    row = conn.execute("select * from questions order by id desc limit 1").fetchone()
    assert (row["answer_status"], row["cost_usd"], row["model"], asks() - before, ask.ai.sent) == ("no data", 0, None, 1, [])


@pytest.mark.parametrize("question, season", [
    ("Bee goals in 07/08", "2007/08"), ("Bee goals in 2007-08", "2007/08"), ("Bee goals in 2007/2008", "2007/08"), ("Bee goals in 1998/99", "1998/99"), ("Bee goals in 98/99", "1998/99"),
    ("Bee goals in 1999/2000", "1999/00"), ("Bee goals in 10/11", "2010/11"), ("Bee goals in 2030/31", "2030/31"), ("Bee goals altogether in 2019/20", "2019/20"),
    ("Bee goals in 2018/19 and 2019/20", "2018/19, 2019/20"), ("Bee goals between 2018/19 and 2020/21", "2018/19, 2020/21"), ("Bee goals before 2019/20", "2019/20"), ("Bee goals since 2030/31", "2030/31"),
])
def test_every_way_of_writing_a_season_the_app_does_not_have(ask, question, season):
    assert ask(GOALS, question)["message"] == f"I don't have {season}. My data covers 2022/23 to 2026/27."
    assert ask.ai.sent == []


@pytest.mark.parametrize("question, season", [
    ("Ann Bee goals in 2007", 2007), ("Ann Bee goals in 2007", "this"), ("Ann Bee goals in 2007", None), ("Ann Bee goals 2007", 2007), ("Ann Bee goals in the 2007 season", 2007),
])
def test_a_bare_year_the_app_does_not_have_is_caught_after_the_ai_has_read_it(ask, conn, question, season):
    assert ask({**GOALS, "season": season}, question)["message"] == "I don't have 2007/08. My data covers 2022/23 to 2026/27."
    assert [system for system, _ in ask.ai.sent] == [answer.PICK]
    assert conn.execute("select answer_status as s from questions order by id desc limit 1").fetchone()["s"] == "no data"


def test_a_year_only_the_ai_can_read_is_caught_too(ask):
    assert ask({**GOALS, "season": 1998}, "Ann Bee goals in the year France won it")["message"].startswith("I don't have 1998/99.")
    assert ask({**GOALS, "season": 2021}, "Ann Bee goals the season before 2022/23")["message"].startswith("I don't have 2021/22.")
    assert ask({**GOALS, "season": 2007}, "Ann Bee goals from 2007/08")["message"].startswith("I don't have 2007/08.")


@pytest.mark.parametrize("seasons", [[2007], [2026], None])
def test_a_bare_year_is_caught_in_a_computed_answer(ask_sql, conn, seasons):
    body = ask_sql("Ann Bee goals as a starter in 2007", (seasons, HERS.format(" and season = 2026")))
    assert body["message"] == "I don't have 2007/08. My data covers 2022/23 to 2026/27."
    assert conn.execute("select answer_status as s from questions order by id desc limit 1").fetchone()["s"] == "no data"


def test_a_date_or_a_number_is_not_a_season(ask, ask_sql):
    for question in ("Ann Bee goals on 10/11", "Ann Bee goals on Saturday 10/11", "Ann Bee goals on 05/11/2025"):
        ask(GOALS, question)
        assert computed(ask)
    for question in ("Did Ann Bee play over 2000 minutes?", "Goals for Ann Bee in January 2027", "Ann Bee goals in 2027"):
        assert "headline" in ask_sql(question, (None, HERS.format(" and season = 2026")))
    assert "goals this season" in ask({**RECORD, "query": "player_season_stat", "team": None, "player": "Ann Bee", "stat": "goals"}, "Como 1907 were beaten, Ann Bee goals")["headline"]


@pytest.mark.parametrize("question", ["Ann Bee goals since 2019/20", "Ann Bee goals since the 2019/20 season", "Ann Bee goals since 2019", "Ann Bee goals since joining in 1998"])
def test_since_a_season_before_the_data_covers_every_season_there_is(ask_sql, question):
    body = ask_sql(question, (None, HERS.format(" and season = 2026")), ([2019], HERS.format("")))
    assert (body["headline"], body["coverage_note"]) == ("Since 2022/23, 11 goals", "The data covers 2022/23 to 2026/27 only.")
    assert "leaves out 2022, 2023, 2024, 2025" in ask_sql.problems()[0]


@pytest.mark.parametrize("question, seasons", [
    ("Ann Bee goals in 2019/20 and 2025/26", [2019, 2025]), ("Ann Bee goals in 2019 and 2025", [2019, 2025]), ("Ann Bee goals last season and in 2019/20", None),
])
def test_only_the_seasons_the_app_has_are_answered_with_a_note(ask_sql, question, seasons):
    sql = HERS.replace("sum(goals)", "min(season) as season, sum(goals)").format(" and season = 2025")
    body = ask_sql(question, (seasons, sql), headline="{1.goals} goals in {1.season}")
    assert (body["headline"], body["coverage_note"]) == ("3 goals in 2025/26", "The data covers 2022/23 to 2026/27 only.")


@pytest.mark.parametrize("question", ["Ann Bee goals from 2019/20 to 2025/26", "Ann Bee goals from 2019/20 onwards", "Ann Bee goals between 2019/20 and now", "Ann Bee goals until 2030/31", "Ann Bee goals after 2019/20",
                                      "Ann Bee goals 2021/22 season to date"])
def test_a_range_that_reaches_the_data_is_still_answered(ask_sql, question):
    assert ask_sql(question, (None, HERS.format("")))["headline"].endswith("11 goals")


@pytest.mark.parametrize("question, seasons", [
    ("Ann Bee goals from the 2019/20 season onwards", list(range(2019, 2027))), ("Ann Bee goals from the 2019/20 season onwards", list(range(2022, 2027))),
    ("Ann Bee goals from the 2019/20 season onwards", "every"), ("Ann Bee goals from the 2019/20 season", list(range(2019, 2027))), ("Ann Bee goals starting in 2019/20", list(range(2019, 2027))),
])
def test_a_range_is_answered_when_the_ai_lists_a_season_the_app_has(ask_sql, question, seasons):
    body = ask_sql(question, (seasons, HERS.format("")))
    assert (body["headline"], body["coverage_note"]) == ("Since 2022/23, 11 goals", "The data covers 2022/23 to 2026/27 only.")


def test_a_number_of_games_is_not_a_season(ask):
    assert "11 goals in his last 7 games" in ask(q("player_recent_form", player="Ann Bee", stat="goals", games=11), "Ann Bee goals in his last 10/11 games")["headline"]
    assert "3 goals in 2025/26" in ask(GOALS, "Ann Bee goals in 2025/26 games")["headline"]


def test_a_verified_query_never_gets_a_season_the_app_does_not_have(ask):
    ask({**GOALS, "season": 2019}, "Ann Bee goals in 2019/20 and last term")
    assert computed(ask)
