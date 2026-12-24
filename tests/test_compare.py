import json
import os
import re

import anthropic
import httpx
import psycopg
import pytest

from app import check_names, compare
from app.compare import figures
from tests.test_accuracy import schema  # noqa: F401

SQL = "select 'Made Up' as player, 3 as goals"
CASES = [
    {"id": "u1", "group": "plain", "question": "Most trial goals?", "previous": [], "sql": SQL, "accept": ""},
    {"id": "u2", "group": "conversation", "question": "And this season?", "previous": ["Trial goals?", "And assists?"], "sql": SQL, "accept": ""},
    {"id": "u3", "group": "plain", "question": "How many trial managers?", "previous": [], "sql": None, "accept": ""},
]


@pytest.fixture
def run(schema, tmp_path, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    monkeypatch.setenv("AI_DATABASE_URL", os.environ["DATABASE_URL"])
    questions = tmp_path / "unseen.json"
    questions.write_text(json.dumps(CASES))

    def go(*args):
        args = ["HEAD", str(compare.ROOT), "--questions", str(questions), "--results", str(tmp_path / "results"), *args]
        code = compare.main(args)
        [details] = (tmp_path / "results").glob("*.json")
        return code, capsys.readouterr().out, json.loads(details.read_text())

    return go


def test_a_trial_with_the_stand_in_ai_compares_two_versions(run):
    code, out, details = run("--trial", "--spend", "1")
    assert code == 0, out
    assert "3 questions x 3" in out
    table = {line[:24].strip(): line[24:].split() for line in out.splitlines()}
    assert table["Correct"][:2] == ["66.7%", "66.7%"] and table["Wrong"][:2] == ["33.3%", "33.3%"]
    assert table["Correct, conversation"] == ["100.0%", "100.0%"]
    assert all(re.fullmatch(r"\$0\.000\d\d", cost) for cost in table["AI cost per question"][:2])
    assert [len(details["answers"][v]) for v in ("before", "after")] == [9, 9]
    assert not any(c["question"] in out for c in CASES)
    assert table["Held for a pick"] == ["0", "0"]


def test_questions_held_for_a_pick_are_counted_and_marked(run, tmp_path):
    case = {"id": "u4", "group": "plain", "question": "How many goals does halland have?", "previous": [], "sql": SQL, "accept": ""}
    (tmp_path / "unseen.json").write_text(json.dumps([*CASES, case]))
    code, out, details = run("--trial", "--spend", "1", "--passes", "1")
    assert code == 0, out
    table = {line[:24].strip(): line[24:].split() for line in out.splitlines()}
    assert table["Held for a pick"][1] == "1" and table["Wrong after a first pick"][1] == "0"
    assert {r["id"]: r["picked_first"] for r in details["answers"]["after"]} == {"u1": [], "u2": [], "u3": [], "u4": ["halland = Erling Haaland"]}


def test_a_name_picked_first_stays_picked_in_a_conversation(schema, monkeypatch):  # noqa: F811
    asked = []

    def respond(body, conn, ai, state, run_sql):
        asked.append(body)
        if "halland" in body.question:
            return {"message": "Who?", "candidates": [{"written": "halland", "at": [[0, 7]], "options": [{"id": "253989", "name": "Erling Haaland"}]}]}
        return {"headline": "5 goals", "request": {"query": "none"}, "names": {"Erling Haaland": "253989"}}

    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    monkeypatch.setattr(compare.page, "respond", respond)
    given = compare.ask_case(compare.StandInAI(), {"id": "u5", "previous": ["halland goals"], "question": "And assists?"})
    assert given["picked_first"] == ["halland = Erling Haaland"]
    assert asked[1].chosen == {"Erling Haaland": "253989"}
    assert (asked[2].earlier[0].question, asked[2].known) == ("Erling Haaland goals", {"Erling Haaland": "253989"})


def test_a_slow_reference_query_is_tried_again(monkeypatch):
    tries = []

    def slow_once(sql, timeout_ms):
        tries.append(sql)
        if len(tries) == 1:
            raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")
        return [{"goals": 3}]

    monkeypatch.setattr(compare.ai_db, "query", slow_once)
    monkeypatch.setattr(compare.time, "sleep", lambda seconds: None)
    assert compare.right_rows(CASES[:1]) == {"u1": [{"goals": 3}]}


def test_misspelled_names_are_scored_without_showing_them(schema, tmp_path, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    sql = "select sum(goals) from player_matches_ai where player = 'Erling Haaland' and competition = 'eng.1'"
    path = tmp_path / "names.json"
    path.write_text(json.dumps([{"id": "m1", "question": "halland goals", "sql": sql}, {"id": "m2", "question": "Top scorers", "sql": sql}]))
    check_names.main(path)
    assert capsys.readouterr().out == "The right name was offered for 1 of 2 misspelled names, and came first for 1.\n"


def test_the_run_stops_at_the_cap_and_prints_no_comparison(run):
    code, out, details = run("--trial", "--spend", "0.01")
    assert code == 1
    assert "Not finished" in out and "Before" not in out
    assert 0 < details["spent"] <= 0.01


def test_a_dropped_call_still_counts_towards_the_cap(tmp_path, monkeypatch):
    calls = []

    class Dropping:
        max_retries = 2
        messages = property(lambda self: self)

        def with_options(self, **options):
            return self

        def create(self, **kwargs):
            calls.append(kwargs)
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.com"))

    ledger = tmp_path / "spent"
    ledger.write_text("0")
    call = {"system": "", "messages": [], "output_config": {}, "max_tokens": 4000}
    with pytest.raises(compare.Stopped):
        compare.CappedAI(Dropping(), str(ledger), 0.005).create(**call)
    assert (len(calls), float(ledger.read_text()) > 0.004) == (2, True)


def answered(verdict, seconds=1.0, cost=0.001, picked=()):
    return {"verdict": verdict, "seconds": seconds, "cost": cost, "picked_first": picked}


def test_the_numbers_count_wrong_and_not_answered_separately():
    results = [answered(v, s) for v, s in zip(["correct"] * 6 + ["partly", "wrong", "wrong", "not answered"], range(1, 11))]
    s = figures(results)
    assert [s[k] for k in ("correct", "partly", "wrong", "not answered")] == [60, 10, 20, 10]
    assert (s["typical"], s["slow"], s["slowest"]) == (5.5, 9, 10)
    assert s["cost"] == pytest.approx(0.001)


def test_wrong_answers_after_a_first_pick_are_counted_on_their_own():
    s = figures([answered("wrong", picked=["x = X"]), answered("wrong"), answered("correct", picked=["x = X"])])
    assert (s["held"], s["wrong_after_pick"]) == (2, 1)


@pytest.mark.parametrize("given, sql, mark", [
    ({"headline": None, "message": "Pick one", "candidates": [1]}, SQL, "not answered"),
    ({"headline": None, "message": "I can't answer that", "candidates": None}, SQL, "not answered"),
    ({"headline": None, "message": "I can't answer that", "candidates": None}, None, "correct"),
    ({"headline": None, "message": None, "candidates": None}, None, "not answered"),
    ({"headline": "3 managers", "message": None, "candidates": None}, None, "wrong"),
])
def test_what_code_can_grade_is_not_sent_to_the_ai(given, sql, mark):
    assert compare.judge(None, {"sql": sql}, given, None, None)[0] == mark


def test_a_paid_run_is_refused_in_ci_and_without_a_cap(monkeypatch):
    monkeypatch.setenv("CI", "true")
    with pytest.raises(SystemExit, match="never runs in CI"):
        compare.main(["main", "--spend", "1"])
    monkeypatch.delenv("CI")
    with pytest.raises(SystemExit):
        compare.main(["main"])
