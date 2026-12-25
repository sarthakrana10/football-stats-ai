import json
import os
import pathlib
import threading
import uuid
from collections import Counter
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from app import accuracy, ai_db, answer, db, espn
from app.accuracy_set import questions
from app.check_ai import req
from app.verified import library
from tests.stand_in import asked, reply

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
HAALAND = "from player_matches_ai where player = 'Erling Haaland' and season = 2026"
AWAY = "How many goals has Erling Haaland scored away from home this season?"
AWAY_CASE = {"answer_type": "computed", "question": AWAY, "names": {"player": "Haaland"},
             "reference": "select sum(goals) as goals from player_matches_ai where player_id = %(player)s and season = %(season)s and not at_home"}
SEASON = "How many goals has Erling Haaland scored this season?"
SEASON_CASE = {"answer_type": "verified", "question": SEASON, "names": {"player": "Haaland"},
               "reference": {"query": "player_season_stat", "player": "{player}", "stat": "goals"}}
GONE = {**SEASON_CASE, "question": "How many goals has Nobodyatall scored this season?", "names": {"player": "Nobodyatall"}}
GOOD_SQL = {"sql": f"select player, sum(goals) as goals {HAALAND} and not at_home group by player_id, player", "headline": "{1.player}: {1.goals}"}
WRONG_SQL = {**GOOD_SQL, "sql": GOOD_SQL["sql"].replace("sum(goals)", "sum(goals) + 1")}
GOOD_PICK = req("player_season_stat", player="Haaland", stat="goals")
USAGE = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0)
CALL_COST = 1000 * 0.10 / 1e6 + 100 * 0.50 / 1e6


class ScriptedAI:
    def __init__(self):
        self.messages = self
        self.lock = threading.Lock()
        self.sent = []
        self.picks = {SEASON: GOOD_PICK, AWAY: req("none")}
        self.sql = GOOD_SQL
        self.failures = []

    def with_options(self, **options):
        assert options == {"max_retries": 0, "timeout": 120}
        return self

    def create(self, **kwargs):
        with self.lock:
            self.sent.append(kwargs)
            if self.failures:
                raise self.failures.pop(0)
        system = kwargs["system"][0]["text"]
        pick = self.picks[asked(kwargs)]
        if system == answer.COMPUTE:
            return reply(json.dumps(self.sql), USAGE)
        return reply(json.dumps(pick), USAGE)


@pytest.fixture(scope="module")
def schema():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    name = f"test_accuracy_{uuid.uuid4().hex[:8]}"
    with db.connect() as conn:
        conn.execute(f"create schema {name}")
        conn.execute(f"set search_path to {name}")
        db.create_tables(conn)
        for f in FIXTURES.glob("*.json"):
            db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
        db.refresh_ai_views(conn)
        conn.commit()
    yield name
    with db.connect() as conn:
        conn.execute(f"drop schema {name} cascade")
        conn.commit()


@pytest.fixture
def ai(schema, monkeypatch):
    client = ScriptedAI()

    def run_sql(sql, timeout_ms):
        with db.connect() as conn:
            return ai_db.run(conn, sql, schema=schema, timeout_ms=timeout_ms)

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    monkeypatch.setattr(accuracy, "WAITS", (0, 0, 0))
    monkeypatch.setattr(accuracy, "questions", lambda season: [SEASON_CASE, AWAY_CASE, GONE])
    monkeypatch.setattr(answer, "ai_client", lambda: client)
    monkeypatch.setattr(ai_db, "query", run_sql)
    with db.connect() as conn:
        conn.execute("truncate test_runs")
    return client


def saved():
    with db.connect() as conn:
        return conn.execute("select * from test_runs").fetchall()


