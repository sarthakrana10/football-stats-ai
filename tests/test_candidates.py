import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import answer, db
from app.main import app, get_client, get_conn

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": 1, "competition": None, "limit": None}


def form(player, kind="player_recent_form", stat="goals"):
    return {**BLANK, "question_type": kind, "player": player, "stat": stat}


def team(name, kind="team_recent_form"):
    return {**BLANK, "question_type": kind, "team": name}


QUESTIONS = {
    "odegaard": form("odegaard"),
    "Vinicius Jr": form("Vinicius Jr"),
    "Yildiz": form("Yildiz"),
    "J_n": form("J_n"),
    "Percent": form("%"),
    "Ronaldo": form("Ronaldo"),
    "Nazario season": form("Nazario", "player_season_stat"),
    "Nobody": form("Nobodyatall"),
    "Kane": form("Kane"),
    "Town": team("Town"),
    "Rovers": team("Rovers"),
    "Rovers record": team("Rovers", "team_season_record"),
    "Nobody FC": team("Nobody FC"),
    "Town v Rovers": {**team("Town", "head_to_head"), "opponent": "Rovers"},
}


def without_id(body):
    return {k: v for k, v in body.items() if k != "question_id"}


class StandInAI:
    def __init__(self):
        self.messages = self

    def create(self, **kwargs):
        if kwargs["system"] == answer.INTERPRET:
            text = json.dumps(QUESTIONS[kwargs["messages"][0]["content"]])
        else:
            text = "A fine run."
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0))


def play(conn, number, season, day, home, away, players):
    match = {
        "id": f"9{number}", "competition": "eng.1", "season": season, "kickoff": f"{season}-10-{day}T15:00Z",
        "home_team_id": home[0], "away_team_id": away[0], "home_score": 1, "away_score": 0,
        "home_shootout": None, "away_shootout": None,
    }
    appearances = [
        {"player_id": pid, "player_name": name, "team_id": tid, "started": True, "stats": {"totalGoals": 1, "goalAssists": 0}}
        for pid, name, tid in players
    ]
    db.save_match(conn, match, [home, away], appearances)


@pytest.fixture
def ask(conn):
    conn.execute("savepoint test_candidates")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI()
    client = TestClient(app)

    def post(question, **extra):
        return without_id(client.post("/api/ask", json={"question": question, **extra}).json())

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_candidates")


def test_accents_and_case_are_ignored(ask):
    assert ask("odegaard")["headline"].startswith("Martin Ødegaard (Arsenal): ")


def test_vinicius_jr_finds_vinicius_junior(ask, conn):
    play(conn, 2, 2026, 11, ("903", "Real Madrid"), ("904", "Getafe"), [("p2", "Vinícius Júnior", "903")])
    assert ask("Vinicius Jr")["headline"] == "Vinícius Júnior (Real Madrid): 1 goal in his last 1 game"


def test_turkish_dotless_i_is_folded(ask, conn):
    play(conn, 4, 2026, 13, ("907", "Juventus"), ("908", "Torino"), [("p5", "Kenan Yıldız", "907")])
    assert ask("Yildiz")["headline"].startswith("Kenan Yıldız (Juventus): ")


def test_like_wildcards_in_a_typed_name_match_literally(ask, conn):
    play(conn, 5, 2026, 14, ("909", "Spurs"), ("910", "Villa"), [("p6", "Jon Stones", "909")])
    assert "No player called" in ask("J_n")["message"]
    assert "No player called" in ask("Percent")["message"]


def test_ambiguous_name_shows_candidates_and_picking_one_answers(ask, conn):
    play(conn, 3, 2026, 12, ("905", "Al Nassr"), ("906", "Al Hilal"), [("p3", "Cristiano Ronaldo", "905"), ("p4", "Ronaldo Lima", "906")])
    body = ask("Ronaldo")
    assert body["message"] == 'More than one player matches "Ronaldo". Pick the one you meant.'
    assert "headline" not in body
    group = body["candidates"][0]
    assert group["slot"] == "player"
    assert {(o["id"], o["name"], o["club"]) for o in group["options"]} == {
        ("p3", "Cristiano Ronaldo", "Al Nassr"), ("p4", "Ronaldo Lima", "Al Hilal"),
    }
    picked = ask("Ronaldo", request=body["request"], picks={"player": "p4"})
    assert picked["headline"] == "Ronaldo Lima (Al Hilal): 1 goal in his last 1 game"
    assert [o["id"] for o in picked["candidates"][0]["options"]] == ["p3"]


