import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app, get_client, get_conn
from tests.stand_in import StandInAI

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": 1, "competition": None, "limit": None}


def form(player, kind="player_recent_form", stat="goals"):
    return {**BLANK, "query": kind, "player": player, "stat": stat}


def team(name, kind="team_recent_form"):
    return {**BLANK, "query": kind, "team": name}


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
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda question: QUESTIONS[question])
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


def career(conn, number, player, games, season=2026):
    for i in range(games):
        play(conn, f"{number}{i:02}", season, 10 + i, ("905", "Al Nassr"), ("906", "Al Hilal"), [(*player, "905")])


def test_a_player_at_least_twice_as_well_known_is_answered(ask, conn):
    career(conn, 60, ("p1", "Ronaldo Lima"), 4)
    career(conn, 61, ("p2", "Aaron Ronaldo"), 2)
    body = ask("Ronaldo")
    assert body["headline"].startswith("Ronaldo Lima (Al Nassr): ")
    assert [o["name"] for o in body["candidates"][0]["options"]] == ["Aaron Ronaldo"]


def test_players_about_as_well_known_are_asked_about_most_famous_first(ask, conn):
    career(conn, 62, ("p1", "Ronaldo Lima"), 3)
    career(conn, 63, ("p2", "Aaron Ronaldo"), 2)
    body = ask("Ronaldo")
    assert "headline" not in body
    assert [o["name"] for o in body["candidates"][0]["options"]] == ["Ronaldo Lima", "Aaron Ronaldo"]


def test_a_whole_word_beats_part_of_a_longer_name(ask, conn):
    career(conn, 64, ("p1", "Harry Kane"), 1)
    career(conn, 65, ("p2", "Bo Kanelson"), 3)
    assert ask("Kane")["headline"].startswith("Harry Kane (Al Nassr): ")


def test_candidates_are_listed_whole_words_first_then_best_known(ask, conn):
    career(conn, 66, ("p1", "Bo Kanelson"), 5)
    career(conn, 67, ("p2", "Harry Kane"), 2)
    career(conn, 68, ("p3", "Todd Kane"), 3)
    body = ask("Kane")
    assert "headline" not in body
    assert [o["name"] for o in body["candidates"][0]["options"]] == ["Todd Kane", "Harry Kane", "Bo Kanelson"]


def test_a_better_known_player_who_left_is_listed_first(ask, conn):
    career(conn, 71, ("p1", "Ronaldo Lima"), 12, 2024)
    career(conn, 72, ("p2", "Aaron Ronaldo"), 3)
    career(conn, 73, ("p3", "Bo Ronaldo"), 3)
    body = ask("Ronaldo")
    assert [o["name"] for o in body["candidates"][0]["options"]][0] == "Ronaldo Lima"


def test_an_active_partial_match_does_not_beat_whole_words(ask, conn):
    career(conn, 74, ("p1", "Harry Kane"), 3, 2024)
    career(conn, 75, ("p2", "Todd Kane"), 3, 2024)
    career(conn, 76, ("p3", "Bo Kanelson"), 1)
    body = ask("Kane")
    assert "headline" not in body
    assert [o["name"] for o in body["candidates"][0]["options"]] == ["Harry Kane", "Todd Kane", "Bo Kanelson"]


CLUBS = {"spurs": "Tottenham Hotspur", "PSG": "Paris Saint-Germain", "Barça": "Barcelona", "man utd": "Manchester United", "Wolves": "Wolverhampton Wanderers"}


@pytest.fixture
def clubs(conn):
    for i, club in enumerate([*CLUBS.values(), "Leeds United", "Manchester City", "Hull City"]):
        play(conn, 80 + i, 2026, 11 + i, (f"c{i}", club), ("905", "Al Nassr"), [(f"q{i}", f"Player {i}", f"c{i}")])


@pytest.mark.parametrize("nickname, club", CLUBS.items())
def test_a_nickname_goes_straight_to_its_club(ask, clubs, nickname, club, monkeypatch):
    monkeypatch.setitem(QUESTIONS, nickname, team(nickname))
    body = ask(nickname)
    assert body["headline"].startswith(f"{club}: ")
    assert "candidates" not in body


@pytest.mark.parametrize("word", ["united", "City"])
def test_a_word_shared_by_several_clubs_still_shows_candidates(ask, clubs, word, monkeypatch):
    monkeypatch.setitem(QUESTIONS, word, team(word))
    assert len(ask(word)["candidates"][0]["options"]) >= 2


def test_the_page_gets_the_nicknames_with_the_names(conn, ask, clubs):
    conn.execute("refresh materialized view player_seasons_ai")
    listed = {n[1]: n[3:] for n in TestClient(app).get("/api/names").json()}
    assert listed["Tottenham Hotspur"] == [["spurs"]]
    assert "man utd" in listed["Manchester United"][0]
    assert listed["Leeds United"] == []
