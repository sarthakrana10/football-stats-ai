import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import answer, names
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI, reply
from tests.test_candidates import play
from tests.test_card import q

PEOPLE = ["Ashley Young", "Erling Haaland", "Vinícius Júnior", "Virgil van Dijk", "Harry Kane", "Harry Wilson", "Matt O'Reilly", "Heung-Min Son", "Bo Nice", "Milan Skriniar"]
CLUBS = ["Real Madrid", "Nice", "Tottenham Hotspur", "AC Milan", "Manchester City", "Manchester United", "Leeds United", "Bodo/Glimt"]
COMPUTED = {**q("none"), "computed": [{"sql": "select player, goals from player_seasons_ai where season = 2026", "headline": "{1.player} has {1.goals} goals"}]}


class SpellingAI(StandInAI):
    """Reads misspelled names as the test says."""
    def __init__(self, request, players=(), teams=()):
        super().__init__(lambda question: request)
        as_read = lambda pairs: [{"written": w, "usual": u} for w, u in pairs]
        self.read = {"players": as_read(players), "teams": as_read(teams)}

    def create(self, **kwargs):
        response = super().create(**kwargs)
        return reply(json.dumps(self.read)) if kwargs["system"][0]["text"] == answer.FIND else response


@pytest.fixture
def ask(conn):
    conn.execute("savepoint test_names")
    for i, club in enumerate(CLUBS):
        play(conn, 40 + i, 2026, 11 + i, (f"n{i}", club), ("905", "Al Nassr"), [(f"r{i}", PEOPLE[i], f"n{i}"), (f"s{i}", PEOPLE[(i + 8) % 10], "905")])
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: [{"player": "Ann Bee", "goals": 3}]

    def post(question, ai=None, **extra):
        post.ai = ai or SpellingAI(COMPUTED)
        app.dependency_overrides[get_client] = lambda: post.ai
        return TestClient(app).post("/api/ask", json={"question": question, **extra}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_names")


def steps(ask):
    named = {answer.FIND: "find", answer.PICK: "pick", answer.COMPUTE: "compute"}
    return [named[system] for system, _ in ask.ai.sent]


def found(ask):
    sent = next(json.loads(content) for system, content in ask.ai.sent if system == answer.PICK)["found"]
    return list(sent["players"]), list(sent["teams"])


@pytest.mark.parametrize("question, players, teams", [
    ("ashley young goals", ["ashley young"], []),
    ("Best young players this season", [], []),
    ("VINICIUS JR goals away", ["VINICIUS JR"], []),
    ("Haaland’s goals against real madrid", ["Haaland"], ["real madrid"]),
    ("has van Dijk scored", ["van Dijk"], []),
    ("O’Reilly assists", ["O'Reilly"], []),
    ("heung min son goals", ["heung min son"], []),
    ("how have spurs and Man Utd done", [], ["spurs", "Man Utd"]),
    ("how did united do", [], ["united"]),
    ("Nice clean sheets", [], ["Nice"]),
    ("milan results", [], ["milan"]),
    ("milan skriniar tackles", ["milan skriniar"], []),
    ("Compare Spurs, Milan and Nice", [], ["Spurs", "Milan", "Nice"]),
    ("Haaland, Kane and Son goals", ["Haaland", "Kane", "Son"], []),
    ("Vini\u0301cius goals", ["Vinícius"], []),
    ("Man-City wins", [], ["Man-City"]),
    ("bodo glimt wins", [], ["bodo glimt"]),
    ("Top scorers in La Liga", [], []),
    ("Champions League goals by Harry Kane", ["Harry Kane"], []),
])
def test_code_finds_the_names_without_an_ai_call(ask, question, players, teams):
    ask(question)
    assert found(ask) == (players, teams)
    assert "find" not in steps(ask)


def test_a_competition_is_never_taken_for_a_club(ask, conn):
    play(conn, 60, 2026, 25, ("n20", "La Liga Lions"), ("n21", "Premier United"), [("r20", "Serie Ann", "n20")])
    ask("top scorers in la liga, serie a and the premier league")
    assert found(ask) == ([], [])


def test_a_first_question_a_verified_query_fits_makes_one_ai_call(ask):
    body = ask("Haaland goals this season", SpellingAI(q("player_season_stat", player="Haaland", stat="goals")))
    assert body["headline"].startswith("Erling Haaland (")
    assert steps(ask) == ["pick"]


def test_a_misspelled_name_is_read_by_the_ai_and_answered(ask):
    body = ask("halland goals this season", SpellingAI(q("player_season_stat", player="halland", stat="goals"), [("halland", "Haaland")]))
    assert body["headline"].startswith("Erling Haaland (")
    assert body["request"]["player"] == "Haaland"
    assert steps(ask) == ["find", "pick"]


def test_a_misspelled_club_is_read_by_the_ai_and_answered(ask):
    body = ask("Totenham last 5", SpellingAI(q("team_recent_form", team="Totenham", games=5), teams=[("Totenham", "Tottenham")]))
    assert body["headline"].startswith("Tottenham Hotspur: ")


def test_a_misspelled_surname_replaces_the_first_name_code_found(ask):
    ask("harry cane and Haaland goals", SpellingAI(COMPUTED, [("harry cane", "Harry Kane"), ("Haaland", "Haaland")]))
    assert found(ask) == (["Haaland", "harry cane"], [])


@pytest.mark.parametrize("name", ["Harry Redknapp", "Harry Haaland"])
def test_a_player_outside_the_data_is_never_answered_as_another_with_part_of_his_name(ask, name):
    body = ask(f"{name} goals this season", SpellingAI(q("player_season_stat", player=name, stat="goals"), [(name, name)]))
    assert body["message"].startswith(f'No player called "{name}"')
    assert steps(ask) == ["find", "pick"] and found(ask) == ([name], [])


def test_a_hyphen_in_a_nickname_makes_no_difference(ask):
    assert ask("Man-Utd last 5", SpellingAI(q("team_recent_form", team="Man-Utd", games=5)))["headline"].startswith("Manchester United: ")


def test_names_are_read_again_after_ten_minutes(ask, conn, monkeypatch):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(names, "RELOAD_SECONDS", 600)
    monkeypatch.setattr(names, "index", None)
    monkeypatch.setattr(names, "time", SimpleNamespace(monotonic=lambda: clock.now))
    ask("Haaland goals")
    play(conn, 61, 2026, 26, ("n22", "Newtown"), ("905", "Al Nassr"), [("r22", "Zed Newman", "n22")])
    clock.now += 599
    ask("Newman goals")
    assert found(ask) == ([], [])
    clock.now += 1
    ask("Newman goals")
    assert found(ask) == (["Newman"], [])