def test_one_active_candidate_is_answered_with_a_way_to_pick_another(ask, conn):
    play(conn, 4, 2026, 13, ("905", "Al Nassr"), ("906", "Al Hilal"), [("p3", "Cristiano Ronaldo", "905")])
    play(conn, 5, 2010, 13, ("907", "Real Madrid"), ("906", "Al Hilal"), [("p5", "Ronaldo Nazario", "907")])
    body = ask("Ronaldo")
    assert body["headline"] == "Cristiano Ronaldo (Al Nassr): 1 goal in his last 1 game"
    assert [o["name"] for o in body["candidates"][0]["options"]] == ["Ronaldo Nazario"]
    other = ask("Ronaldo", request=body["request"], picks={"player": "p5"})
    assert other["headline"] == "Ronaldo Nazario (Real Madrid): 1 goal in his last 1 game"


def test_a_single_candidate_has_no_alternatives(ask, conn):
    play(conn, 6, 2026, 14, ("905", "Al Nassr"), ("906", "Al Hilal"), [("p6", "Harry Kane", "905")])
    assert "candidates" not in ask("Kane")


def test_player_not_found(ask):
    assert ask("Nobody") == {
        "message": 'No player called "Nobodyatall" has played in the covered competitions over the last five seasons.'
    }


def test_player_with_no_appearances_this_season(ask, conn):
    play(conn, 7, 2026, 15, ("905", "Al Nassr"), ("906", "Al Hilal"), [("p7", "Someone Else", "905")])
    play(conn, 8, 2010, 15, ("907", "Real Madrid"), ("906", "Al Hilal"), [("p5", "Ronaldo Nazario", "907")])
    assert ask("Nazario season") == {"message": "Ronaldo Nazario has no appearances this season yet."}


def test_ambiguous_team_shows_candidates(ask, conn):
    play(conn, 9, 2026, 16, ("910", "Ipswich Town"), ("911", "Luton Town"), [("p8", "A Player", "910")])
    body = ask("Town")
    assert body["message"] == 'More than one team matches "Town". Pick the one you meant.'
    assert [o["name"] for o in body["candidates"][0]["options"]] == ["Ipswich Town", "Luton Town"]
    picked = ask("Town", request=body["request"], picks={"team": "911"})
    assert picked["headline"].startswith("Luton Town: ")


def test_one_active_team_is_answered(ask, conn):
    play(conn, 10, 2026, 17, ("912", "Bristol Rovers"), ("913", "Brighton"), [("p9", "B Player", "912")])
    play(conn, 11, 2010, 17, ("914", "Tranmere Rovers"), ("913", "Brighton"), [("p10", "C Player", "914")])
    body = ask("Rovers")
    assert body["headline"].startswith("Bristol Rovers: ")
    assert [o["name"] for o in body["candidates"][0]["options"]] == ["Tranmere Rovers"]
    assert ask("Rovers record")["headline"].startswith("Bristol Rovers: ")


def test_team_not_found(ask):
    assert ask("Nobody FC")["message"] == 'No team called "Nobody FC" has played in the covered competitions over the last five seasons.'


def test_head_to_head_offers_alternatives_for_each_team(ask, conn):
    play(conn, 12, 2026, 18, ("912", "Bristol Rovers"), ("910", "Ipswich Town"), [("p9", "B Player", "912")])
    play(conn, 13, 2010, 18, ("914", "Tranmere Rovers"), ("911", "Luton Town"), [("p10", "C Player", "914")])
    body = ask("Town v Rovers")
    assert body["headline"].startswith("Ipswich Town 0 wins, Bristol Rovers 1 win")
    assert {g["slot"] for g in body["candidates"]} == {"team", "opponent"}
