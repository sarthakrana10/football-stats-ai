import json
import os

import pytest

from app import compare
from app.compare import summary
from tests.test_accuracy import schema  # noqa: F401

SQL = "select 'Trial Player' as player, 3 as goals"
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
    assert table["AI cost per question"][:2] == ["$0.00045", "$0.00045"]
    assert [len(details["answers"][v]) for v in ("before", "after")] == [9, 9]
    assert not any(c["question"] in out for c in CASES)


def test_the_run_stops_at_the_cap_and_prints_no_comparison(run):
    code, out, details = run("--trial", "--spend", "0.01")
    assert code == 1
    assert "Not finished" in out and "Before" not in out
    assert 0 < details["spent"] <= 0.01


def answered(verdict, seconds=1.0, cost=0.001):
    return {"verdict": verdict, "seconds": seconds, "cost": cost}


def test_the_numbers_count_wrong_and_not_answered_separately():
    results = [answered(v, s) for v, s in zip(["correct"] * 6 + ["partly", "wrong", "wrong", "not answered"], range(1, 11))]
    s = summary(results)
    assert [s[k] for k in ("correct", "partly", "wrong", "not answered")] == [60, 10, 20, 10]
    assert (s["typical"], s["slow"], s["slowest"]) == (5.5, 10, 10)
    assert s["cost"] == pytest.approx(0.001)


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