@pytest.mark.usefixtures("read_by_ai")
def test_a_full_run_asks_everything_three_times_and_saves_one_row(ai, capsys):
    assert accuracy.main(["--spend", "1"]) == 0
    assert len(ai.sent) == 3 * (1 + 2)
    [row] = saved()
    assert row["setup"] == "anthropic:claude@haiku-5.5, low effort"
    assert row["prompt_version"] == answer.PROMPT_VERSION
    assert row["passes"] == 3
    assert float(row["cost_usd"]) == pytest.approx(9 * CALL_COST)
    for answer_type in ("verified", "computed"):
        assert [row[f"{answer_type}_{k}"] for k in ("questions", "correct_pct", "wrong_pct", "bar_met")] == [1, 100, 0, True]
    assert GONE["question"] in capsys.readouterr().out


@pytest.mark.usefixtures("read_by_ai")
def test_a_different_number_is_wrong_and_misses_the_bar(ai, capsys):
    ai.sql = WRONG_SQL
    ai.picks[SEASON] = {**GOOD_PICK, "stat": "assists"}
    accuracy.main(["--spend", "1"])
    [row] = saved()
    for answer_type in ("verified", "computed"):
        assert [row[f"{answer_type}_{k}"] for k in ("correct_pct", "wrong_pct", "bar_met")] == [0, 100, False]
    assert f"WRONG (computed): {AWAY}" in capsys.readouterr().out


def test_an_answer_that_could_not_be_verified_is_neither_correct_nor_wrong(ai):
    ai.sql = {"sql": "select nothing", "headline": "x"}
    accuracy.main(["--spend", "1"])
    [row] = saved()
    assert [row[f"computed_{k}"] for k in ("correct_pct", "wrong_pct", "bar_met")] == [0, 0, False]


def test_without_the_spend_flag_it_only_prints_the_expected_cost(ai, capsys):
    assert accuracy.main([]) == 0
    assert ai.sent == [] and saved() == []
    out = capsys.readouterr().out
    assert "2 questions x 3" in out and "$" in out and "--spend" in out


def test_it_refuses_to_run_in_ci(ai, monkeypatch):
    monkeypatch.setenv("CI", "true")
    with pytest.raises(SystemExit, match="never runs in CI"):
        accuracy.main(["--spend", "1"])
    assert ai.sent == [] and saved() == []


@pytest.mark.usefixtures("read_by_ai")
def test_a_sample_asks_fewer_questions_once_and_is_not_saved(ai):
    assert accuracy.main(["--spend", "1", "--sample", "1"]) == 0
    assert len(ai.sent) == 1 and saved() == []


@pytest.mark.usefixtures("read_by_ai")
def test_the_cap_stops_the_run_before_it_is_passed_and_nothing_is_saved(ai, capsys):
    assert accuracy.main(["--spend", "0.005"]) == 1
    assert 0 < len(ai.sent) < 9
    assert len(ai.sent) * CALL_COST <= 0.005
    assert saved() == []
    assert "not saved" in capsys.readouterr().out


@pytest.mark.usefixtures("read_by_ai")
def test_the_setup_is_chosen_on_the_command_line(ai):
    args = ["--spend", "1", "--model", "other-model", "--effort", "high"]
    with pytest.raises(SystemExit):
        accuracy.main(args)
    assert ai.sent == []
    accuracy.main([*args, "--prices", "1", "5", "0.1", "1.25"])
    assert {(k["model"], k["output_config"]["effort"]) for k in ai.sent} == {("other-model", "high")}
    [row] = saved()
    assert row["setup"] == "other-model, high effort"
    assert float(row["cost_usd"]) == pytest.approx(90 * CALL_COST)


def status_error(code):
    request = httpx.Request("POST", "https://example.com")
    return anthropic.APIStatusError(f"status {code}", response=httpx.Response(code, request=request), body=None)


def test_a_passing_provider_failure_is_retried(ai):
    ai.failures = [status_error(429), status_error(500)]
    assert accuracy.main(["--spend", "1"]) == 0
    assert saved()[0]["verified_correct_pct"] == 100


@pytest.mark.parametrize("failures", [[status_error(401)], [status_error(500)] * 100])
def test_a_provider_that_keeps_failing_stops_the_run_unsaved(ai, failures):
    ai.failures = list(failures)
    assert accuracy.main(["--spend", "1"]) == 1
    assert saved() == []


