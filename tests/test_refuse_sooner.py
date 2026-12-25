"""A question about something the data doesn't have is refused by the first AI call, on the small league of test_blanks."""
import pytest

from app import answer
from tests.test_blanks import AJAX, GOALS, UTD, ask, computed, play, q  # noqa: F401

REFUSED = q("not_in_data")
SENT_ON = {**q("none"), "computed": [{"sql": "", "headline": ""}]}
OPINION = ["Top 5 scorers in La Liga", "Top 5 scorers in Serie A"]


def reply(ask, conn, request, question):  # noqa: F811
    """What the page gets and what the log says, without what differs between any two questions."""
    body = ask(request, question)
    row = conn.execute("select * from questions where id = %s", (body.pop("question_id"),)).fetchone()
    return body, [row[k] for k in ("answer_status", "failed_step", "answer_type", "verified_query")], [c["step"] for c in row["trace"]["calls"]]


@pytest.mark.parametrize("question", [
    "Fastest goal in the Premier League", "How many Belgium goals has Ann Bee got?", "How old is Ann Bee?",
    "How old was Zork Blimp when he joined Ajax?", "Ann Bee's saves in 1998/99",
])
def test_it_is_refused_after_one_call_with_the_same_reply_and_log(ask, conn, question):  # noqa: F811
    body, log, calls = reply(ask, conn, REFUSED, question)
    old_body, old_log, _ = reply(ask, conn, SENT_ON, question)
    assert (body, log) == (old_body, old_log) and "compute" not in calls
    if "1998" not in question:
        assert (body["message"], log[0], calls) == (answer.OUTSIDE_DATA, "declined", ["pick"])


def test_a_player_without_a_game_this_season_is_still_said_first(ask, conn):  # noqa: F811
    play(conn, 41, 2025, 12, AJAX, UTD, (2, 0), [("x9", "Gus Hay", AJAX, 2, 1)])
    question = "Which minute did Gus Hay score in this season?"
    body, *log = reply(ask, conn, REFUSED, question)
    assert (body, *log) == reply(ask, conn, SENT_ON, question)
    assert body["message"] == "Gus Hay hasn't played this season."


def test_blanks_filled_in_beside_a_refusal_are_never_answered(ask, conn):  # noqa: F811
    body, log, calls = reply(ask, conn, {**GOALS, "query": "not_in_data"}, "How many Belgium goals has Ann Bee got?")
    assert (body["message"], log[0], calls) == (answer.OUTSIDE_DATA, "declined", ["pick"])


def test_an_opinion_still_gets_its_suggestions(ask):  # noqa: F811
    assert ask({**REFUSED, "rephrasings": OPINION}, "Who will win the league?")["rephrasings"] == OPINION


def test_a_question_sent_on_is_answered_by_the_second_call(ask):  # noqa: F811
    ask({**q("none"), "computed": [{"sql": "select 1 where false", "headline": "x"}]}, "How many minutes per goal does Ann Bee need?")
    assert computed(ask)


def test_what_is_missing_is_told_to_both_prompts():
    assert answer.MISSING in answer.PICK and answer.MISSING in answer.COMPUTE
    assert "national team" in answer.MISSING
