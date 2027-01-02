import copy
import json
import pathlib
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import answer, db, espn
from app.check_ai import CASES
from app.main import app, get_client, get_conn, get_run_sql
from app.verified import library
from tests.stand_in import StandInAI, post_picking

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CHAMPIONS = json.loads((FIXTURES / "champions" / "401915285.json").read_text())
DETAILED = FIXTURES / "detailed"
DETAILED_MATCHES = ["401878742", "401878753", "401879214", "401879218", "401879233"]
EXPECTED = {
    "Erling Haaland's goals in his last 5 games": "Erling Haaland (Manchester City): 5 goals in his last 5 games",
    "How many goals did Levi Colwill score in his last game?": "Levi Colwill (Chelsea): 1 goal in his last 1 game",
    "Pedro Neto's assists in his last game": "Pedro Neto (Chelsea): 2 assists in his last 1 game",
    "Phil Foden's goals and assists in his last 3 games": "Phil Foden (Manchester City): 0 goals and 0 assists in his last 3 games",
    "Erling Haaland's xG in his last 5 games": "Erling Haaland (Manchester City): 3.39 xG from 3 of his last 5 games",
    "How many minutes has Erling Haaland played in his last 5 games?": "Erling Haaland (Manchester City): 360 minutes from 4 of his last 5 games",
    "Erling Haaland's chances created in his last 5 games": "Erling Haaland (Manchester City): 2 chances created from 4 of his last 5 games",
    "Erling Haaland's expected assists in his last 5 games": "Erling Haaland (Manchester City): 0.06 xA from 3 of his last 5 games",
    "Enzo Fernández goals in his last 3 games": "Enzo Fernández (Manchester City): 0 goals in his last 3 games",
    "Levi Colwill goals in his last 5 games": "Levi Colwill (Chelsea): 1 goal in his last 1 game (only 1 in the last five seasons)",
    "Daniel James goals in his last 5 games": "Daniel James (Leeds United): 0 goals in his last 1 game (only 1 in the last five seasons)",
    "Nobodyatall goals in his last 5 games": answer.nobody("Nobodyatall"),
    "How many goals has Erling Haaland scored this season?": "Erling Haaland (Manchester City): 5 goals this season (4 Premier League, 1 Champions League)",
    "How many Champions League assists has Erling Haaland got this season?": "Erling Haaland (Manchester City): 0 assists this season in the Champions League",
    "Erling Haaland's xG this season": "Erling Haaland (Manchester City): 4.39 xG from 4 of 6 games this season (4.39 Premier League, n/a Champions League)",
    "How many assists has Pedro Neto got this season?": "Pedro Neto (Chelsea): 2 assists this season",
    "How has Manchester City performed in their last 5 games?": "Manchester City: 1 win, 3 draws and 1 loss in their last 5 matches",
    "How have Manchester City done in their last 2 matches?": "Manchester City: 0 wins, 1 draw and 1 loss in their last 2 matches",
    "How has Arsenal performed in their last 5 games?": "Arsenal: 0 wins, 1 draw and 0 losses in their last 1 match (only 1 in the last five seasons)",
    "What's Manchester City's win/loss record this season?": "Manchester City: 1 win, 4 draws and 1 loss, 10 goals for and 9 against, 1 clean sheet this season",
    "How many clean sheets has Arsenal kept this season?": "Arsenal: 0 wins, 1 draw and 0 losses, 2 goals for and 2 against, 0 clean sheets this season",
    "How many goals and assists has Erling Haaland got this season?": "Erling Haaland (Manchester City): 5 goals and 0 assists this season (4 goals and 0 assists Premier League, 1 goal and 0 assists Champions League)",
    "How many clean sheets have Manchester City kept in the Premier League?": "Manchester City: 1 win, 4 draws and 0 losses, 9 goals for and 7 against, 1 clean sheet this season in the Premier League",
    "Top 5 scorers in the Premier League": "Premier League, most goals this season: top 5 (11 players, as ties at the cut-off are included)",
    "Top 3 assist providers in the Premier League": "Premier League, most assists this season: top 3 (8 players, as ties at the cut-off are included)",
    "Who has scored the most goals in La Liga?": "No goals recorded in La Liga this season yet.",
    "Show me the Premier League table": "Premier League table",
    "Champions League standings": "Champions League table",
    "Show me the table": "Please name a competition, for example \"Show me the Premier League table\".",
    "Show the last 5 Manchester City vs Barcelona results": "Manchester City 0 wins, Barcelona 1 win and 0 draws in their last meeting (only 1 in the last five seasons)",
    "Arsenal vs Leeds United head to head": "Arsenal and Leeds United have not met in the covered competitions over the last five seasons.",
    "How many times have Manchester City beaten Leeds United?": "Manchester City 1 win, Leeds United 0 wins and 0 draws in their 1 meeting in the last five seasons",
    "Compare Erling Haaland and Phil Foden in goals and assists": "Erling Haaland (Manchester City): 5 goals and 0 assists; Phil Foden (Manchester City): 0 goals and 0 assists this season",
    "Who got more assists last season, Phil Foden or Erling Haaland?": "Phil Foden and Erling Haaland have no appearances in 2025/26.",
    "Erling Haaland's away goals this season": "Erling Haaland (Manchester City): 3 goals away from home this season (2 Premier League, 1 Champions League)",
    "How many goals does Erling Haaland have against Chelsea?": "Erling Haaland (Manchester City): 1 goal against Chelsea in the last five seasons",
    "How many goals has Erling Haaland scored for Manchester City this season?": "Erling Haaland (Manchester City): 5 goals for Manchester City this season (4 Premier League, 1 Champions League)",
    "How many goals did Erling Haaland manage during his whole time at Manchester City?": "Erling Haaland (Manchester City): 5 goals for Manchester City in the last five seasons",
    "Erling Haaland goals for Manchester City": "Erling Haaland (Manchester City): 5 goals for Manchester City in the last five seasons",
    "Erling Haaland minutes for Manchester City": "Erling Haaland (Manchester City): 450 minutes from 5 of 6 games for Manchester City this season (450 Premier League, n/a Champions League)",
    "How is Phil Foden doing at Manchester City?": "Phil Foden (Manchester City): 0 goals and 0 assists for Manchester City this season",
    "Is Erling Haaland scoring for Manchester City?": "Erling Haaland (Manchester City): 5 goals for Manchester City this season (4 Premier League, 1 Champions League)",
    "Phil Foden's assists, all added together": "Phil Foden (Manchester City): 0 assists in the last five seasons",
    "Phil Foden stats": "Phil Foden (Manchester City): 0 goals and 0 assists this season",
    "Erling Haaland stats this season": "Erling Haaland (Manchester City): 5 goals and 0 assists this season (4 goals and 0 assists Premier League, 1 goal and 0 assists Champions League)",
    "How many has Erling Haaland got this season?": "Erling Haaland (Manchester City): 5 goals this season (4 Premier League, 1 Champions League)",
    "How many has Phil Foden scored?": "Phil Foden (Manchester City): 0 goals this season",
    "Erling Haaland tally": "Erling Haaland (Manchester City): 5 goals this season (4 Premier League, 1 Champions League)",
    "Phil Foden assist stats": "Phil Foden (Manchester City): 0 assists this season",
    "Phil Foden's assists since 2023/24": answer.COULDNT_VERIFY,
    "Phil Foden assists": "Phil Foden (Manchester City): 0 assists this season",
    "Manchester City's record last season": "Manchester City has no matches in 2025/26.",
    "Manchester City's top scorer": "Manchester City, most goals this season: top 4",
    "Manchester City's last 5 Champions League games": "Manchester City: 0 wins, 0 draws and 1 loss in their last 1 match in the Champions League (only 1 in the last five seasons)",
    "Which Premier League team has the most clean sheets?": "Most clean sheets this season in the Premier League: Manchester City with 1",
    "Best defence in the Premier League this season": "Fewest goals conceded this season in the Premier League: Brentford and Fulham with 1",
    "Manchester City goals in each season": "Manchester City: goals in the last five seasons: 2022/23 n/a, 2023/24 n/a, 2024/25 n/a, 2025/26 n/a, 2026/27 10",
    "Manchester City's biggest win this season": "Manchester City's biggest win this season: Manchester City 2-0 Leeds United",
    "Highest-scoring matches in the Premier League": "The highest-scoring match in the last five seasons in the Premier League: Manchester City 3-3 Chelsea",
    "Manchester City's longest unbeaten run this season": "Manchester City's longest unbeaten run this season: 4 matches, from 21 Nov 2026 to 5 Dec 2026",
    "Compare Manchester City and Arsenal this season": "Manchester City: 1 win, 4 draws and 1 loss, 10 goals for and 9 against, 1 clean sheet; Arsenal: 0 wins, 1 draw and 0 losses, 2 goals for and 2 against, 0 clean sheets this season",
    "Who has got more league points this season, Manchester City or Arsenal?": "Manchester City: 7 points; Arsenal: 1 point this season in the league, before any points deductions",
    "Who has taken more points from matches they were losing at half-time, Manchester City or Arsenal?": answer.OUTSIDE_DATA,
    "How many points have Manchester City picked up this season?": "Manchester City: 7 points this season in the league, before any points deductions",
    "Which club has won the most points at home this season?": "Most points at home this season across the five leagues: Manchester City with 5, before any points deductions",
    "Which Premier League team has the most points?": "Premier League table",
    "Manchester City's points per game this season": answer.COULDNT_VERIFY,
    "Who won the last Manchester City v Arsenal match?": "Manchester City 0 wins, Arsenal 0 wins and 1 draw in their last meeting",
    "Manchester City vs Arsenal": "Manchester City 0 wins, Arsenal 0 wins and 1 draw in their last meeting (only 1 in the last five seasons)",
    "Erling Haaland's goals each season": "Erling Haaland (Manchester City): goals in the last five seasons: 2022/23 n/a, 2023/24 n/a, 2024/25 n/a, 2025/26 n/a, 2026/27 5",
    "How many league goals has Erling Haaland scored this season?": "Erling Haaland (Manchester City): 4 goals this season in the league",
    "Show me the league table": "Please name a competition, for example \"Show me the Premier League table\".",
    "Best goals per 90 in the Premier League": "Best goals per 90 this season in the Premier League: Erling Haaland with 0.8",
    "How many hat-tricks has Erling Haaland scored this season?": "Erling Haaland (Manchester City): 0 hat-tricks in 6 games this season",
    "In how many games has Erling Haaland scored this season?": "Erling Haaland (Manchester City): 5 games with 1 or more goals in 6 games this season",
    "Who does Erling Haaland score against most?": "Erling Haaland (Manchester City): most goals in the last five seasons: 1 against 5 clubs, including Chelsea, Arsenal and Barcelona",
    "Which five Premier League players create the most chances?": "Premier League, most chances created this season: top 1",
    "Most goals and assists combined in the Premier League this season": "Premier League, most goals and assists this season: top 10 (17 players, as ties at the cut-off are included)",
    "Top 3 players by expected goals in the Premier League": "Premier League, most xG this season: top 1",
    "Which Manchester City player has been booked the most this season?": "Manchester City, most yellow cards this season: top 7",
    "Has Phil Foden or Erling Haaland had more yellow cards this season?": "Phil Foden (Manchester City): 0 yellow cards; Erling Haaland (Manchester City): 0 yellow cards this season",
    "Compare Erling Haaland and Phil Foden by xG": "Erling Haaland (Manchester City): 4.39 xG from 4 of 6 games; Phil Foden (Manchester City): xG n/a this season",
    "How many yellow cards has Phil Foden picked up?": "Phil Foden (Manchester City): 0 yellow cards this season",
    "Has Erling Haaland won the Premier League?": "I don't have a finished season of the Premier League.",
    "Has Phil Foden ever won the league with Manchester City?": "I don't have a finished season of the league.",
    "How many league titles do Arsenal have?": "I don't have a finished season of the league.",
    "Who won Serie A last season?": "I don't have a finished season of Serie A.",
    "Who won the Premier League this season?": "The 2026/27 season isn't finished yet.",
    "Which club has won the most Premier League titles?": "I don't have a finished season of the Premier League.",
    "Bundesliga winners in the last five seasons": "I don't have a finished season of the Bundesliga.",
    "Who won the last Champions League final?": "I don't have a finished season of the Champions League.",
    "Have Arsenal ever won the Champions League?": "I don't have a finished season of the Champions League.",
    "How many Champions Leagues have Arsenal won?": "I don't have a finished season of the Champions League.",
    "How many trophies have Arsenal won?": answer.OUTSIDE_DATA,
    "Who will win the league?": answer.COULDNT_VERIFY,
    "Fastest goal in the Premier League": answer.OUTSIDE_DATA,
    "How many England goals has Phil Foden got?": answer.OUTSIDE_DATA,
    "How many goals has Erling Haaland scored for Norway?": answer.OUTSIDE_DATA,
    "Who is the oldest player to score in the Premier League this season?": answer.OUTSIDE_DATA,
    "Which manager has won the most games with Arsenal?": answer.OUTSIDE_DATA,
    "How many minutes per goal does Erling Haaland need this season?": answer.COULDNT_VERIFY,
    "How many goals has Erling Haaland scored in the English league this season?": "Erling Haaland (Manchester City): 4 goals this season in the Premier League",
    "Which player has won the most tackles in the Premier League this season?": answer.COULDNT_VERIFY,
    "What position are Arsenal in the Premier League?": "Premier League table",
    "How many games have Arsenal won when Bukayo Saka didn't start?": answer.COULDNT_VERIFY,
    "Who won the last Manchester City v Arsenal match on penalties?": "Manchester City 0 wins, Arsenal 0 wins and 1 draw in their last meeting",
    "Erling Haaland's xG in 2023/24": "Erling Haaland has no appearances in 2023/24.",
}