@pytest.mark.parametrize("pick, sql, verdict", [
    (req("not_in_data"), GOOD_SQL, None), (req("none"), {"sql": "", "headline": ""}, None),
    (GOOD_PICK, GOOD_SQL, "WRONG"), (req("none"), {"sql": "select nothing", "headline": "x"}, "NEITHER"),
])
def test_a_declined_case_is_right_only_if_it_is_refused(ai, monkeypatch, capsys, pick, sql, verdict):
    question = "How many Norway goals has Erling Haaland got?"
    monkeypatch.setattr(accuracy, "questions", lambda season: [{"answer_type": "declined", "question": question, "names": {}, "reference": None}])
    ai.picks[question], ai.sql = pick, sql
    accuracy.main(["--spend", "1", "--sample", "1"])
    out = capsys.readouterr().out
    assert f"declined: {0 if verdict else 100}.0% correct" in out
    assert verdict is None or f"{verdict} (declined): {question}" in out and "expected: a refusal" in out


def test_a_verified_case_can_have_sql_as_its_expected_answer(ai, monkeypatch):
    monkeypatch.setattr(accuracy, "questions", lambda season: [{**AWAY_CASE, "answer_type": "verified"}, {**SEASON_CASE, "answer_type": "computed"}])
    ai.picks[AWAY] = {**GOOD_PICK, "venue": "away"}
    accuracy.main(["--spend", "1"])
    ai.picks[AWAY] = {**GOOD_PICK, "stat": "assists"}
    accuracy.main(["--spend", "1"])
    assert [(r["verified_correct_pct"], r["verified_wrong_pct"], r["computed_correct_pct"]) for r in saved()] == [(100, 0, 100), (0, 100, 100)]


def test_the_report_names_the_cases_answered_the_other_way(ai, monkeypatch, capsys):
    accuracy.main(["--spend", "1"])
    out = capsys.readouterr().out
    assert "Verified cases that got a Computed Answer: 0" in out and "Computed cases that got a Verified Answer: 0" in out
    monkeypatch.setattr(accuracy, "questions", lambda season: [{**AWAY_CASE, "answer_type": "verified"}, {**SEASON_CASE, "answer_type": "computed"}])
    accuracy.main(["--spend", "1"])
    out = capsys.readouterr().out
    assert f"Verified cases that got a Computed Answer: 1\n  {AWAY}\nComputed cases that got a Verified Answer: 1\n  {SEASON}\n" in out
    assert [(r["verified_correct_pct"], r["computed_correct_pct"]) for r in saved()] == [(100, 100)] * 2


def test_a_streak_is_scored_by_every_match_in_it(ai, monkeypatch):
    question = "Manchester City's longest unbeaten run this season"
    pick = req("team_streak", team="Manchester City", stat="unbeaten")
    monkeypatch.setattr(accuracy, "questions", lambda season: [AWAY_CASE, {"answer_type": "verified", "question": question, "names": {"team": "Manchester City"},
                                                                 "reference": {"query": "team_streak", "team": "{team}", "stat": "unbeaten"}}])
    for stat in ("unbeaten", "wins"):
        ai.picks[question] = {**pick, "stat": stat}
        accuracy.main(["--spend", "1"])
    assert [(r["verified_correct_pct"], r["verified_wrong_pct"]) for r in saved()] == [(100, 0), (0, 100)]


def verified_requests():
    return [c for c in questions(2026) if c["answer_type"] == "verified" and isinstance(c["reference"], dict)]


def test_every_verified_query_has_a_verified_case_with_a_request():
    assert {c["reference"]["query"] for c in verified_requests()} == set(library.DEFINITIONS)


def test_no_verified_case_is_sent_to_a_computed_answer(schema):
    with db.connect() as conn:
        conn.execute(f"set search_path to {schema}")
        sent = [c["question"] for c in verified_requests() if answer.another_way(conn, answer.Request(**{**accuracy.BLANKS, **accuracy.filled_request(c)}), c["question"])]
    assert sent == []


