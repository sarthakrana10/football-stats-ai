"""The full Head-to-head record, alone and with the batch's other changes to clubs, on the small league of test_blanks."""
import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import app, get_client
from tests.stand_in import StandInAI
from tests.test_blanks import AJAX, GOALS, MEETINGS, PSV, ask, computed, play, q  # noqa: F401

RECORD = {**MEETINGS, "games": None}
POINTS = q("team_comparison", team="PSV", opponent="Manchester United")
THIS_ONE = "What about this season?"


@pytest.fixture
def eight(ask, conn):  # noqa: F811
    """Four more meetings, so that there are eight. PSV won these at home."""
    for number in range(20, 24):
        play(conn, number, 2023, number, PSV, AJAX, (1, 0), [])


@pytest.mark.parametrize("season", [None, "every"])
def test_a_record_counts_and_lists_every_meeting(ask, eight, season):  # noqa: F811
    body = ask({**RECORD, "season": season}, "PSV record against Ajax")
    assert body["headline"] == "PSV 6 wins, Ajax 1 win and 1 draw in their 8 meetings in the last five seasons"
    assert body["card"]["say"] == "PSV have the edge over Ajax in their 8 meetings in the last five seasons."
    assert len(body["proof"]) == 8 and body["season"] == "2022/23 to 2026/27"
    assert body["card"]["chips"][0] == THIS_ONE and not computed(ask)


@pytest.mark.parametrize("question", ["PSV all-time record against Ajax", "How many times have PSV ever beaten Ajax?"])
def test_a_record_is_never_called_all_time(ask, eight, question):  # noqa: F811
    body = ask(RECORD, question)
    assert "in their 8 meetings in the last five seasons" in body["headline"]
    assert not any(word in body["headline"] + body["card"]["say"] for word in ("all-time", "ever "))
    assert body["coverage_note"] == "The data covers 2022/23 to 2026/27 only."


@pytest.mark.parametrize("blanks, question, end, rows", [
    ({"venue": "away"}, "PSV away record against Ajax", "in their 1 meeting with PSV away in the last five seasons", 1),
    ({}, "PSV league record against Ajax", "in their 8 meetings in the last five seasons in the league", 8),
    ({}, "PSV record against Ajax in the Premier League", "in their 7 meetings in the last five seasons in the Premier League", 7),
    ({}, "PSV record against Ajax this season", "in their 3 meetings this season", 3),
    ({}, "PSV home record against Ajax in the prem last season", "in their 1 meeting with PSV at home in 2025/26 in the Premier League", 1),
])
def test_a_record_takes_a_competition_a_season_and_a_venue(ask, eight, blanks, question, end, rows):  # noqa: F811
    """The AI leaves out the season and the competition."""
    venue = {"venue": "home"} if "home" in question else {}
    body = ask({**RECORD, **venue, **blanks}, question)
    assert body["headline"].endswith(end) and len(body["proof"]) == rows


@pytest.mark.parametrize("games, question, meetings", [
    (5, "Last 5 PSV v Ajax", 5), (3, "PSV v Ajax last 3 meetings", 3), (5, "PSV vs Ajax", 5),
    # The AI takes these for a full record.
    (None, "Last 5 PSV v Ajax", 5), (None, "PSV v Ajax last three meetings", 3), (None, "Who won more of the past 2 PSV v Ajax games?", 2),
])
def test_a_number_of_meetings_and_an_unclear_question_give_the_last_ones(ask, eight, games, question, meetings):  # noqa: F811
    body = ask({**MEETINGS, "games": games}, question)
    assert body["headline"].endswith(f"in their last {meetings} meetings") and len(body["proof"]) == meetings


@pytest.mark.parametrize("games", [None, 5])
def test_five_seasons_are_not_five_meetings(ask, eight, games):  # noqa: F811
    body = ask({**MEETINGS, "games": games}, "PSV v Ajax in the last five seasons")
    assert "in their 8 meetings in the last five seasons" in body["headline"]


def test_two_clubs_that_never_met_have_no_record(ask, conn):  # noqa: F811
    play(conn, 30, 2026, 2, ("804", "Genk"), AJAX, (0, 0), [("x9", "Gil Roe", ("804", "Genk"), 0, 0)])
    assert ask({**RECORD, "opponent": "Genk"}, "PSV record against Genk")["message"] == "PSV and Genk have not met in the last five seasons."


# With the batch's other tickets

def pick_the_club(first, question, written, club):
    """Asks as the page does, and picks the one club offered for the misspelled words."""
    ai = StandInAI(lambda *_: first)
    app.dependency_overrides[get_client] = lambda: ai
    post = lambda text, **chosen: TestClient(app).post("/api/ask", json={"question": text, "chosen": {"PSV": "801", **chosen}}).json()
    [group] = post(question)["candidates"]
    assert (group["written"], [o["name"] for o in group["options"]]) == (written, [club]) and not ai.sent
    return post(question.replace(written, club), **{club: group["options"][0]["id"]}), ai


def test_a_misspelled_club_is_asked_about_once_and_then_has_its_full_record(ask):  # noqa: F811
    body, _ = pick_the_club({**RECORD, "opponent": "Manchester United"}, "PSV record against manchster untied", "manchster untied", "Manchester United")
    assert body["headline"] == "PSV 1 win, Manchester United 0 wins and 1 draw in their 2 meetings in the last five seasons"


def test_a_misspelled_club_is_asked_about_once_and_then_has_its_points(ask):  # noqa: F811
    body, _ = pick_the_club(POINTS, "Who has more points, PSV or manchster untied?", "manchster untied", "Manchester United")
    assert body["headline"] == "PSV: 5 points; Manchester United: 2 points this season in the league, before any points deductions"


def test_points_from_a_record_go_to_a_computed_answer(ask):  # noqa: F811
    """The AI compares their seasons, but the points asked for are from the matches between them."""
    _, ai = pick_the_club(POINTS, "Points in PSV head to head with manchster untied", "manchster untied", "Manchester United")
    assert answer.COMPUTE in [system for system, _ in ai.sent]


# The button for a club he has left

@pytest.mark.parametrize("season, question", [(None, "Ann Bee goals for Ajax"), ("every", "Ann Bee goals for Ajax altogether"), (2024, "Ann Bee goals for Ajax in 2024/25")])
def test_this_season_is_not_offered_for_a_club_he_has_left(ask, season, question):  # noqa: F811
    body = ask({**GOALS, "team": "Ajax", "season": season}, question)
    assert "4 goals" in body["headline"] and body["card"]["chips"] == ["And assists?", "Compare him with Kylian Mbappé"]


def test_this_season_is_still_offered_for_the_club_he_is_at(ask):  # noqa: F811
    assert ask({**GOALS, "team": "PSV", "season": "every"}, "Ann Bee goals for PSV altogether")["card"]["chips"][0] == THIS_ONE
