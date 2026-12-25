import json

import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI, post_picking
from tests.test_candidates import play

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None, "season": None, "venue": None, "against": None, "at_least": None}
GOALS = {**BLANK, "query": "player_recent_form", "player": "Erling Haaland", "stat": "goals", "games": 5}


def away(player):
    return {**BLANK, "query": "none", "computed": [{"sql": f"select player, goals from player_matches_ai where season = 2025 and not at_home and player = '{player}'", "headline": "{1.player} has {1.goals} away goals"}]}


FULL = {
    "And assists?": "Erling Haaland assists last 5",
    "last season?": "Erling Haaland goals last season",
    "away from home only": "Erling Haaland goals away from home last season",
    "and for Phil Foden?": "Phil Foden goals away from home last season",
    "how many assists did he get?": "How many assists did Phil Foden get?",
    "same words": "Same words?",
}
REQUESTS = {
    "Erling Haaland goals last 5": GOALS,
    "Erling Haaland assists last 5": {**GOALS, "stat": "assists"},
    "Erling Haaland goals last season": away("Erling Haaland"),
    "Erling Haaland goals away from home last season": away("Erling Haaland"),
    "Phil Foden goals away from home last season": {**away("Phil Foden"), "player": "Phil Foden"},
    "How many assists did Phil Foden get?": {**GOALS, "player": "Phil Foden", "stat": "assists"},
    "same words": {**BLANK, "query": "top_players", "stat": "goals", "competition": "eng.1", "limit": 5},
}


@pytest.fixture
def ai():
    return StandInAI(REQUESTS.get, FULL)


