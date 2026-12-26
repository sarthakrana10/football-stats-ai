from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import answer, db, runware
from app.main import app, get_client, get_conn
from tests.stand_in import StandInAI, post_picking

NONE = {"team": None, "opponent": None, "competition": None, "limit": None}

QUESTIONS = {
    "Haaland goals last 5": {"query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5, **NONE},
    "Colwill goals last game": {"query": "player_recent_form", "player": "Levi Colwill", "stat": "goals", "games": 1, **NONE},
    "Neto assists last game": {"query": "player_recent_form", "player": "Pedro Neto", "stat": "assists", "games": 1, **NONE},
    "Erling Haaland goals last 5".ljust(300): {"query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5, **NONE},
    "Foden last 3": {"query": "player_recent_form", "player": "Foden", "stat": "goals_and_assists", "games": 3, **NONE},
    "Nobodyatall recent form": {"query": "player_recent_form", "player": "Nobodyatall", "stat": "goals", "games": 5, **NONE},
    "Colwill season goals": {"query": "player_season_stat", "player": "Levi Colwill", "stat": "goals", "games": None, **NONE},
    "Neto season assists": {"query": "player_season_stat", "player": "Pedro Neto", "stat": "assists", "games": None, **NONE},
    "Haaland season goals": {"query": "player_season_stat", "player": "Haaland", "stat": "goals", "games": None, **NONE},
    "Nobodyatall season goals": {"query": "player_season_stat", "player": "Nobodyatall", "stat": "goals", "games": None, **NONE},
    "Top 2 scorers": {"opponent": None, "query": "top_players", "player": None, "stat": "goals", "games": None, "team": None, "competition": "eng.1", "limit": 2},
    "Top assist": {"opponent": None, "query": "top_players", "player": None, "stat": "assists", "games": None, "team": None, "competition": "eng.1", "limit": 1},
    "Top scorers nowhere": {"opponent": None, "query": "top_players", "player": None, "stat": "goals", "games": None, "team": None, "competition": None, "limit": 5},
    "Top scorers in La Liga": {"opponent": None, "query": "top_players", "player": None, "stat": "goals", "games": None, "team": None, "competition": "esp.1", "limit": 5},
    "City form": {"opponent": None, "query": "team_recent_form", "team": "Manchester City", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "Arsenal form": {"opponent": None, "query": "team_recent_form", "team": "Arsenal", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "Nobody FC form": {"opponent": None, "query": "team_recent_form", "team": "Nobody FC", "player": None, "stat": None, "games": 5, "competition": None, "limit": None},
    "Haaland v Foden": {"query": "player_comparison", "player": "Haaland", "stat": "goals_and_assists", "games": None, "team": None, "opponent": "Foden", "competition": None, "limit": None},
    "Haaland v Foden goals": {"query": "player_comparison", "player": "Haaland", "stat": "goals", "games": None, "team": None, "opponent": "Foden", "competition": None, "limit": None},
    "Haaland v Haaland": {"query": "player_comparison", "player": "Haaland", "stat": "goals", "games": None, "team": None, "opponent": "Haaland", "competition": None, "limit": None},
    "Haaland v Nobodyatall": {"query": "player_comparison", "player": "Haaland", "stat": "goals", "games": None, "team": None, "opponent": "Nobodyatall", "competition": None, "limit": None},
    "Haaland v no one": {"query": "player_comparison", "player": "Haaland", "stat": "goals", "games": None, "team": None, "opponent": None, "competition": None, "limit": None},
    "Haaland as a team": {"query": "team_recent_form", "player": None, "stat": None, "games": 5, **{**NONE, "team": "Haaland"}},
    "Who is the most underrated player?": {"query": "none", "player": None, "stat": None, "games": None, **NONE,
        "rephrasings": ["Top 10 scorers in the Premier League", "Top 10 players by assists in the Premier League", "Top 5 scorers in La Liga"]},
    "Haaland goals last 5, is he the best?": {"query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5, **NONE,
        "rephrasings": ["Top 10 scorers", "Haaland v Foden"]},
    "James recent form": {"query": "player_recent_form", "player": "James", "stat": "goals", "games": 5, **NONE},
}


def without_id(body):
    return {k: v for k, v in body.items() if k not in ("question_id", "names")}


@pytest.fixture
def ask(conn):
    conn.execute("savepoint test_ask")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda question: QUESTIONS[question])
    client = TestClient(app)

    def post(question, ip="203.0.113.7", key=None, **extra):
        headers = {"x-forwarded-for": ip, **({} if key is None else {"x-test-key": key})}
        return without_id(post_picking(client, {"question": question, **extra}, headers=headers).json())

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_ask")


def test_goals_in_last_5_include_a_penalty(ask):
    body = ask("Haaland goals last 5")
    assert body["headline"] == "Erling Haaland (Manchester City): 4 goals in his last 5 games"
    assert [(r["date"], r["goals"]) for r in body["proof"]] == [
        ("2026-12-12", 1), ("2026-12-05", 1), ("2026-12-02", 1), ("2026-11-29", 1), ("2026-11-21", 0),
    ]
    assert body["proof"][1]["opponent"] == "Brentford (A)"
    assert body["source"] == "ESPN"


def test_answer_shows_when_the_data_was_last_synced(ask, conn):
    db.mark_synced(conn, datetime(2026, 12, 12, 18, 30, tzinfo=timezone.utc))
    assert ask("Haaland goals last 5")["data_as_of"] == "2026-12-12T18:30:00+00:00"
    assert ask("Top 2 scorers")["data_as_of"] == "2026-12-12T18:30:00+00:00"


def test_own_goal_is_not_credited_to_the_player(ask):
    colwill = ask("Colwill goals last game")
    assert colwill["headline"] == "Levi Colwill (Chelsea): 1 goal in his last 1 game"
    assert colwill["proof"][0]["score"] == "3-3"
    neto = ask("Neto assists last game")
    assert neto["headline"] == "Pedro Neto (Chelsea): 2 assists in his last 1 game"


def test_every_default_a_verified_answer_applied_is_labelled(ask):
    assert ask("Haaland goals last 5")["assumptions"] == []
    assert ask("City form")["assumptions"] == ["Last 5 matches"]
    assert ask("Top 2 scorers")["assumptions"] == ["Season: 2026/27"]
    assert ask("Haaland v Foden")["assumptions"] == ["Season: 2026/27", "All competitions", "Stat: goals and assists"]


def test_unused_substitute_is_not_an_appearance(ask):
    body = ask("Foden last 3")
    assert [r["date"] for r in body["proof"]] == ["2026-12-05", "2026-11-29", "2026-11-21"]


def test_summary_is_written_by_code_from_a_proof_row(ask):
    assert ask("Haaland goals last 5")["summary"] == "Most goals in a game: 1, against Chelsea (H) on 2026-12-12."
    assert ask("City form")["summary"] == "Latest: Draw against Chelsea (Home), 3-3, on 2026-12-12."
    assert ask("Top 2 scorers")["summary"] == "Erling Haaland leads with 4."
    assert ask("Top assist")["summary"] == "Jérémy Doku and Pedro Neto lead with 2."


def test_each_answer_is_verified_and_says_how_the_question_was_read(ask):
    body = ask("Haaland goals last 5")
    assert body["answer_type"] == "verified"
    assert body["read_as"] == "Player recent form: Erling Haaland (Manchester City), goals, last 5 games"
    assert ask("City form")["read_as"] == "Team recent form: Manchester City, last 5 matches"
    assert ask("Top 2 scorers")["read_as"] == "Top players: goals, Premier League, top 2, 2026/27"
    assert ask("Haaland season goals")["read_as"] == "Player season stat: Erling Haaland (Manchester City), goals, all competitions, 2026/27"
    assert ask("Haaland v Foden")["read_as"] == (
        "Player comparison: Erling Haaland (Manchester City), Phil Foden (Manchester City), goals and assists, all competitions, 2026/27"
    )


def test_a_player_never_fills_a_team_blank(ask):
    assert ask("Haaland as a team") == {
        "message": answer.COULDNT_VERIFY
    }


def test_an_opinion_question_is_declined_with_two_measurable_rephrasings(ask):
    assert ask("Who is the most underrated player?") == {
        "message": answer.OPINION,
        "rephrasings": ["Top 10 scorers in the Premier League", "Top 10 players by assists in the Premier League"],
    }


def test_a_factual_question_is_never_declined_as_an_opinion(ask):
    body = ask("Haaland goals last 5, is he the best?")
    assert body["headline"] == "Erling Haaland (Manchester City): 4 goals in his last 5 games"
    assert "rephrasings" not in body


def test_player_not_found(ask):
    assert ask("Nobodyatall recent form") == {
        "message": answer.nobody("Nobodyatall")
    }


def test_top_scorers(ask):
    body = ask("Top 2 scorers")
    assert body["headline"] == "Premier League, most goals this season: top 2"
    assert [(r["rank"], r["player"], r["total"]) for r in body["proof"]] == [
        (1, "Erling Haaland", 4), (2, "Enzo Fernández", 2),
    ]
    assert body["source"] == "ESPN"


def test_players_tied_at_the_cut_off_are_all_included(ask):
    body = ask("Top assist")
    assert [(r["rank"], r["player"], r["total"]) for r in body["proof"]] == [
        (1, "Jérémy Doku", 2), (1, "Pedro Neto", 2),
    ]
    assert body["headline"] == "Premier League, most assists this season: top 1 (2 players, as ties at the cut-off are included)"
    assert body["summary"] == "Jérémy Doku and Pedro Neto lead with 2."
    assert body["card"]["say"] == "Jérémy Doku and Pedro Neto lead the Premier League with 2 assists this season."
    assert body["card"]["chips"] == ["What about all five seasons?", "Jérémy Doku last 5 games", "Premier League table"]


def test_top_players_with_no_competition_counts_them_all(ask):
    assert ask("Top scorers nowhere")["headline"].startswith("All competitions, most goals this season: top 5")


def test_top_players_with_no_matches_yet(ask):
    assert ask("Top scorers in La Liga") == {"message": "No goals recorded in La Liga this season yet."}


def test_team_recent_form_counts_results(ask):
    body = ask("City form")
    assert body["headline"] == "Manchester City: 1 win, 4 draws and 0 losses in their last 5 matches"
    assert [(r["date"], r["opponent"], r["venue"], r["score"], r["result"]) for r in body["proof"]] == [
        ("2026-12-12", "Chelsea", "Home", "3-3", "Draw"),
        ("2026-12-05", "Brentford", "Away", "1-1", "Draw"),
        ("2026-12-02", "Leeds United", "Home", "2-0", "Win"),
        ("2026-11-29", "Arsenal", "Away", "2-2", "Draw"),
        ("2026-11-21", "Fulham", "Home", "1-1", "Draw"),
    ]
    assert body["proof"][0]["url"] == "https://www.espn.com/soccer/match/_/gameId/401878742"
    assert body["season"] == "2026/27"


def test_team_with_fewer_matches_than_asked(ask):
    body = ask("Arsenal form")
    assert body["headline"] == "Arsenal: 0 wins, 1 draw and 0 losses in their last 1 match (only 1 in the last five seasons)"


def test_team_not_found(ask):
    assert ask("Nobody FC form") == {
        "message": answer.nobody("Nobody FC")
    }


def test_31st_question_in_an_hour_is_refused_with_when_to_ask_again(ask):
    for _ in range(30):
        assert "headline" in ask("Haaland goals last 5")
    body = ask("Haaland goals last 5")
    assert set(body) == {"message"}
    assert "30 questions an hour" in body["message"]
    assert "ask again in 60 minutes" in body["message"]


def test_the_hourly_limit_is_per_visitor(ask):
    for _ in range(30):
        ask("Haaland goals last 5")
    assert "headline" in ask("Haaland goals last 5", ip="198.51.100.9")


def test_questions_older_than_an_hour_stop_counting(ask, conn):
    for _ in range(30):
        ask("Haaland goals last 5")
    conn.execute("update asks set asked_at = now() - interval '61 minutes'")
    assert "headline" in ask("Haaland goals last 5")


def test_refused_questions_do_not_extend_the_wait(ask, conn):
    for _ in range(30):
        ask("Haaland goals last 5")
    conn.execute("update asks set asked_at = now() - interval '50 minutes'")
    for _ in range(3):
        body = ask("Haaland goals last 5")
    assert "ask again in 10 minutes" in body["message"]


def test_501st_question_in_a_day_is_refused_for_everyone(ask, conn):
    conn.execute(
        "insert into asks select 'visitor-' || n, now() - interval '5 hours' from generate_series(1, 500) n"
    )
    body = ask("Haaland goals last 5")
    assert set(body) == {"message"}
    assert "500 questions" in body["message"]
    assert "ask again in 19 hours" in body["message"]


@pytest.mark.parametrize("used_up", [
    "insert into asks select encode(sha256('203.0.113.7'), 'hex'), now() from generate_series(1, 30)",
    "insert into asks select 'visitor-' || n, now() from generate_series(1, 500) n",
])
def test_the_test_key_skips_both_limits_and_is_not_counted(ask, conn, monkeypatch, used_up):
    monkeypatch.setenv("TEST_KEY", "the-key")
    used = conn.execute(used_up).rowcount
    assert "headline" in ask("Haaland goals last 5", key="the-key")
    assert conn.execute("select count(*) as n from asks").fetchone()["n"] == used
    assert set(ask("Haaland goals last 5")) == {"message"}
    assert set(ask("Haaland goals last 5", key="wrong")) == {"message"}


@pytest.mark.parametrize("on_server", [{}, {"TEST_KEY": ""}])
def test_without_a_test_key_on_the_server_every_question_is_counted(ask, conn, monkeypatch, on_server):
    monkeypatch.delenv("TEST_KEY", raising=False)
    for name, value in on_server.items():
        monkeypatch.setenv(name, value)
    ask("Haaland goals last 5", key="")
    assert conn.execute("select count(*) as n from asks").fetchone()["n"] == 1


def test_the_visitor_is_stored_only_as_a_hash(ask, conn):
    ask("Haaland goals last 5", ip="203.0.113.7, 10.0.0.1")
    visitors = [r["visitor"] for r in conn.execute("select visitor from asks")]
    assert len(visitors) == 1
    assert "203.0.113.7" not in visitors[0]
    assert len(visitors[0]) == 64


def test_question_over_300_characters_is_refused_without_counting(ask, conn):
    body = ask("a" * 301)
    assert body == {"message": "That question is too long. Please keep it to 300 characters or fewer."}
    assert conn.execute("select count(*) as n from asks").fetchone()["n"] == 0
    assert "headline" in ask("Haaland goals last 5")


def test_question_of_exactly_300_characters_is_accepted(ask):
    assert "headline" in ask("Erling Haaland goals last 5".ljust(300), chosen={"Erling Haaland": "253989"})


def test_season_stat_counts_a_penalty_and_lists_each_appearance(ask):
    body = ask("Haaland season goals")
    assert body["headline"] == "Erling Haaland (Manchester City): 4 goals this season"
    assert [(r["date"], r["goals"]) for r in body["proof"]] == [
        ("2026-12-12", 1), ("2026-12-05", 1), ("2026-12-02", 1), ("2026-11-29", 1), ("2026-11-21", 0),
    ]
    assert body["proof"][0]["url"].startswith("https://www.espn.com/soccer/match/")


def test_season_stat_does_not_credit_an_own_goal(ask):
    assert ask("Colwill season goals")["headline"] == "Levi Colwill (Chelsea): 1 goal this season"
    assert ask("Neto season assists")["headline"] == "Pedro Neto (Chelsea): 2 assists this season"


def test_season_stat_player_not_found(ask):
    assert ask("Nobodyatall season goals")["message"] == answer.nobody("Nobodyatall")


def test_examples_are_computed_without_the_ai_and_stored(conn, ask):
    db.mark_synced(conn, datetime(2026, 12, 12, 18, 30, tzinfo=timezone.utc))
    answer.compute_examples(conn)
    examples = TestClient(app).get("/api/examples").json()
    assert examples[0]["question"] == "Erling Haaland's goals in his last 5 games"
    assert examples[0]["answer"]["headline"] == "Erling Haaland (Manchester City): 4 goals in his last 5 games"
    assert examples[0]["answer"]["summary"] == "Most goals in a game: 1, against Chelsea (H) on 2026-12-12."
    assert examples[0]["answer"]["read_as"] == "Player recent form: Erling Haaland (Manchester City), goals, last 5 games"
    assert examples[0]["answer"]["data_as_of"] == "2026-12-12T18:30:00+00:00"
    assert examples[0]["answer"]["request"]["player"] == "Erling Haaland"
    assert "Top 5 scorers in the Premier League" in [e["question"] for e in examples]


def test_examples_do_not_count_and_still_answer_at_the_limit(conn, ask):
    answer.compute_examples(conn)
    for _ in range(db.HOURLY_LIMIT):
        assert "headline" in ask("Haaland goals last 5")
    assert "limit" in ask("Haaland goals last 5")["message"]
    examples = TestClient(app).get("/api/examples", headers={"x-forwarded-for": "203.0.113.7"}).json()
    assert examples and all("headline" in e["answer"] for e in examples)
    assert conn.execute("select count(*) as n from asks").fetchone()["n"] == db.HOURLY_LIMIT


def test_recomputing_examples_replaces_the_stored_ones(conn, ask):
    answer.compute_examples(conn)
    answer.compute_examples(conn)
    questions = [e["question"] for e in TestClient(app).get("/api/examples").json()]
    assert len(questions) == len(set(questions))


def test_comparison_shows_both_players_totals_with_a_competition_split(ask):
    body = ask("Haaland v Foden")
    assert body["headline"].startswith("Erling Haaland (Manchester City): 4 goals and ")
    assert "Phil Foden (Manchester City): " in body["headline"]
    assert body["season"] == "2026/27"
    players = [r["player"] for r in body["proof"]]
    assert players[0] == "Erling Haaland" and "Phil Foden" in players
    assert all(r["competition"] and "url" in r for r in body["proof"])
    assert body["proof"][0]["url"].startswith("https://www.espn.com/soccer/player/")


def test_comparison_on_one_stat_lists_only_that_stat(ask):
    body = ask("Haaland v Foden goals")
    assert all("goals" in r and "assists" not in r for r in body["proof"])


def test_comparison_needs_two_different_players(ask):
    assert "two different players" in ask("Haaland v Haaland")["message"]
    assert "two players" in ask("Haaland v no one")["message"]


def test_comparison_player_not_found(ask):
    assert ask("Haaland v Nobodyatall")["message"] == answer.nobody("Nobodyatall")


def test_ai_client_goes_to_runware_with_the_runware_key(monkeypatch):
    monkeypatch.setenv("RUNWARE_API_KEY", "rw-test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert get_client().key == "rw-test-key"
    assert runware.URL == "https://api.runware.ai"


def test_every_ai_call_uses_the_runware_haiku_model_and_a_cached_prompt(conn):
    models = []
    systems = []

    class RecordingAI(StandInAI):
        def create(self, **kwargs):
            models.append(kwargs["model"])
            systems.append(kwargs["system"])
            return super().create(**kwargs)

    conn.execute("savepoint models")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: RecordingAI(lambda question: QUESTIONS["Haaland goals last 5"])
    try:
        post_picking(TestClient(app), {"question": "Haaland goals last 5"}, headers={"x-forwarded-for": "203.0.113.9"})
    finally:
        app.dependency_overrides.clear()
        conn.execute("rollback to savepoint models")
    assert models == ["anthropic:claude@haiku-5.5"]
    assert [[b["cache_control"] for b in system] for system in systems] == [[{"type": "ephemeral"}]]