def expected_request(question):
    return next(e for q, e in CASES if q == question)


@pytest.fixture(scope="module")
def loaded(conn):
    db.save_match(conn, *espn.parse_match(copy.deepcopy(CHAMPIONS)))
    for match_id in DETAILED_MATCHES:
        source = "no-xg.json" if match_id == "401878753" else f"{match_id}-253989.json"
        db.save_detailed(conn, match_id, {"253989": espn.parse_detailed(json.loads((DETAILED / source).read_text()))})
    db.refresh_ai_views(conn)
    for competition in ("eng.1", "uefa.champions"):
        raw = json.loads((FIXTURES / "standings" / f"{competition}.json").read_text())
        db.save_standings(conn, competition, espn.parse_standings(raw))


@pytest.fixture
def ask(conn, loaded, monkeypatch):
    conn.execute("savepoint test_question_set")
    today = {"value": date(2026, 12, 12)}
    monkeypatch.setattr(answer, "today", lambda: today["value"])
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI(expected_request)
    app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: []
    client = TestClient(app)

    def post(question, on=None):
        if on:
            today["value"] = on
        return post_picking(client, {"question": question}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_question_set")


@pytest.mark.parametrize("question,expected", CASES, ids=[q for q, _ in CASES])
def test_question_is_answered_from_the_data(ask, question, expected):
    body = ask(question)
    shown = body.get("headline") or body["message"]
    assert shown == EXPECTED[question]
    if expected["query"] not in ("none", "not_in_data") and ("message" not in body or "candidates" in body):
        assert body["request"] == expected
    if "headline" in body:
        assert body["answer_type"] == "verified" and body["read_as"]
        rows = json.dumps([{k: v for k, v in r.items() if k != "url"} for r in body["proof"]], ensure_ascii=False)
        assert body["summary"] or not body["proof"], body
        assert not body["summary"] or answer.numbers_in(body["summary"]) <= answer.numbers_in(rows)


NEEDED = {
    "player_recent_form": ["player"], "player_season_stat": ["player"], "team_recent_form": ["team"], "team_season_record": ["team"],
    "top_players": ["stat"], "competition_table": ["competition"], "head_to_head": ["team", "opponent"], "player_comparison": ["player", "opponent"],
    "team_ranking": ["stat"], "team_by_season": ["team"], "biggest_results": ["stat"], "team_streak": ["team", "stat"], "team_comparison": ["team", "opponent"],
    "player_by_season": ["player"], "rate_ranking": ["stat", "competition"], "big_games": ["player", "at_least"], "favourite_opponents": ["player"],
    "titles": [],
}
ASKS = {
    "competition_table": 'Please name a competition, for example "Show me the Premier League table".',
    "head_to_head": 'Please name two teams, for example "Show the last 5 Liverpool vs Manchester City results".',
    "team_comparison": 'Please name two teams, for example "Compare Arsenal and Chelsea this season".',
    "player_comparison": 'Please name two players, for example "Compare Saka and Foden in goals and assists".',
}


def test_every_needed_blank_is_tried_below():
    assert NEEDED == {name: list(definition.needed) for name, definition in library.DEFINITIONS.items()}


@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("query, blank", [(query, blank) for query, blanks in NEEDED.items() for blank in blanks])
def test_a_missing_detail_is_asked_for_or_the_ai_tries(ask, query, blank):
    question, request = next((q, e) for q, e in CASES if e["query"] == query)
    # What the question does name is filled in or goes to the AI, so here it doesn't name it.
    if blank == "competition":
        question = "Show me the table, or the best per 90"
    elif query in ASKS:
        question = f"Compare {request['opponent' if blank in ('team', 'player') else 'team' if 'team' in NEEDED[query] else 'player']}"
    ai = StandInAI(lambda _: {**request, blank: None})
    app.dependency_overrides[get_client] = lambda: ai
    body = ask(question)
    computed = any(system == answer.COMPUTE for system, _ in ai.sent)
    assert computed == (query not in ASKS)
    assert computed or body["message"] == ASKS[query]


@pytest.mark.parametrize("question, request_, assumption", [
    ("How has Manchester City performed?", {"query": "team_recent_form", "team": "Manchester City"}, "Last 5 matches"),
    ("Erling Haaland's recent form", {"query": "player_recent_form", "player": "Erling Haaland"}, "Last 5 games"),
    ("Erling Haaland's recent form", {"query": "player_recent_form", "player": "Erling Haaland"}, "Stat: goals and assists"),
    ("Phil Foden stats", {"query": "player_season_stat", "player": "Phil Foden"}, "Stat: goals and assists"),
    ("Top scorers", {"query": "top_players", "stat": "goals"}, "Top 10"),
])
def test_a_default_is_not_a_missing_detail(ask, question, request_, assumption):
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda _: {**dict.fromkeys(CASES[0][1]), **request_})
    assert assumption in ask(question)["assumptions"]


