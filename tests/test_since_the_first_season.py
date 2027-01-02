""""Since" the first Covered season or an earlier one is every Covered season, on the small league of test_blanks. The data starts in 2022/23."""
import pytest

from app import answer
from tests.test_blanks import AJAX, GOALS, HERS, MEETINGS, PAIR, PSV, RECORD, TOP, ask, ask_sql, computed, play, q  # noqa: F401

EVERY = "11 goals in the last five seasons (4 2024/25, 3 2025/26, 4 2026/27)"
NOTE = "The data covers 2022/23 to 2026/27 only."


@pytest.mark.parametrize("since, note, season", [*[("since 2022/23", None, season) for season in ("every", None, "this", 2022, 2019)], ("since 2019/20", NOTE, "every")])
def test_it_gets_a_verified_answer_however_the_ai_fills_the_season(ask, season, since, note):  # noqa: F811
    body = ask({**GOALS, "season": season}, f"Ann Bee goals {since}")
    assert EVERY in body["headline"] and body.get("coverage_note") == note
    assert [system for system, _ in ask.ai.sent] == [answer.PICK]


@pytest.mark.parametrize("question, note", [
    ("How many goals has Ann Bee scored since the 2022/23 season?", None), ("Since 22/23, how many goals has Ann Bee scored?", None), ("Ann Bee goals since the start of 2022-23", None),
    ("Ann Bee goals ever since 2022/23", None), ("Ann Bee goals since the 2022/23 season began", None), ("Ann Bee goals since 2022", None),
    ("Ann Bee goals since 2021", NOTE), ("Ann Bee goals since season 2015/16", NOTE), ("Ann Bee goals since the beginning of the 1998/99 campaign", NOTE),
])
def test_every_way_of_writing_it(ask, question, note):  # noqa: F811
    body = ask({**GOALS, "season": None}, question)
    assert EVERY in body.get("headline", "") and body.get("coverage_note") == note and not computed(ask), body


@pytest.mark.parametrize("request_, question, said", [
    ({**GOALS, "against": "Ajax"}, "Ann Bee goals against Ajax since 2022/23", "against Ajax in the last five seasons"),
    ({**GOALS, "venue": "away"}, "Ann Bee away goals since 2022/23", "away from home in the last five seasons"),
    ({**RECORD, "season": 2022}, "PSV record since 2022/23", "3 wins"), (TOP, "Top 5 scorers in the Premier League since 2022/23", "in the last five seasons"),
    (PAIR, "Compare Ann Bee and Cy Dee goals since 2022/23", "in the last five seasons"), (MEETINGS, "PSV v Ajax since 2022/23", "in their 4 meetings in the last five seasons"),
    (q("player_by_season", player="Ann Bee", stat="goals"), "Ann Bee goals in each season since 2022/23", ""),
])
def test_other_verified_queries_cover_every_season_too(ask, request_, question, said):  # noqa: F811
    body = ask(request_, question)
    assert said in body.get("headline", "") and body["season"] == "2022/23 to 2026/27" and not computed(ask), body


@pytest.mark.parametrize("season", ["every", None, "this", 2022])
def test_clubs_ranked_by_points_are_not_this_seasons_table(ask, season):  # noqa: F811
    body = ask(q("team_ranking", stat="points", competition="eng.1", limit=10, season=season), "Premier League clubs ranked by points since 2022/23")
    assert body["request"]["query"] == "team_ranking" and body["season"] == "2022/23 to 2026/27"
    assert [(r["team"], r["points"]) for r in body["proof"]][:3] == [("Manchester City", 7), ("PSV", 7), ("Ajax", 5)]


@pytest.mark.parametrize("request_, question", [
    *[(GOALS, f"Ann Bee goals {when}") for when in (
        "since 2024/25", "since 2023/24", "since 2023", "since January", "since January 2022", "since 1 October 2022", "since the end of 2022/23", "since the 2022 World Cup",
        "since 2022/23 until 2024/25", "since 2022/23 to 2024/25", "since 2022/23 until his injury", "from 2022/23 to 2024/25", "since 2022/23 up to January",
        "since 2022/23 and in 2025/26", "last season and since 2022/23", "since 2022/23 but not in 2024", "in October since 2022/23", "since 2022/23 against last term")],
    (GOALS, "Ann Bee's best season since 2022/23"), (GOALS, "Most goals by Ann Bee in one of the seasons since 2022/23"),
    (q("player_recent_form", player="Ann Bee", stat="goals", games=5), "Ann Bee last 5 games since 2022/23"),
    (q("rate_ranking", stat="goals_per90", competition="eng.1", limit=10), "Best goals per 90 in the Premier League since 2022/23"),
])
def test_anything_else_still_gets_a_computed_answer(ask, request_, question):  # noqa: F811
    for season in (None, 2022):
        ask({**request_, "season": season}, question)
        assert computed(ask), season


def test_the_first_season_moves_with_the_data(ask, conn):  # noqa: F811
    play(conn, 30, 2027, 1, PSV, AJAX, (1, 0), [("x1", "Ann Bee", PSV, 1, 0)])
    body = ask({**GOALS, "season": 2023}, "Ann Bee goals since 2023/24")
    assert "12 goals in the last five seasons" in body["headline"] and "coverage_note" not in body
    assert ask(GOALS, "Ann Bee goals since 2022/23")["coverage_note"] == "The data covers 2023/24 to 2027/28 only."


def test_a_computed_answer_has_to_cover_every_season_too(ask_sql):  # noqa: F811
    body = ask_sql("Ann Bee goals as a starter since 2022/23", (None, HERS.format(" and season = 2026")), ([2022], HERS.format("")))
    assert body["headline"] == "11 goals" and "coverage_note" not in body
    assert "leaves out 2022, 2023, 2024, 2025" in ask_sql.problems()[0]