def test_every_reference_runs_on_the_local_schema(schema):
    with db.connect() as conn:
        conn.execute(f"set search_path to {schema}")
        found = [accuracy.expected(conn, case) is not None for case in questions(2026)]
        for sql in {c["reference"] for c in questions(2026) if isinstance(c["reference"], str)}:
            conn.execute(sql, {"season": 2026, "player": "1", "second": "2", "third": "3", "team": "1", "opponent": "x", "competition": "eng.1"})
    assert sum(found) > 20


def test_the_set_has_299_verified_68_computed_and_5_declined_questions():
    cases = list(questions(2026))
    assert len({c["question"] for c in cases}) == len(cases)
    assert Counter(c["answer_type"] for c in cases) == {"verified": 299, "computed": 68, "declined": 5}


def computed(proof, headline="Done"):
    return {"answer_type": "computed", "headline": headline, "proof": proof}


@pytest.mark.parametrize("want, ranked, given, correct", [
    ([{"goals": 7}], False, computed([{"player": "A", "away_goals": 7}]), True),
    ([{"goals": 7}], False, computed([{"player": "A", "goals": 5, "apps": 7}]), False),
    ([{"goals": 7}], False, computed([{"player": "A", "goals": 7}, {"player": "B", "goals": 2}], "A has 7"), True),
    ([{"goals": 7}], False, computed([{"player": "A", "goals": 7}, {"player": "B", "goals": 2}], "B has 2"), False),
    ([{"shots_on_target_pct": 45.283}], False, computed([{"pct": 0.45}]), True),
    ([{"goals_per90": 0.87}], False, computed([{"rate": 0.78}]), False),
    ([{"player": "A", "goals": 7}], True, computed([{"rank": 1, "player": "A", "goals": 7}, {"rank": 2, "player": "B", "goals": 6}]), True),
    ([{"player": "B", "goals": 7}], True, computed([{"rank": 1, "player": "A", "goals": 8}, {"rank": 2, "player": "B", "goals": 7}]), False),
    ([{"player": "A", "goals": 7}, {"player": "B", "goals": 7}], True, computed([{"player": "B", "goals": 7}]), False),
    ([{"season": 2025, "goals": 3}, {"season": 2026, "goals": 1}], False, computed([{"season": "2026/27", "goals": 1}, {"season": "2025/26", "goals": 3}]), True),
    ([{"goals": 1}], False, {"answer_type": "verified", "headline": "A: 8 goals (7 Premier League, 1 Champions League)",
                             "request": req("player_season_stat", player="A", stat="goals"), "proof": [{"goals": 7}, {"goals": 1}]}, False),
    ([{"goals": 3}], False, computed([{"player": "A", "total_goals": 7, "games": 3}]), False),
    ([{"games_scored_in": 3}], False, computed([{"player": "A", "matches": 3}]), True),
    ([{"player": "Haaland", "goals": 9}], True, computed([{"player": "Haaland", "goals": 9}, {"player": "Isak", "goals": 8}], "Isak leads with 8"), False),
])
def test_scoring_compares_values_not_wording(want, ranked, given, correct):
    assert accuracy.is_correct({"rows": want, "ranked": ranked}, given) is correct


@pytest.mark.parametrize("stat, correct", [("goals", True), ("goals_and_assists", True), ("assists", False)])
def test_the_same_proof_for_another_stat_is_wrong(stat, correct):
    want = req("player_recent_form", player="A", stat="goals", games=5)
    proof = [{"goals": 4, "assists": 1}]
    given = {"answer_type": "verified", "headline": "x", "request": {**want, "stat": stat}, "proof": proof}
    assert accuracy.is_correct({"request": want, "proof": proof}, given) is correct