def test_after_goals_and_assists_a_button_asks_for_goals_alone(ask):
    assert "Just goals?" in ask("Erling Haaland stats this season")["card"]["chips"]


@pytest.mark.parametrize("question", ["How many has Erling Haaland got this season?", "Erling Haaland tally"])
def test_goals_alone_are_not_the_default_for_a_player(ask, question):
    assert not [a for a in ask(question)["assumptions"] if a.startswith("Stat")]


def test_there_are_a_few_dozen_questions_covering_every_type():
    assert 30 <= len(CASES) <= 120
    assert {e["query"] for _, e in CASES} == {
        *library.DEFINITIONS, "none", "not_in_data",
    }


def test_the_season_switches_over_with_the_first_match_of_the_new_season(ask, conn):
    on = date(2027, 8, 25)
    assert ask("How many goals did Levi Colwill score in his last game?", on=on)["season"] == "2026/27 (finished)"
    s = copy.deepcopy(CHAMPIONS)
    s["header"]["id"] = "900001"
    s["header"]["season"]["year"] = 2027
    s["header"]["competitions"][0]["date"] = "2027-08-20T19:00Z"
    db.save_match(conn, *espn.parse_match(s))
    assert ask("Erling Haaland's goals in his last 5 games", on=on)["season"] == "2026/27 to 2027/28"


def test_the_live_check_sends_each_question_the_way_the_page_does(conn, loaded):
    for question, expected in CASES:
        assert answer.interpret(conn, question, StandInAI(expected_request)).model_dump() == expected
