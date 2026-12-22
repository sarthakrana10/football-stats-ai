from app import db
from tests.test_admin import client, get, token
from tests.test_sync import ask_logged

TEST_RUN = {
    "setup": "model a, low effort", "prompt_version": "abc", "passes": 3, "cost_usd": 1.25,
    "verified_questions": 100, "verified_correct_pct": 96.33, "verified_wrong_pct": 0, "verified_bar_met": True,
    "computed_questions": 200, "computed_correct_pct": 80, "computed_wrong_pct": 4.5, "computed_bar_met": False,
}


def test_the_accuracy_page_lists_runs_newest_first(client, conn):
    first = db.save_test_run(conn, TEST_RUN)
    second = db.save_test_run(conn, {**TEST_RUN, "setup": "model b, high effort"})
    runs = get(client, "/api/admin/accuracy").json()["runs"]
    assert [r["id"] for r in runs] == [second, first]
    assert {k: runs[1][k] for k in TEST_RUN} == TEST_RUN and runs[1]["finished_at"]


def test_live_verdicts_cover_the_last_30_days_and_leave_out_previews(client, conn):
    conn.execute("delete from questions")
    for days, answer_type, verdict, preview in [
        (1, "verified", "correct", False), (29, "verified", "wrong", False), (2, "verified", None, False),
        (3, "computed", "wrong", False), (31, "computed", "correct", False), (1, "computed", "correct", True),
    ]:
        ask_logged(conn, days, answer_type=answer_type, verdict=verdict, from_preview=preview)
    assert get(client, "/api/admin/accuracy").json()["verdicts"] == [
        {"answer_type": "verified", "correct": 1, "wrong": 1, "no_verdict": 1},
        {"answer_type": "computed", "correct": 0, "wrong": 1, "no_verdict": 0},
    ]


def test_the_accuracy_page_needs_sign_in(client):
    assert get(client, "/api/admin/accuracy", auth=token(email="someone@example.com")).status_code == 401
