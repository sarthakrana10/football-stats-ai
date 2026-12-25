"""The Card names the seasons, and its first button asks for the other choice, on the small league of test_blanks."""
import pytest
from fastapi.testclient import TestClient

from app.main import app, get_client
from tests.stand_in import StandInAI
from tests.test_blanks import AJAX, GOALS, HERS, MEETINGS, PAIR, RECORD, TOP, ask, ask_sql, computed, play, q  # noqa: F401

ALL_FIVE, THIS_ONE = "What about all five seasons?", "What about this season?"
LAST = "select sum(goals) as goals from (select goals from player_matches_ai where player = 'Ann Bee' and started order by match_date desc fetch first {} rows only) m"
SWITCHES = {ALL_FIVE, THIS_ONE}


# The button

@pytest.mark.parametrize("request_, question, chips", [
    (GOALS, "Ann Bee goals", [ALL_FIVE, "And in his last 5 games?", "Compare him with Kylian Mbappé"]),
    ({**GOALS, "season": "this"}, "Ann Bee goals", [ALL_FIVE, "And in his last 5 games?", "Compare him with Kylian Mbappé"]),
    ({**GOALS, "season": "every"}, "Ann Bee goals altogether", [THIS_ONE, "And assists?", "Compare him with Kylian Mbappé"]),
    ({**GOALS, "against": "Ajax"}, "Ann Bee goals against Ajax", [THIS_ONE, "And assists?", "Compare him with Kylian Mbappé"]),
    ({**GOALS, "team": "Ajax"}, "Ann Bee goals for Ajax", ["And assists?", "Compare him with Kylian Mbappé"]),
    (RECORD, "PSV record", [ALL_FIVE]),
    (TOP, "Top 5 scorers in the Premier League", [ALL_FIVE, "Erling Haaland last 5 games", "Premier League table"]),
    (q("favourite_opponents", player="Ann Bee", stat="goals"), "Who has Ann Bee scored against most?", [THIS_ONE, "Ann Bee last 5 games"]),
])
def test_the_first_button_asks_for_the_other_seasons_and_takes_the_place_of_one(ask, request_, question, chips):  # noqa: F811
    assert ask(request_, question)["card"]["chips"] == chips


@pytest.mark.parametrize("request_, question", [
    ({**GOALS, "season": "this"}, "Ann Bee goals this season"), ({**GOALS, "season": "this"}, "Ann Bee goals this year"), ({**GOALS, "season": "last"}, "Ann Bee goals last term"),
    ({**GOALS, "season": 2025}, "Ann Bee goals in 2025"), ({**GOALS, "season": "every"}, "Ann Bee goals in all five seasons"),
    (MEETINGS, "PSV v Ajax"), (q("player_recent_form", player="Ann Bee", stat="goals", games=5), "Ann Bee last 5 games"),
    (q("player_by_season", player="Ann Bee", stat="goals", season="every"), "Is Ann Bee scoring more every year?"),
    ({**GOALS, "stat": "xg"}, "Ann Bee xG"), ({**GOALS, "stat": "shots", "season": "every"}, "Ann Bee shots altogether"),
])
def test_there_is_no_such_button_first_when_there_is_no_choice(ask, request_, question):  # noqa: F811
    assert ask(request_, question)["card"]["chips"][0] not in SWITCHES


@pytest.fixture
def press(ask):  # noqa: F811
    """Asks a question and presses the first button of its Card, as the page does it: the names go along and the AI writes the question out."""
    def pressed(first, question, full, then):
        shown = ask(first, question)
        button = shown["card"]["chips"][0]
        ask.ai = StandInAI(lambda *_: then, {button: full})
        app.dependency_overrides[get_client] = lambda: ask.ai
        earlier = [{"question": question, "headline": shown["card"]["say"]}]
        return button, TestClient(app).post("/api/ask", json={"question": button, "chosen": {}, "earlier": earlier, "follow_up_of": shown["question_id"], "known": shown["names"]}).json()
    return pressed


@pytest.mark.parametrize("first, question, button, full, season, say", [
    (GOALS, "Ann Bee goals", ALL_FIVE, "Ann Bee goals in all five seasons", "every", "Ann Bee has 11 goals in the last five seasons."),
    ({**GOALS, "team": "PSV"}, "Ann Bee goals for PSV", ALL_FIVE, "Ann Bee goals for PSV in all five seasons", "every", "Ann Bee has 7 goals for PSV in the last five seasons."),
    ({**GOALS, "against": "Ajax"}, "Ann Bee goals against Ajax", THIS_ONE, "Ann Bee goals against Ajax this season", None, "Ann Bee has 3 goals against Ajax this season."),
    ({**GOALS, "competition": "league", "venue": "away"}, "Ann Bee away league goals", ALL_FIVE, "Ann Bee away league goals in all five seasons", "every",
     "Ann Bee has 2 goals away from home in the last five seasons in the league."),
    ({**PAIR}, "Compare Ann Bee and Cy Dee goals", ALL_FIVE, "Compare Ann Bee and Cy Dee goals in all five seasons", "every", "Ann Bee has more goals in the last five seasons."),
    ({**TOP, "season": "every"}, "Top 5 scorers in the Premier League overall", THIS_ONE, "Top 5 scorers in the Premier League this season", "every",
     "Erling Haaland leads the Premier League with 4 goals this season."),
])
def test_pressing_it_gives_the_same_question_for_the_other_seasons(press, ask, first, question, button, full, season, say):  # noqa: F811
    pressed, body = press(first, question, full, {**first, "season": season})
    assert (pressed, body.get("rewritten")) == (button, full)
    assert "candidates" not in body and body["card"]["say"] == say, body
    assert not computed(ask) and body["card"]["chips"][0] not in SWITCHES