def test_a_total_for_every_season_is_judged_season_by_season():
    proof = [{"season": "2025/26", "goals": 2}, {"season": "2025/26", "goals": 1}, {"season": "2026/27", "goals": 4}]
    given = {"answer_type": "verified", "headline": "x", "request": req("player_season_stat", player="A", stat="goals", season="every"), "proof": proof}
    assert accuracy.is_correct({"rows": [{"season": 2025, "goals": 3}, {"season": 2026, "goals": 4}]}, given)
    assert not accuracy.is_correct({"rows": [{"season": 2025, "goals": 4}, {"season": 2026, "goals": 3}]}, given)


@pytest.mark.parametrize("request_, proof, right, wrong", [
    (req("player_by_season", player="A", stat="goals"), [{"season": "2024/25", "games": "n/a", "goals": "n/a"}, {"season": "2025/26", "games": 9, "goals": 3}], {"season": 2025, "goals": 3}, {"season": 2025, "goals": 9}),
    (req("team_by_season", team="A", stat="wins"), [{"season": "2024/25", "games": "n/a", "wins": "n/a"}, {"season": "2025/26", "games": 9, "wins": 3}], {"season": 2025, "wins": 3}, {"season": 2025, "wins": 9}),
    (req("big_games", player="A", stat="goals", at_least=1), [{"goals": 2}, {"goals": 1}], {"games_scored_in": 2}, {"games_scored_in": 3}),
    (req("big_games", player="A", stat="goals", at_least=2), [], {"games_with_two": 0}, {"games_with_two": 1}),
])
def test_the_new_searches_are_judged_by_their_own_numbers(request_, proof, right, wrong):
    given = {"answer_type": "verified", "headline": "x", "request": request_, "proof": proof}
    assert accuracy.is_correct({"rows": [right]}, given)
    assert not accuracy.is_correct({"rows": [wrong]}, given)


@pytest.mark.parametrize("request_, proof", [
    (req("team_ranking", stat="wins"), [{"rank": 1, "team": "A", "played": 9, "wins": 7}, {"rank": 2, "team": "B", "played": 9, "wins": 6}]),
    (req("biggest_results", stat="goals"), [{"rank": 1, "home": "A", "score": "5-4", "away": "B", "goals": 9}, {"rank": 2, "home": "C", "score": "4-4", "away": "D", "goals": 8}]),
    (req("team_comparison", team="A", opponent="B"), [{"team": "A", "competition": "Serie A", "won": 7}, {"team": "B", "competition": "Serie A", "won": 6}]),
    (req("team_recent_form", team="A", games=2), [{"date": "2026-12-12", "score": "3-3", "result": "Draw"}, {"date": "2026-12-08", "score": "1-1", "result": "Draw (won 4-3 on penalties)"}]),
    (req("head_to_head", team="A", opponent="B", games=2), [{"date": "2026-12-12", "score": "3-3", "result": "Draw"}, {"date": "2026-12-08", "score": "1-1", "result": "Draw (A won 4-3 on penalties)"}]),
    (req("team_streak", team="A", stat="wins"), [{"date": "2026-11-03", "opponent": "Ajax", "result": "Win"}, {"date": "2026-11-02", "opponent": "Ajax", "result": "Win"}]),
    (req("favourite_opponents", player="A", stat="goals"), [{"rank": 1, "opponent": "Ajax", "games": 3, "goals": 6}, {"rank": 2, "opponent": "PSV", "games": 4, "goals": 5}]),
])
def test_queries_scored_by_every_row(request_, proof):
    linked = [{**r, "url": "x"} for r in proof]
    verified = {"answer_type": "verified", "headline": "x", "request": request_, "proof": linked}
    for want in ({"rows": proof}, {"request": request_, "proof": linked}):
        for given in (verified, computed(proof)):
            assert accuracy.is_correct(want, given)
            assert not accuracy.is_correct(want, {**given, "proof": linked[:1]})
            assert not accuracy.is_correct(want, {**given, "proof": [linked[0], {**linked[1], [*proof[1]][-1]: 1}]})
    # Unlike for a Team season record, every column is needed.
    assert not accuracy.is_correct({"request": request_, "proof": linked}, computed([{[*r][-1]: [*r.values()][-1]} for r in proof]))