@pytest.fixture
def ask(conn, ai):
    conn.execute("savepoint test_followup")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: ai
    app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: [{"player": "Phil Foden", "goals": 2}]
    client = TestClient(app)

    def post(question, **extra):
        """The names the app wrote in earlier Answers come back with a Follow-up, as the page does it."""
        ai.sent.clear()
        if extra.get("earlier"):
            extra.setdefault("known", {"Erling Haaland": "253989"})
        return post_picking(client, {"question": question, **extra}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_followup")


def turn(question, headline="Shown"):
    return {"question": question, "headline": headline}


def sent(ai, system):
    return [json.loads(content) for name, content in ai.sent if name == system]


def last_log(conn):
    return conn.execute("select * from questions order by id desc limit 1").fetchone()


def test_every_answer_returns_its_structured_request(ask):
    assert ask("Erling Haaland goals last 5")["request"] == GOALS


def test_a_follow_up_is_answered_as_the_full_question(ask, ai, conn):
    body = ask("And assists?", earlier=[turn("Erling Haaland goals last 5", "Erling Haaland has 5 goals")])
    assert body["request"] == {**GOALS, "stat": "assists"}
    assert body["rewritten"] == "Erling Haaland assists last 5"
    assert sent(ai, answer.REWRITE) == [{"earlier": [turn("Erling Haaland goals last 5", "Erling Haaland has 5 goals")], "latest": "And assists?"}]
    assert [p["question"] for p in sent(ai, answer.PICK)] == ["Erling Haaland assists last 5"]
    row = last_log(conn)
    assert (row["question"], row["trace"]["rewritten"], row["trace"]["calls"][0]["step"]) == ("And assists?", "Erling Haaland assists last 5", "rewrite")


def test_a_four_question_conversation_ends_with_every_condition(ask, ai):
    earlier, asked = [], ["Erling Haaland goals last 5", "last season?", "away from home only", "and for Phil Foden?"]
    for question in asked:
        body = ask(question, earlier=earlier)
        earlier.append(turn(body.get("rewritten", question), body["headline"]))
    assert body["headline"] == "Phil Foden has 2 away goals"
    assert sent(ai, answer.COMPUTE)[0]["question"] == "Phil Foden goals away from home last season"
    assert [t["question"] for t in sent(ai, answer.REWRITE)[0]["earlier"]] == [asked[0], FULL["last season?"], FULL["away from home only"]]
    for system in (answer.PICK, answer.COMPUTE):
        assert not {k for k in sent(ai, system)[0] if "previous" in k or "follow_up" in k}


def test_he_can_be_a_player_named_only_in_the_last_headline(ask):
    body = ask("how many assists did he get?", earlier=[turn("Top scorer away last season", "Phil Foden leads with 9 goals.")])
    assert body["headline"].startswith("Phil Foden (Manchester City): ")


def test_a_first_question_makes_no_rewrite_call(ask, ai):
    body = ask("Erling Haaland goals last 5")
    assert sent(ai, answer.REWRITE) == [] and "rewritten" not in body


@pytest.mark.parametrize("question", ["Erling Haaland goals last 5", "same words"])
def test_a_question_that_stands_alone_is_left_as_typed(ask, ai, conn, question):
    body = ask(question, earlier=[turn("Top scorers in La Liga")])
    assert "rewritten" not in body and body["request"] == REQUESTS[question]
    assert [p["question"] for p in sent(ai, answer.PICK)] == [question]
    assert last_log(conn)["trace"]["rewritten"] is None


@pytest.mark.parametrize("rewritten", ["", "  ", "x" * 301])
def test_an_empty_or_too_long_rewrite_gives_couldnt_verify(ask, ai, conn, rewritten):
    ai.rewrites = {"And assists?": rewritten}
    body = ask("And assists?", earlier=[turn("Erling Haaland goals last 5")])
    assert body["message"] == answer.COULDNT_VERIFY
    assert len(ai.sent) == 1
    row = last_log(conn)
    assert (row["answer_status"], row["failed_step"]) == ("couldn't verify", "rewrite")


def test_earlier_turns_over_the_limits_are_cut_or_dropped(ask, ai):
    ask("And assists?", earlier=[turn("one"), turn("two"), turn("x" * 301), turn("three"), turn("four", "h" * 1000)])
    assert sent(ai, answer.REWRITE)[0]["earlier"] == [turn("two"), turn("three"), turn("four", "h" * 300)]
    ask("Erling Haaland goals last 5", earlier=[turn("x" * 301), turn(" ")])
    assert sent(ai, answer.REWRITE) == []


def test_a_follow_up_that_asks_for_penalties_is_declined_before_any_ai_call(ask, ai):
    earlier = [turn("Erling Haaland goals last 5")]
    assert ask("And penalties?", earlier=earlier)["message"] == answer.NO_PENALTIES
    assert ai.sent == []
    ai.rewrites = {"And from the spot?": "Erling Haaland penalties scored"}
    assert ask("And from the spot?", earlier=earlier)["message"] == answer.NO_PENALTIES
    assert len(ai.sent) == 1


def plain(client, **body):
    return client.post("/api/ask", json=body).json()


def test_a_name_typed_in_a_follow_up_is_asked_about_before_the_rewrite(ask, ai, conn):
    client, earlier = TestClient(app), [turn("Erling Haaland goals last 5")]
    for question in ("and for foden?", "and for haaland?"):
        body = plain(client, question=question, earlier=earlier, known={"Erling Haaland": "253989"})
        assert body["candidates"] and ai.sent == []
    [group] = plain(client, question="and for foden?", earlier=earlier)["candidates"]
    foden = group["options"][0]
    body = plain(client, question="and for Phil Foden?", earlier=earlier, chosen={foden["name"]: foden["id"]}, known={"Erling Haaland": "253989"})
    assert body["headline"] == "Phil Foden has 2 away goals"
    assert [system for system, _ in ai.sent].count(answer.REWRITE) == 1


def namesakes(conn):
    for number, player, club in ((70, "v1", ("c1", "PSG")), (71, "v2", ("c2", "Genoa"))):
        play(conn, number, 2026, 11, club, ("906", "Al Hilal"), [(player, "Vitinha", club[0])])


def test_a_name_two_players_share_follows_the_earlier_pick(ask, ai, conn):
    namesakes(conn)
    ai.rewrites["and assists?"] = "Vitinha assists last 5"
    ai.requests = lambda _: {**GOALS, "player": "Vitinha", "stat": "assists"}
    body = plain(TestClient(app), question="and assists?", earlier=[turn("Vitinha goals")], known={"Vitinha": "v2"})
    assert body["headline"].startswith("Vitinha (Genoa): ")


def test_a_shared_name_the_rewrite_brings_in_is_asked_about_and_not_rewritten_again(ask, ai, conn):
    namesakes(conn)
    ai.rewrites["how many assists did he get?"] = "How many assists did Vitinha get?"
    ai.requests = lambda _: {**GOALS, "player": "Vitinha", "stat": "assists"}
    sent = {"question": "how many assists did he get?", "earlier": [turn("Top scorer", "Vitinha leads.")]}
    body = plain(TestClient(app), **sent)
    assert body["rewritten"] == "How many assists did Vitinha get?"
    assert [o["id"] for o in body["candidates"][0]["options"]] == ["v1", "v2"]
    assert last_log(conn)["answer_status"] == "no data"
    ai.sent.clear()
    body = plain(TestClient(app), **sent, rewritten=body["rewritten"], chosen={"Vitinha": "v2"})
    assert body["headline"].startswith("Vitinha (Genoa): ") and body["rewritten"] == "How many assists did Vitinha get?"
    assert [system for system, _ in ai.sent] == [answer.PICK]
    assert last_log(conn)["trace"]["rewritten"] == "How many assists did Vitinha get?"
    assert "too long" in plain(TestClient(app), question="And assists?", rewritten="x" * 301)["message"]


@pytest.mark.parametrize("rewritten", ["Ben White goals", "Gabriel goals"])
def test_a_name_the_rewrite_makes_up_or_shortens_two_ways_is_never_guessed(ask, ai, conn, rewritten):
    play(conn, 72, 2026, 12, ("c3", "Arsenal B"), ("906", "Al Hilal"), [("w1", "Ben White", "c3"), ("w2", "Gabriel", "c3"), ("w3", "Gabriel Jesus", "c3")])
    ai.rewrites["and white?"] = rewritten
    body = plain(TestClient(app), question="and white?", earlier=[turn("Top scorer", "Gabriel leads")], known={"Gabriel Jesus": "w3"})
    assert body["candidates"][0]["written"] == rewritten.removesuffix(" goals")


def test_an_earlier_question_a_pick_made_long_is_still_remembered(ask, ai):
    long = turn("Erling Haaland goals " + "x" * 285)
    ai.requests = lambda _: GOALS
    ask("And assists?", earlier=[long])
    assert sent(ai, answer.REWRITE)[0]["earlier"] == [long]


def test_a_question_cannot_skip_the_pick_by_being_sent_as_rewritten(ask):
    assert plain(TestClient(app), question="goals", rewritten="Haaland goals")["candidates"]


def test_none_of_these_still_holds_when_the_rewrite_writes_the_name_in_full(ask, ai, conn):
    play(conn, 73, 2026, 12, ("c3", "Inter B"), ("906", "Al Hilal"), [("m1", "Lautaro Martínez", "c3")])
    ai.rewrites["and martinez?"] = "Lautaro Martínez goals"
    ai.requests = lambda _: {**GOALS, "player": "Lautaro Martínez"}
    body = plain(TestClient(app), question="and martinez?", earlier=[turn("Top scorer")], chosen={"martinez": None})
    assert body["message"] == answer.nobody("martinez")


def test_a_name_that_was_none_of_these_is_not_asked_about_again_in_the_conversation(ask, ai):
    ai.rewrites["and assists?"] = "Harry Redknapp assists"
    ai.requests = lambda _: {**GOALS, "player": "Harry Redknapp"}
    body = plain(TestClient(app), question="and assists?", earlier=[turn("Harry Redknapp goals")], known={"Harry Redknapp": None})
    assert body["message"] == answer.nobody("Harry Redknapp")


@pytest.mark.parametrize("copied", ["Erling Haaland (Manchester City)", "Erling Haaland"])
def test_a_matching_record_copied_into_a_blank_is_read_as_the_typed_name(ask, ai, copied):
    ai.requests = lambda question: {**GOALS, "player": copied if ai.sent[-1][0] == answer.PICK else "Erling Haaland"}
    assert ask("Erling Haaland goals last 5")["request"] == GOALS


@pytest.mark.parametrize("rewritten", ["Erling Haaland goals in 2007/08", "Erling Haaland goals in 2007"])
def test_a_season_the_app_does_not_have_is_caught_after_the_rewrite(ask, ai, conn, rewritten):
    ai.rewrites["and ten years before 2017?"] = rewritten
    ai.requests = lambda _: {**GOALS, "query": "player_season_stat", "games": None}
    body = ask("and ten years before 2017?", earlier=[turn("Erling Haaland goals last 5")])
    assert (body["message"], body["rewritten"]) == ("I don't have 2007/08. My data covers 2022/23 to 2026/27.", rewritten)
    assert [system for system, _ in ai.sent] == [answer.REWRITE, answer.PICK][:1 if "/" in rewritten else 2]
    assert last_log(conn)["answer_status"] == "no data"


def test_a_follow_up_that_names_a_season_the_app_does_not_have_needs_no_rewrite(ask, ai):
    assert ask("and foden in 2007/08?", earlier=[turn("Erling Haaland goals last 5")])["message"].startswith("I don't have 2007/08.")
    assert ai.sent == []


def test_a_full_name_or_nickname_typed_in_a_follow_up_needs_no_pick(ask, ai):
    earlier = [turn("Erling Haaland goals last 5")]
    ai.rewrites["and for phil foden?"] = FULL["and for Phil Foden?"]
    body = plain(TestClient(app), question="and for phil foden?", earlier=earlier, known={"Erling Haaland": "253989"})
    assert body["headline"] == "Phil Foden has 2 away goals"
    ai.rewrites["and arsenal?"] = "Arsenal last 5 games"
    ai.requests = lambda _: {**BLANK, "query": "team_recent_form", "team": "Arsenal", "games": 5}
    assert plain(TestClient(app), question="and arsenal?", earlier=earlier)["headline"].startswith("Arsenal")


def test_a_club_typed_by_its_nickname_is_kept_in_the_next_follow_up(ask, ai, conn):
    play(conn, 74, 2026, 12, ("c4", "Tottenham Hotspur"), ("906", "Al Hilal"), [("s1", "Ann Bee", "c4")])
    ai.requests = lambda _: {**BLANK, "query": "team_recent_form", "team": "Tottenham Hotspur", "games": 5}
    first = plain(TestClient(app), question="Spurs last 5 games")
    ai.sent.clear()
    ai.rewrites["and at home?"] = "Spurs last 5 games at home"
    body = plain(TestClient(app), question="and at home?", earlier=[turn("Spurs last 5 games", first["card"]["say"])], known=first["names"])
    assert "candidates" not in body and body["rewritten"] == "Tottenham Hotspur last 5 games at home"
    assert [s["question"] for s in sent(ai, answer.PICK)] == [body["rewritten"]]