def test_all_five_seasons_of_two_teams_are_not_their_last_five_meetings(press, ask, conn):  # noqa: F811
    for number in range(20, 24):
        play(conn, number, 2023, number, ("801", "PSV"), AJAX, (1, 0), [])
    _, body = press({**MEETINGS, "season": "this"}, "PSV v Ajax", "PSV v Ajax in all five seasons", {**MEETINGS, "season": "every"})
    assert "in their 8 meetings in the last five seasons" in body["card"]["say"]


# The seasons on the Card

@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("question, seasons, sql, headline, line", [
    ("Ann Bee goals altogether", "every", HERS.format(""), "Ann Bee has {1.goals} goals", "In the last five seasons."),
    ("Ann Bee goals", None, HERS.format(" and season = 2026"), "Ann Bee has {1.goals} goals", "In 2026/27."),
    ("Ann Bee goals this season", None, HERS.format(" and season = 2026"), "Ann Bee has {1.goals} goals this season", None),
    ("Ann Bee goals in 2024/25", [2024], HERS.format(" and season = 2024"), "Ann Bee has {1.goals} goals in 2024/25", None),
    ("Ann Bee goals in 2024/25 and 2025/26", [2024, 2025], HERS.format(" and season in (2024, 2025)"), "Ann Bee has {1.goals} goals", "In 2024/25 and 2025/26."),
    ("Which season did Ann Bee score most in?", "every", "select season, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by season order by goals desc fetch first 1 rows with ties",
     "Ann Bee scored most in {1.season} and {2.season}, with {1.goals} goals", "In the last five seasons."),
    ("Ann Bee goals in the last 3 games she started", None, LAST.format(3), "{1.goals} goals", "In 2026/27."),
    ("Ann Bee goals in the last 5 games she started", None, LAST.format(5), "{1.goals} goals", "In 2025/26 and 2026/27."),
    ("Ann Bee goals this season", None, "select sum(goals) as goals from player_matches_ai where player = 'Ann Bee' and (competition, season) = ('eng.1', 2026)", "{1.goals} goals", None),
])
def test_a_computed_card_names_its_seasons(ask_sql, question, seasons, sql, headline, line):  # noqa: F811
    card = ask_sql(question, (seasons, sql), headline=headline)["card"]
    # The last query names a competition, so nothing is said of which count.
    assert card.get("line") == (line if "competition" in sql else f"{line or ''} League and Champions League games only.".strip())


@pytest.mark.parametrize("headline", ["In his career, Ann Bee has {1.goals} goals", "In his career the total is {1.goals} goals", "Ann Bee has {1.goals} goals in his career", "Ann Bee has {1.goals} career goals", "The most goals Ann Bee has ever scored is {1.goals}"])
def test_five_seasons_never_sound_like_a_career(ask_sql, headline):  # noqa: F811
    body = ask_sql("Ann Bee career goals", ("every", HERS.format("")), headline=headline)
    assert "11" in body["headline"] and not any(word in body["card"]["say"] for word in ("career", "ever")) and body["headline"][0].isupper()
    assert body["card"]["line"] == "In the last five seasons. League and Champions League games only."


def test_the_best_season_is_the_best_of_five(ask):  # noqa: F811
    card = ask(q("player_by_season", player="Ann Bee", stat="goals", season="every"), "Ann Bee goals each season")["card"]
    assert card["line"] == "In the last five seasons. League and Champions League games only."


@pytest.mark.parametrize("request_, question, line", [
    (q("player_recent_form", player="Ann Bee", stat="goals", games=5), "Ann Bee last 5 games", "In 2025/26 and 2026/27."),
    (q("player_recent_form", player="Ann Bee", stat="goals", games=3), "Ann Bee last 3 games", "In 2026/27."),
    (q("player_recent_form", player="Ann Bee", stat="goals", games=20), "Ann Bee last 20 games", "Only 7 in the last five seasons."),
    (q("team_recent_form", team="PSV", games=5), "PSV last 5 games", "In 2025/26 and 2026/27."),
    ({**MEETINGS, "games": 4}, "PSV v Ajax last 4 meetings", "PSV 2 wins, Ajax 1 win, 1 draw. In 2025/26 and 2026/27."),
])
def test_a_card_of_the_last_games_or_meetings_names_the_seasons_they_were_in(ask, request_, question, line):  # noqa: F811
    assert ask(request_, question)["card"]["line"] == f"{line} League and Champions League games only."