@pytest.mark.parametrize("column, right, others", [("away_wins", 6, (10, 3, 1, 20, 4, 5)), ("away_goals", 20, (4, 6, 10))])
def test_a_team_record_is_judged_by_the_number_asked_for(column, right, others):
    given = {"answer_type": "verified", "headline": "x", "request": req("team_season_record", team="A", venue="away"),
             "proof": [{"competition": "Premier League", "played": 10, "won": 6, "drawn": 3, "lost": 1, "goals for": 20, "goals against": 4, "clean sheets": 5}]}
    assert accuracy.is_correct({"rows": [{column: right}]}, given)
    assert not any(accuracy.is_correct({"rows": [{column: other}]}, given) for other in others)


def test_a_team_record_is_scored_by_its_total_and_the_columns_an_answer_shows():
    request_ = req("team_season_record", team="A")
    total = {"played": 11, "won": 7, "drawn": 3, "lost": 1, "goals for": 22, "goals against": 4, "clean sheets": 6}
    proof = [{"competition": "Serie A", **total, "played": 10, "won": 6, "url": "x"}, {"competition": "Champions League", **total, "played": 1, "won": 1, "url": "x"},
             {"competition": "All competitions", **total, "url": "x"}]
    want = {"request": request_, "proof": proof}
    verified = {"answer_type": "verified", "headline": "x", "request": request_, "proof": proof}
    assert accuracy.is_correct(want, verified)
    assert not accuracy.is_correct(want, {**verified, "proof": proof[:1]})
    assert accuracy.is_correct({"rows": [{"won": 7}]}, verified) and not accuracy.is_correct({"rows": [{"won": 6}]}, verified)
    assert accuracy.is_correct(want, computed([{"clean_sheets": 6}])) and not accuracy.is_correct(want, computed([{"clean_sheets": 5}]))
    assert accuracy.is_correct(want, computed([{"team": "A", "won": 7, "lost": 1}])) and not accuracy.is_correct(want, computed([{"team": "A", "won": 7, "lost": 2}]))


@pytest.mark.parametrize("request_, proof, right, wrong", [
    (req("player_recent_form", player="A", stat="xg", games=2), [{"score": "1-0", "xG": 0.5}, {"score": "2-0", "xG": "n/a"}, {"score": "2-0", "xG": 1.25}], {"xg": 1.75}, {"xg": 1.25}),
    (req("player_recent_form", player="A", games=2), [{"goals": 2, "assists": 0}, {"goals": 1, "assists": 1}], {"goals": 3, "assists": 1}, {"goals": 3, "assists": 0}),
    (req("player_season_stat", player="A", stat="assists"), [{"assists": 2}, {"assists": 1}], {"assists": 3}, {"assists": 2}),
    (req("player_season_stat", player="A", stat="shots_on_target"), [{"shots on target": 2}, {"shots on target": 1}], {"shots_on_target": 3}, {"shots_on_target": 2}),
])
def test_a_players_games_are_scored_by_their_total(request_, proof, right, wrong):
    given = {"answer_type": "verified", "headline": "x", "request": request_, "proof": [{**r, "url": "x"} for r in proof]}
    assert accuracy.is_correct({"rows": [right]}, given)
    assert not accuracy.is_correct({"rows": [wrong]}, given)


def test_xg_is_scored_by_its_own_column_and_not_by_another_number():
    want = {"request": req("player_recent_form", player="A", stat="xg", games=1), "proof": [{"score": "1-0", "xG": 1.75, "url": "x"}]}
    assert accuracy.is_correct(want, computed([{"xg": 1.75}]))
    assert not accuracy.is_correct(want, computed([{"xg": 9, "goals": 1.75}]))


