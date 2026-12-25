import json

import pytest
from fastapi.testclient import TestClient

from app import answer, db
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI, post_picking

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
PSV, AJAX = ("801", "PSV"), ("802", "Ajax")


def q(query, **blanks):
    return {**BLANK, "query": query, **blanks}


def play(conn, number, day, home, away, score, players, competition="eng.1", season=2026):
    match = {
        "id": f"8{number}", "competition": competition, "season": season, "kickoff": f"{season}-11-{day:02}T15:00Z",
        "home_team_id": home[0], "away_team_id": away[0], "home_score": score[0], "away_score": score[1],
        "home_shootout": None, "away_shootout": None,
    }
    db.save_match(conn, match, [home, away], [
        {"player_id": pid, "player_name": name, "team_id": team[0], "started": True, "stats": {"totalGoals": goals, "goalAssists": assists}}
        for pid, name, team, goals, assists in players
    ])


@pytest.fixture
def ask(conn):
    conn.execute("savepoint test_card")
    play(conn, 1, 1, PSV, AJAX, (3, 1), [("x1", "Ann Bee", PSV, 2, 1), ("x2", "Cy Dee", AJAX, 1, 0)])
    play(conn, 2, 5, AJAX, PSV, (0, 0), [("x1", "Ann Bee", PSV, 0, 0), ("x2", "Cy Dee", AJAX, 0, 0)])
    play(conn, 3, 9, PSV, AJAX, (1, 2), [("x1", "Ann Bee", PSV, 1, 0), ("x2", "Cy Dee", AJAX, 0, 2)], "esp.1")
    app.dependency_overrides[get_conn] = lambda: conn

    def post(request, /, question=None, **extra):
        question = question or " and ".join(request[k] for k in ("player", "team", "opponent") if request[k]) or "Q"
        run_sql = extra.pop("run_sql", None)
        post.ai = StandInAI(lambda *_: request, extra.pop("rewrites", None))
        app.dependency_overrides[get_client] = lambda: post.ai
        app.dependency_overrides[get_run_sql] = lambda: run_sql
        return post_picking(TestClient(app), {"question": question, **extra}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_card")


def test_a_player_season_card_has_one_big_number_and_the_split(ask):
    card = ask(q("player_season_stat", player="Ann Bee", stat="goals"))["card"]
    assert (card["number"], card["unit"], card["tab"]) == (3, "goals", "Bee goals")
    assert card["say"] == "Ann Bee has 3 goals this season."
    assert card["line"] == "In 3 games. 2 in the Premier League, 1 in La Liga. League and Champions League games only."


def test_a_recent_form_card_shows_each_game_oldest_first(ask):
    card = ask(q("player_recent_form", player="Cy Dee", stat="goals_and_assists", games=3))["card"]
    assert (card["number"], card["unit"]) == (3, "goals and assists")
    assert card["say"] == "Cy Dee has 1 goal and 2 assists in his last 3 games."
    assert [(g["value"], g["name"], g["note"], g["hit"]) for g in card["strip"]] == [
        (1, "PSV", "1-3", True), (0, "PSV", "0-0", False), (2, "PSV", "2-1", True),
    ]


def test_goals_and_assists_this_season_are_two_separate_counts(ask):
    body = ask(q("player_season_stat", player="Ann Bee", stat="goals_and_assists"))
    assert body["headline"] == "Ann Bee (PSV): 3 goals and 1 assist this season (2 goals and 1 assist Premier League, 1 goal and 0 assists La Liga)"
    assert [(r["goals"], r["assists"]) for r in body["proof"]] == [(1, 0), (0, 0), (2, 1)]
    card = body["card"]
    assert (card["number"], card["unit"], card["say"]) == (4, "goals and assists", "Ann Bee has 3 goals and 1 assist this season.")
    assert card["line"] == "In 3 games. 2 goals and 1 assist in the Premier League, 1 goal and no assists in La Liga. League and Champions League games only."


def test_a_club_record_for_one_competition_counts_only_that_one(ask):
    body = ask(q("team_season_record", team="PSV", competition="esp.1"), "How many clean sheets have PSV kept in La Liga?")
    assert body["headline"] == "PSV: 0 wins, 0 draws and 1 loss, 1 goal for and 2 against, 0 clean sheets this season in La Liga"
    assert [r["competition"] for r in body["proof"]] == ["La Liga"]
    assert "All competitions" not in body["assumptions"]
    assert (body["card"]["number"], body["card"]["unit"], body["card"]["say"]) == (0, "clean sheets", "PSV have kept no clean sheets this season in La Liga.")
    card = ask(q("team_season_record", team="PSV", competition="esp.1"))["card"]
    assert (card["say"], card["line"]) == ("PSV have no wins, no draws and 1 loss this season in La Liga.", "1 goal for and 2 against, no clean sheets.")
    assert ask(q("team_season_record", team="PSV", competition="ita.1"))["message"] == "PSV has no matches this season in Serie A yet."


@pytest.mark.parametrize("question", [
    "How many penalties has Haaland scored?", "Who has missed the most penalties?", "Penalties won by Saka", "pens taken by Kane this season", "Who scores the most penalty goals?",
    "How many goals has Kane scored on penalties?", "Most goals by penalty this season", "Spot kicks taken by Palmer", "Which player has won the most penalties?",
])
def test_penalty_questions_are_declined_without_asking_the_ai(ask, question):
    body = ask(q("player_season_stat", player="Ann Bee", stat="goals"), question)
    assert body["message"] == "I don't have penalty goals or misses, only total goals."
    assert ask.ai.sent == []


@pytest.mark.parametrize("question", ["Which matches have PSV won on penalties?", "PSV penalty shootouts", "When did PSV last go to penalties?", "Which teams won after extra time and penalties?",
    "Did PSV lose in penalties?", "Which finals needed penalties?", "Who scored penalties in the shoot out?", "PSV beat Ajax in extra time or penalties", "PSV goals from outside the penalty area"])
def test_a_match_won_on_penalties_is_not_a_penalty_question(ask, question):
    assert ask(q("team_recent_form", team="PSV", games=5), question, run_sql=lambda sql, timeout_ms: []).get("message") != answer.NO_PENALTIES


def test_zero_and_one_read_naturally(ask):
    assert ask(q("player_recent_form", player="Cy Dee", stat="goals", games=1))["card"]["say"] == "Cy Dee has no goals in his last game."


def test_a_stat_we_do_not_have_shows_no_number(ask):
    card = ask(q("player_season_stat", player="Ann Bee", stat="xg"))["card"]
    assert "number" not in card
    assert card["say"] == "Ann Bee's xG isn't available this season."


def test_a_missing_value_is_never_shown_as_a_code(ask, conn):
    db.save_detailed(conn, "83", {"x1": {"expectedGoals": 0.5}})
    season = ask(q("player_season_stat", player="Ann Bee", stat="xg"))["card"]
    assert season["line"] == "In 3 games. Not available in the Premier League, 0.5 in La Liga. League and Champions League games only."
    recent = ask(q("player_recent_form", player="Ann Bee", stat="xg", games=3))["card"]
    assert [(g["value"], g["note"]) for g in recent["strip"]][0] == ("–", "3-1, not available")
    assert "n/a" not in json.dumps(recent)


def test_fewer_games_than_asked_for_is_said_in_the_headline_and_the_card(ask):
    body = ask(q("player_recent_form", player="Ann Bee", stat="goals", games=5))
    assert body["headline"] == "Ann Bee (PSV): 3 goals in his last 3 games (only 3 in the last five seasons)"
    card = body["card"]
    assert (card["tab"], card["say"], card["line"]) == ("Bee goals, last 3", "Ann Bee has 3 goals in his last 3 games.", "Only 3 in the last five seasons. League and Champions League games only.")


def test_a_stat_known_for_only_some_games_says_how_many(ask, conn):
    db.save_detailed(conn, "81", {"x1": {"totalShots": 1}})
    recent = ask(q("player_recent_form", player="Ann Bee", stat="shots", games=3))
    assert recent["headline"] == "Ann Bee (PSV): 1 shots from 1 of his last 3 games"
    assert recent["summary"] == "Most shots in a game: 1, against Ajax (H) on 2026-11-01."
    assert (recent["card"]["number"], recent["card"]["unit"], recent["card"]["say"]) == (1, "shot", "Ann Bee has 1 shot from 1 of his last 3 games.")
    season = ask(q("player_season_stat", player="Ann Bee", stat="shots"))
    assert season["headline"] == "Ann Bee (PSV): 1 shots from 1 of 3 games this season (1 Premier League, n/a La Liga)"
    assert (season["card"]["say"], season["card"]["line"]) == ("Ann Bee has 1 shot from 1 of 3 games this season.", "In 3 games. 1 in the Premier League, not available in La Liga. League and Champions League games only.")


def test_recent_games_without_the_stat_show_no_number(ask):
    body = ask(q("player_recent_form", player="Ann Bee", stat="xg", games=5))
    assert body["headline"] == "Ann Bee (PSV): xG is n/a for his last 3 games (only 3 in the last five seasons)"
    assert body["summary"] is None
    card = body["card"]
    assert (card["say"], card["line"]) == ("Ann Bee's xG isn't available for his last 3 games.", "Only 3 in the last five seasons. League and Champions League games only.")
    assert "number" not in card and "strip" not in card


def test_a_player_comparison_over_every_season_adds_up_each_player(ask, conn):
    play(conn, 4, 1, PSV, AJAX, (5, 0), [("x1", "Ann Bee", PSV, 5, 0), ("x2", "Cy Dee", AJAX, 0, 0)], season=2025)
    pair = ask(q("player_comparison", player="Ann Bee", opponent="Cy Dee", stat="goals_and_assists", season="every"))
    assert pair["headline"] == "Ann Bee (PSV): 8 goals and 1 assist; Cy Dee (Ajax): 1 goal and 2 assists in the last five seasons"
    assert pair["summary"] == "Ann Bee has more goals; Cy Dee has more assists."
    assert [(r["player"], r["season"], r["goals"], r["assists"]) for r in pair["proof"]] == [
        ("Ann Bee", "2025/26", 5, 0), ("Ann Bee", "2026/27", 3, 1), ("Ann Bee", "All seasons", 8, 1),
        ("Cy Dee", "2025/26", 0, 0), ("Cy Dee", "2026/27", 1, 2), ("Cy Dee", "All seasons", 1, 2),
    ]
    assert (pair["card"]["say"], pair["card"]["versus"]) == ("Ann Bee has more goals and assists in the last five seasons.", [{"name": "Ann Bee", "value": 9}, {"name": "Cy Dee", "value": 3}])


def test_an_empty_table_says_it_is_not_available(ask, conn):
    db.save_standings(conn, "esp.1", {"season": 2026, "groups": []})
    assert ask(q("competition_table", competition="esp.1"))["message"] == "No table for La Liga has been loaded yet."


def test_team_cards(ask):
    form = ask(q("team_recent_form", team="PSV", games=3))["card"]
    assert (form["number"], form["unit"], form["tab"]) == (1, "win", "PSV")
    assert form["say"] == "PSV have 1 win, 1 draw and 1 loss in their last 3 matches."
    assert [g["value"] for g in form["strip"]] == ["Won", "Drew", "Lost"]
    record = ask(q("team_season_record", team="PSV"))["card"]
    assert record["say"] == "PSV have 1 win, 1 draw and 1 loss this season."
    assert record["line"] == "4 goals for and 3 against, 1 clean sheet. League and Champions League games only."
    sheets = ask(q("team_season_record", team="PSV"), "How many clean sheets have PSV kept?")["card"]
    assert (sheets["number"], sheets["unit"], sheets["say"]) == (1, "clean sheet", "PSV have kept 1 clean sheet this season.")


def test_comparison_and_head_to_head_cards_put_two_numbers_side_by_side(ask):
    card = ask(q("player_comparison", player="Ann Bee", opponent="Cy Dee", stat="goals"))["card"]
    assert card["versus"] == [{"name": "Ann Bee", "value": 3}, {"name": "Cy Dee", "value": 1}]
    assert card["say"] == "Ann Bee has more goals this season."
    level = ask(q("player_comparison", player="Ann Bee", opponent="Cy Dee", stat="goals_and_assists"))["card"]
    assert [v["value"] for v in level["versus"]] == [4, 3]
    assert level["line"] == "Ann Bee: 3 goals and 1 assist. Cy Dee: 1 goal and 2 assists. League and Champions League games only."
    meetings = ask(q("head_to_head", team="PSV", opponent="Ajax", games=3))["card"]
    assert meetings["versus"] == [{"name": "PSV", "value": 1}, {"name": "Ajax", "value": 1}]
    assert meetings["say"] == "PSV and Ajax are level in their last 3 meetings."
    assert [g["value"] for g in meetings["strip"]] == ["3-1", "0-0", "1-2"]


def test_one_meeting_and_one_competition_read_naturally(ask):
    pair = ask(q("player_comparison", player="Ann Bee", opponent="Cy Dee", stat="goals", competition="esp.1"))["card"]
    assert pair["say"] == "Ann Bee has more goals this season in La Liga."
    assert ask(q("head_to_head", team="PSV", opponent="Ajax", games=1))["card"]["say"] == "Ajax won their last meeting."
    assert ask(q("player_season_stat", player="Ann Bee", stat="goals", competition="esp.1"))["card"]["say"] == "Ann Bee has 1 goal this season in La Liga."


def test_top_players_card_names_the_leader(ask):
    card = ask(q("top_players", stat="goals", competition="esp.1", limit=5))["card"]
    assert (card["number"], card["unit"], card["say"]) == (1, "goal", "Ann Bee leads La Liga with 1 goal this season.")
    assert card["bars"] == [{"name": "Ann Bee", "value": 1}]


def test_a_computed_answer_gets_a_big_number_only_when_it_has_one(ask):
    computed = {**q("none"), "computed": [{"sql": "select player, goals from player_matches_ai where opponent = 'Ajax' and season = 2026", "headline": "Ann Bee has {1.goals} goals against Ajax"}]}
    card = ask(computed, "Ann Bee goals against Ajax this season", run_sql=lambda sql, timeout_ms: [{"player": "Ann Bee", "goals": 3}])["card"]
    assert (card["number"], card["unit"], card["say"]) == (3, "goals", "Ann Bee has 3 goals against Ajax.")


@pytest.mark.usefixtures("read_by_ai")
def test_a_computed_answer_about_two_numbers_has_no_big_number(ask):
    computed = {**q("none"), "computed": [{"sql": "select player, goals, assists from player_seasons_ai where season = 2026", "headline": "Ann Bee has {1.goals} goals and {1.assists} assists"}]}
    card = ask(computed, "Ann Bee goals and assists this season", run_sql=lambda sql, timeout_ms: [{"player": "Ann Bee", "goals": 3, "assists": 2}])["card"]
    assert card == {"say": "Ann Bee has 3 goals and 2 assists.", "line": "In 2026/27. League and Champions League games only."}


@pytest.mark.parametrize("headline, number, unit", [
    ("Ann Bee ranks {1.n} in La Liga", None, None),
    ("Ann Bee scored {1.n} against Ajax", None, None),
    ("Ann Bee had {1.n} shots on target against Ajax", 3, "shots on target"),
    ("Ann Bee ranks {1.n} among qualified players", None, None),
    ("Ann Bee ranks {1.n} overall", None, None),
    ("Ann Bee has {1.n} goals after coming on as a substitute", 3, "goals"),
    ("Ann Bee has {1.n} goals but no assists", 3, "goals"),
    ("Ann Bee has {1.n} goals and assists", 3, "goals and assists"),
    ("Ann Bee averages {1.n} goals per 90 this season", 3, "goals per 90"),
    ("Ann Bee has {1.n} Premier League goals", 3, "Premier League goals"),
])
def test_a_big_number_needs_a_unit_that_says_what_it_counts(ask, headline, number, unit):
    computed = {**q("none"), "computed": [{"sql": "select player, goals as n from player_seasons_ai where season = 2026", "headline": headline}]}
    card = ask(computed, "Ann Bee this season", run_sql=lambda sql, timeout_ms: [{"player": "Ann Bee", "n": 3}])["card"]
    assert (card.get("number"), card.get("unit")) == (number, unit)


def test_a_computed_answer_with_a_missing_value_has_no_big_number(ask):
    rows = [{"player": "Ann Bee", "xg": 3.2}, {"player": "Cy Dee", "xg": None}]
    computed = {**q("none"), "computed": [{"sql": "select player, xg from player_seasons_ai where season = 2026", "headline": "Ann Bee has {1.xg} xG and Cy Dee has {2.xg} xG"}]}
    assert ask(computed, "Ann Bee and Cy Dee xG this season", run_sql=lambda sql, timeout_ms: rows)["card"] == {"say": "Ann Bee has 3.2 xG and Cy Dee has unavailable xG.", "line": "In 2026/27. League and Champions League games only."}


def test_stored_examples_have_cards(ask, conn):
    answer.compute_examples(conn)
    assert all(e["answer"]["card"]["say"] for e in db.examples(conn))


def test_names_lists_players_and_teams_most_famous_first(ask, conn):
    db.refresh_ai_views(conn)
    response = TestClient(app).get("/api/names")
    assert "s-maxage" in response.headers["cache-control"]
    names = response.json()
    assert ["x1", "Ann Bee", "PSV"] in names and ["801", "PSV", None] in names
    assert names.index(["x1", "Ann Bee", "PSV"]) < names.index(["801", "PSV", None])


@pytest.fixture
def rios(conn, ask):
    play(conn, 4, 12, PSV, AJAX, (1, 0), [("x3", "Rio", PSV, 1, 0), ("x4", "Rio Ray", AJAX, 1, 0)], "esp.1")


def sent_players(ask, system):
    return next(json.loads(content) for name, content in ask.ai.sent if name == system)["found"]["players"]


def rio(name="Rio", query="player_season_stat"):
    return q(query, player=name, stat="goals")


def test_a_name_picked_while_typing_is_not_asked_about_again(ask, rios):
    body = ask(rio(), "Rio goals", chosen={"Rio": "x3"})
    assert body["headline"].startswith("Rio (PSV): 1 goal")


@pytest.mark.usefixtures("read_by_ai")
def test_a_picked_player_is_kept_when_the_ai_shortens_the_name(ask, rios):
    body = ask(rio(), "Rio Ray goals", chosen={"Rio Ray": "x4"})
    assert body["headline"].startswith("Rio Ray (Ajax): 1 goal")
    assert sent_players(ask, answer.PICK) == {"Rio Ray": ["Rio Ray (Ajax)"]}


def test_a_computed_answer_is_told_only_about_the_picked_player(ask, rios):
    computed = {**rio(query="none"), "computed": [{"sql": "select player, goals from player_seasons_ai where season = 2026", "headline": "{1.player} has {1.goals} goals"}]}
    ask(computed, "Rio Ray away goals", chosen={"Rio Ray": "x4"}, run_sql=lambda sql, timeout_ms: [{"player": "Rio Ray", "goals": 1}])
    assert sent_players(ask, answer.COMPUTE) == {"Rio Ray": ["Rio Ray (Ajax)"]}


def test_two_players_with_the_same_name_are_told_apart_by_their_id(ask, conn):
    play(conn, 7, 15, PSV, AJAX, (3, 0), [("v1", "Vitinha", PSV, 3, 0), ("v2", "Vitinha", AJAX, 0, 0)])
    computed = {**q("none"), "computed": [{"sql": "select player, goals from player_seasons_ai where season = 2026", "headline": "{1.player} has {1.goals} goals"}]}
    ask(computed, "Vitinha away goals", chosen={"Vitinha": "v2"}, run_sql=lambda sql, timeout_ms: [{"player": "Vitinha", "goals": 1}])
    assert sent_players(ask, answer.COMPUTE) == {"Vitinha": ["Vitinha (Ajax, player_id v2)"]}