def test_a_player_comparison_is_scored_by_each_players_total():
    row = lambda player, competition, goals: {"player": player, "competition": competition, "goals": goals, "url": "x"}
    given = {"answer_type": "verified", "headline": "x", "request": req("player_comparison", player="A", opponent="B", stat="goals"),
             "proof": [row("A", "Serie A", 3), row("A", "Champions League", 2), row("A", "All competitions", 5), row("B", "Serie A", 4)]}
    assert accuracy.is_correct({"rows": [{"player": "A", "goals": 5}, {"player": "B", "goals": 4}]}, given)
    assert not accuracy.is_correct({"rows": [{"player": "A", "goals": 3}, {"player": "B", "goals": 4}]}, given)


def test_a_rate_ranking_is_judged_by_the_player_and_the_rate():
    given = {"answer_type": "verified", "headline": "Best goals per 90: A with 0.8", "request": req("rate_ranking", stat="goals_per90", competition="eng.1"),
             "proof": [{"rank": 1, "player": "A", "goals": 4, "minutes": 450, "goals per 90": 0.8}, {"rank": 2, "player": "B", "goals": 3, "minutes": 450, "goals per 90": 0.6}]}
    assert accuracy.is_correct({"rows": [{"player": "A", "goals_per90": 0.8}], "ranked": True}, given)
    assert not accuracy.is_correct({"rows": [{"player": "A", "goals_per90": 4}], "ranked": True}, given)


def test_top_players_are_scored_as_a_ranking_of_the_length_asked_for():
    request_ = req("top_players", stat="goals", limit=1)
    row = lambda rank, player, total: {"rank": rank, "player": player, "total": total, "url": "x"}
    want = {"request": request_, "proof": [row(1, "Haaland", 7)]}
    verified = {"answer_type": "verified", "headline": "x", "request": request_, "proof": [row(1, "Haaland", 7)]}
    assert accuracy.is_correct(want, verified)
    assert accuracy.is_correct(want, {**verified, "proof": [row(1, "Haaland", 7), row(2, "Isak", 6)]})
    assert not accuracy.is_correct(want, {**verified, "proof": [row(1, "Isak", 7)]})
    assert accuracy.is_correct(want, computed([{"player": "Haaland", "goals": 7}, {"player": "Isak", "goals": 6}]))
    assert not accuracy.is_correct(want, computed([{"player": "Haaland", "goals": 7}, {"player": "Isak", "goals": 6}], "Isak leads with 6"))


@pytest.mark.parametrize("request_, proof", [
    (req("competition_table", competition="eng.1"), [{"rank": 1, "team": "A", "points": "34"}, {"rank": 2, "team": "B", "points": "28"}]),
    (req("rate_ranking", stat="goals_per90", competition="eng.1"), [{"rank": 1, "player": "A", "goals": 4, "goals per 90": 0.8}, {"rank": 2, "player": "B", "goals": 3, "goals per 90": 0.6}]),
])
def test_a_table_and_a_rate_ranking_are_not_cut_to_length(request_, proof):
    want = {"request": request_, "proof": proof[:1]}
    given = {"answer_type": "verified", "headline": "x", "request": request_, "proof": proof}
    assert not accuracy.is_correct(want, given)
    assert accuracy.is_correct({**want, "proof": proof}, given)


@pytest.mark.usefixtures("read_by_ai")
def test_an_answer_that_followed_a_first_choice_is_marked(ai, capsys, monkeypatch):
    by_surname = [{**case, "question": case["question"].replace("Erling ", "")} for case in (SEASON_CASE, AWAY_CASE)]
    monkeypatch.setattr(accuracy, "questions", lambda season: by_surname)
    accuracy.main(["--spend", "1", "--sample", "2"])
    out = capsys.readouterr().out
    assert "2 of 2 answers followed a first choice, 0 of them wrong" in out
    ai.picks[SEASON] = {**GOOD_PICK, "stat": "assists"}
    accuracy.main(["--spend", "1", "--sample", "2"])
    out = capsys.readouterr().out
    assert "picked:   Haaland = Erling Haaland (the first choice)" in out and "1 of them wrong" in out
