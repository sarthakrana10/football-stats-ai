"""Club rankings, seasons side by side, biggest results, runs and comparisons, on the small league of test_blanks."""
import pytest

from app import answer, db
from tests.test_blanks import AJAX, PSV, UTD, ask, computed, play, q  # noqa: F401, F811

RANKING = q("team_ranking", stat="goals", competition="esp.1", limit=10)
BIGGEST = q("biggest_results", team="PSV", stat="wins", limit=5)
RUN = q("team_streak", team="PSV", stat="unbeaten")
PAIR = q("team_comparison", team="PSV", opponent="Ajax")


def ranked(body, stat):
    return [(r["rank"], r["team"], r[stat]) for r in body["proof"]]


# Club ranking

def test_clubs_are_ranked_by_goals_scored(ask):
    body = ask(RANKING, "Which La Liga team has scored the most goals?")
    assert ranked(body, "goals") == [(1, "Ajax", 2), (1, "PSV", 2), (3, "Manchester United", 1)]
    assert body["headline"] == "Most goals this season in La Liga: Ajax and PSV with 2"
    assert body["read_as"] == "Team ranking: goals, La Liga, top 10, 2026/27"
    assert body["card"]["say"] == "Ajax and PSV have scored the most goals this season in La Liga, with 2 each."
    assert body["card"]["bars"][2] == {"name": "Manchester United", "value": 1}
    assert body["answer_type"] == "verified" and body["summary"] == "Ajax and PSV lead with 2."


def test_the_best_defence_has_conceded_the_fewest(ask):
    body = ask({**RANKING, "stat": "goals_conceded"}, "Best defence in La Liga")
    assert ranked(body, "goals conceded") == [(1, "Ajax", 1), (1, "Manchester United", 1), (3, "PSV", 3)]
    assert body["card"]["say"] == "Ajax and Manchester United have conceded the fewest goals this season in La Liga, with 1 each."
    assert body["card"]["unit"] == "goal conceded"


@pytest.mark.parametrize("stat, word, rows", [
    ("wins", "wins", [(1, "Ajax", 1)]), ("losses", "losses", [(1, "PSV", 1)]), ("draws", "draws", [(1, "Manchester United", 1), (1, "PSV", 1)]),
])
def test_clubs_are_ranked_by_results(ask, stat, word, rows):
    assert ranked(ask({**RANKING, "stat": stat}, f"Most {word} in La Liga"), word) == rows


def test_clubs_tied_at_the_cut_off_are_all_included(ask):
    assert len(ask({**RANKING, "limit": 1}, "Top 1 La Liga team by goals")["proof"]) == 2


def test_a_ranking_takes_a_season_and_a_venue(ask):
    body = ask({**RANKING, "competition": "eng.1", "season": "last", "venue": "home", "stat": "wins"}, "Most home wins in the Premier League last season")
    assert ranked(body, "wins") == [(1, "PSV", 1)]
    assert body["headline"] == "Most wins at home in 2025/26 in the Premier League: PSV with 1"
    assert body["proof"][0]["url"].endswith("/id/801/league/eng.1/season/2025")
    assert ask({**RANKING, "stat": "clean_sheets"}, "Most clean sheets in La Liga")["message"] == "No clean sheets recorded this season in La Liga yet."


def test_a_shootout_counts_as_a_draw_in_a_ranking(ask, conn):
    conn.execute("update matches set home_shootout = 4, away_shootout = 3 where id = '87'")
    assert ranked(ask({**RANKING, "stat": "wins"}, "Most wins in La Liga"), "wins") == [(1, "Ajax", 1)]


def test_a_club_with_far_fewer_matches_is_not_the_best_defence(ask):
    body = ask({**RANKING, "stat": "goals_conceded", "competition": None, "season": "last"}, "Which team conceded the fewest goals last season?")
    # PSV played 2, the others 1 each: half of 2 is enough.
    assert ranked(body, "goals conceded") == [(1, "Manchester United", 1), (1, "PSV", 1), (3, "Ajax", 2)]
    assert body["cutoff_note"] == "Only clubs with at least 1 match, half as many as the club with the most."
    body = ask({**RANKING, "stat": "goals_conceded", "competition": "esp.1", "season": "every"}, "Fewest goals conceded in La Liga ever")
    assert ranked(body, "goals conceded") == [(1, "Manchester United", 2), (2, "PSV", 3)]
    assert body["card"]["line"].removeprefix("I don't have seasons before that. ") == body["cutoff_note"] == "Only clubs with at least 2 matches, half as many as the club with the most."


@pytest.mark.parametrize("stat, question", [
    ("goals_conceded", "Which La Liga team has conceded the most goals?"), ("goals_conceded", "Worst defence in La Liga"), ("wins", "Fewest wins in La Liga"),
    ("goals", "Which La Liga team has scored the least goals?"), (None, "Best team in La Liga"),
])
def test_a_ranking_from_the_other_end_gets_a_computed_answer(ask, stat, question):
    ask({**RANKING, "stat": stat}, question)
    assert computed(ask)


# Club season by season

def test_a_club_gets_one_row_for_each_covered_season(ask):
    body = ask(q("team_by_season", team="PSV", stat="goals", season="every"), "PSV goals in each season")
    assert [(r["season"], r["games"], r["goals"]) for r in body["proof"]] == [
        ("2022/23", "n/a", "n/a"), ("2023/24", "n/a", "n/a"), ("2024/25", "n/a", "n/a"), ("2025/26", 2, 3), ("2026/27", 4, 5)]
    assert body["headline"] == "PSV: goals in the last five seasons: 2022/23 n/a, 2023/24 n/a, 2024/25 n/a, 2025/26 3, 2026/27 5"
    assert body["card"]["say"] == "PSV's most goals in a season: 5, in 2026/27."
    assert [(g["value"], g["note"], g["hit"]) for g in body["card"]["strip"]][2:] == [("–", "not available", False), (3, "2 games", False), (5, "4 games", True)]
    assert body["assumptions"] == ["Seasons: 2022/23 to 2026/27", "All competitions"]


def test_season_by_season_needs_no_season_word_from_the_ai(ask):
    body = ask(q("team_by_season", team="Ajax", competition="esp.1", venue="away"), "Ajax away record in La Liga season by season")
    assert [(r["season"], r["wins"]) for r in body["proof"]][3:] == [("2025/26", "n/a"), ("2026/27", 1)]
    assert "Stat: wins" in body["assumptions"]
    assert body["card"]["say"] == "Ajax's most wins in a season away from home in La Liga: 1, in 2026/27."


@pytest.mark.parametrize("request_, question", [
    (q("team_by_season", team="Ajax", stat="goals_conceded"), "In which season did Ajax concede the fewest goals?"), (q("team_by_season", team="Ajax", stat="goals_conceded"), "Ajax's best season for goals conceded"),
    (q("team_by_season", team="PSV", stat="wins"), "PSV's worst season for wins"), (q("team_by_season", team="PSV"), "PSV points each season"),
    (BIGGEST, "PSV's biggest win against Ajax"), ({**RUN, "stat": "losses"}, "PSV's longest winless run"), (PAIR, "Who has the better goal difference, PSV or Ajax?"),
    ({**RANKING, "stat": "wins"}, "Best win percentage in La Liga"), (RANKING, "Most goals per game in La Liga"),
])
def test_what_a_search_does_not_measure_gets_a_computed_answer(ask, request_, question):
    ask(request_, question)
    assert computed(ask)


def test_the_best_defence_in_a_cup_is_not_a_club_that_went_out_early(ask, conn):
    """United went out after one match, having conceded 1. PSV conceded 3 in four matches and Ajax 6 in three."""
    for number, away, score in ((90, AJAX, (2, 1)), (91, AJAX, (2, 1)), (92, AJAX, (2, 1)), (93, UTD, (1, 0))):
        play(conn, number, 2026, number - 70, PSV, away, score, [("x1", "Ann Bee", PSV, 2, 0)], "uefa.champions")
    body = ask({**RANKING, "stat": "goals_conceded", "competition": "uefa.champions"}, "Best defence in the Champions League")
    assert ranked(body, "goals conceded") == [(1, "PSV", 3), (2, "Ajax", 6)]
    assert body["cutoff_note"] == "Only clubs with at least 2 matches, half as many as the club with the most."


def test_season_by_season_with_a_range_or_one_season_gets_a_computed_answer(ask):
    for question in ("PSV goals in each season since 2023/24", "PSV goals in each month of 2025/26", "PSV goals in the last 3 seasons"):
        ask(q("team_by_season", team="PSV", stat="goals", season="every"), question)
        assert computed(ask), question


# Biggest results

def test_a_clubs_biggest_win_is_by_goal_difference(ask):
    body = ask(BIGGEST, "PSV's biggest win this season")
    assert [(r["home"], r["score"], r["away"], r["goal difference"]) for r in body["proof"]] == [("PSV", "3-1", "Ajax", 2)]
    assert body["headline"] == "PSV's biggest win this season: PSV 3-1 Ajax"
    assert body["proof"][0]["url"].endswith("/gameId/84")
    every = ask({**BIGGEST, "season": "every", "limit": 2}, "PSV's 2 biggest wins ever")
    assert [(r["rank"], r["score"]) for r in every["proof"]] == [(1, "3-1"), (2, "0-1"), (2, "2-1")]


def test_all_the_biggest_wins_are_named_when_tied(ask):
    body = ask({**BIGGEST, "season": "last"}, "PSV's biggest win last season")
    assert body["card"]["say"] == "PSV's biggest win in 2025/26: Manchester United 0-1 PSV and PSV 2-1 Ajax."
    assert [g["hit"] for g in body["card"]["strip"]] == [True, True]


def test_the_worst_defeat_and_a_whole_competition(ask):
    assert ask({**BIGGEST, "stat": "losses"}, "PSV's worst defeat")["headline"] == "PSV's biggest defeat in the last five seasons: PSV 1-2 Ajax"
    body = ask({**BIGGEST, "team": None, "competition": "eng.1", "season": "before last"}, "Biggest win in the Premier League the season before last")
    assert body["headline"] == "The biggest win in 2024/25 in the Premier League: Ajax 4-0 Manchester United"
    away = {**BIGGEST, "team": None, "season": "last"}
    assert [r["away"] for r in ask({**away, "venue": "away"}, "Biggest away win last season")["proof"]] == ["PSV"]
    assert [r["home"] for r in ask({**away, "venue": "home", "stat": "losses"}, "Biggest home defeat last season")["proof"]] == ["Manchester United"]


def test_the_highest_scoring_matches_in_a_competition(ask):
    body = ask({**BIGGEST, "team": None, "stat": "goals", "competition": "esp.1"}, "Highest-scoring matches in La Liga")
    assert [(r["score"], r["goals"]) for r in body["proof"]] == [("1-2", 3), ("1-1", 2), ("0-1", 1)]
    assert body["card"]["say"] == "The highest-scoring match in the last five seasons in La Liga: PSV 1-2 Ajax."
    assert [r["score"] for r in ask({**BIGGEST, "stat": "goals", "venue": "away"}, "PSV's highest-scoring away game this season")["proof"]] == ["1-1", "0-0"]


def test_no_wins_is_a_plain_sentence_and_a_shootout_is_not_a_win(ask, conn):
    conn.execute("update matches set home_shootout = 3, away_shootout = 4 where id = '87'")
    assert ask({**BIGGEST, "competition": "esp.1"}, "PSV's biggest win in La Liga this season")["message"] == "PSV has no wins this season in La Liga yet."


def test_the_smallest_win_gets_a_computed_answer(ask):
    ask(BIGGEST, "PSV's narrowest win")
    assert computed(ask)


# Runs

def test_the_longest_unbeaten_run_has_its_dates(ask):
    body = ask(RUN, "PSV's longest unbeaten run this season")
    assert body["headline"] == "PSV's longest unbeaten run this season: 2 matches, from 1 Nov 2026 to 5 Nov 2026"
    assert [r["result"] for r in body["proof"]] == ["Draw", "Win"]
    card = body["card"]
    assert (card["number"], card["unit"], card["say"]) == (2, "games unbeaten", "PSV's longest unbeaten run this season: 2 matches.")
    assert card["line"] == "From 1 Nov 2026 to 5 Nov 2026. League and Champions League games only."
    assert body["proof"][0]["url"].endswith("/gameId/85")
    assert body["season"] == "2026/27" and not {"facts", "seasons"} & set(body)


def test_a_run_that_has_not_ended_says_so(ask):
    body = ask({**RUN, "team": "Ajax"}, "Ajax's longest unbeaten run")
    assert body["card"]["line"] == "From 5 Nov 2026 to 20 Nov 2026, and it is still going. League and Champions League games only."


def test_a_run_can_cross_seasons_or_stay_in_one_competition(ask):
    assert ask({**RUN, "season": "every"}, "PSV's longest unbeaten run ever")["card"]["number"] == 4
    wins = ask({**RUN, "season": "every", "stat": "wins"}, "PSV's longest winning run ever")["card"]
    assert (wins["number"], wins["unit"], wins["line"]) == (3, "wins in a row", "I don't have seasons before that. From 1 Nov 2025 to 1 Nov 2026. League and Champions League games only.")
    # In La Liga alone the league draws in between don't count.
    league = ask({**RUN, "season": "every", "competition": "esp.1"}, "PSV's longest unbeaten run ever in La Liga")
    assert league["card"]["line"] == "I don't have seasons before that. On 12 Nov 2026, and it is still going. It is the latest of 2 runs this long. The other was on 5 Nov 2025."
    assert len(league["proof"]) == 2 and "strip" in league["card"] and len(league["card"]["strip"]) == 1


def test_a_run_at_the_end_of_a_past_season_is_not_still_going(ask):
    assert "still going" not in ask({**RUN, "season": "last"}, "PSV's longest unbeaten run last season")["headline"]
    old = ask({**RUN, "team": "Manchester United", "stat": "losses", "season": "every", "competition": "eng.1"}, "Man Utd longest losing run ever in the Premier League")
    assert "still going" not in old["headline"]


def test_a_shootout_is_a_draw_in_a_run(ask, conn):
    conn.execute("update matches set home_shootout = 3, away_shootout = 5 where id = '85'")
    assert ask(RUN, "PSV's longest unbeaten run this season")["card"]["number"] == 2
    assert ask({**RUN, "stat": "wins"}, "PSV's longest winning run this season")["card"]["number"] == 1
    assert ask({**RUN, "team": "Ajax"}, "Ajax's longest unbeaten run this season")["card"]["number"] == 3


def test_clean_sheet_and_losing_runs(ask):
    assert ask({**RUN, "stat": "clean_sheets"}, "PSV's most clean sheets in a row")["card"]["unit"] == "clean sheet"
    assert ask({**RUN, "stat": "losses", "competition": "eng.1"}, "PSV's longest losing run in the Premier League")["message"] == "PSV has no losing run in the last five seasons in the Premier League."


@pytest.mark.parametrize("request_, question", [
    (RUN, "PSV's current unbeaten run"), (RUN, "Are PSV still unbeaten?"), ({**RUN, "venue": "home"}, "PSV's longest unbeaten run at home"),
    ({**RUN, "team": None}, "Which team has the longest unbeaten run?"), ({**RUN, "games": 20}, "PSV's longest unbeaten run in their last 20 games"),
])
def test_a_run_the_search_cannot_find_gets_a_computed_answer(ask, request_, question):
    ask(request_, question)
    assert computed(ask)


# Two clubs side by side

def test_two_clubs_seasons_are_side_by_side(ask):
    body = ask(PAIR, "Compare PSV and Ajax this season")
    assert body["headline"] == ("PSV: 1 win, 2 draws and 1 loss, 5 goals for and 4 against, 1 clean sheet; "
                                "Ajax: 1 win, 2 draws and 1 loss, 3 goals for and 4 against, 2 clean sheets this season")
    assert body["card"]["versus"] == [{"name": "PSV", "value": 1}, {"name": "Ajax", "value": 1}]
    assert body["card"]["say"] == "PSV and Ajax are level on wins this season."
    assert body["card"]["line"].startswith("PSV: 1 win, 2 draws and 1 loss, 5 goals for and 4 against, 1 clean sheet. Ajax: ")
    assert [(r["team"], r["competition"], r["played"]) for r in body["proof"]] == [
        ("PSV", "Premier League", 2), ("PSV", "La Liga", 2), ("PSV", "All competitions", 4), ("Ajax", "Premier League", 3), ("Ajax", "La Liga", 1), ("Ajax", "All competitions", 4)]


@pytest.mark.parametrize("question, say, values", [
    ("Who has scored more goals, PSV or Ajax?", "PSV have scored more goals this season.", [5, 3]),
    ("Who has more clean sheets, PSV or Ajax?", "Ajax have kept more clean sheets this season.", [1, 2]),
    ("Who drew more games, PSV or Ajax?", "PSV and Ajax are level on draws this season.", [2, 2]),
    ("Who has conceded more goals, PSV or Ajax?", "PSV and Ajax are level on goals conceded this season.", [4, 4]),
])
def test_a_comparison_shows_the_stat_that_was_asked_about(ask, question, say, values):
    card = ask(PAIR, question)["card"]
    assert (card["say"], [v["value"] for v in card["versus"]]) == (say, values)


def test_two_clubs_joined_by_vs_can_still_be_compared(ask):
    assert ask(PAIR, "PSV vs Ajax this season")["read_as"] == "Team comparison: PSV, Ajax, all competitions, 2026/27"
    assert ask(RUN, "PSV's longest run without losing")["card"]["number"] == 4


def test_a_comparison_of_losses_names_who_lost_more(ask):
    assert ask({**PAIR, "season": "last"}, "Who lost more games last season, PSV or Ajax?")["card"]["say"] == "Ajax have lost more games in 2025/26."


def test_a_comparison_needs_both_clubs_to_have_played(ask):
    assert ask({**PAIR, "season": "before last"}, "Compare PSV and Ajax two seasons ago")["message"] == "PSV has no matches in 2024/25."


def test_every_club_search_works_without_any_matches(ask, conn):
    db.save_match(conn, {"id": "89", "competition": "ita.1", "season": 2023, "kickoff": "2023-11-20T15:00Z", "home_team_id": "804", "away_team_id": "802",
                         "home_score": 0, "away_score": 0, "home_shootout": None, "away_shootout": None}, [("804", "Genk"), AJAX], [
                             {"player_id": "x9", "player_name": "Gil Roe", "team_id": "804", "started": True, "stats": {}}])
    for request in ({**RUN, "stat": "losses"}, BIGGEST, q("team_by_season", stat="goals", competition="eng.1")):
        assert ask({**request, "team": "Genk"}, "Genk")["message"].startswith("Genk has no ")


@pytest.mark.parametrize("stat, question, say", [
    ("goals_conceded", "Who has conceded more goals, PSV or Ajax?", "PSV and Ajax are level on goals conceded this season."),
    ("clean_sheets", "Who has shut out more teams, PSV or Ajax?", "Ajax have kept more clean sheets this season."),
    ("draws", "Who has more draws, PSV or Ajax?", "PSV and Ajax are level on draws this season."),
])
def test_a_comparison_shows_the_stat_the_ai_gave(ask, stat, question, say):
    assert ask({**PAIR, "stat": stat}, question)["card"]["say"] == say


# Two clubs' points

POINTS = {**PAIR, "stat": "points"}


@pytest.fixture
def cup_win(conn, ask):
    """PSV beat Ajax in the Champions League too, which counts for no points."""
    play(conn, 90, 2026, 25, PSV, AJAX, (2, 0), [("x1", "Ann Bee", PSV, 2, 0)], "uefa.champions")


def test_two_clubs_points_are_their_league_points_and_not_those_of_their_meetings(ask, cup_win):
    body = ask(POINTS, "PSV or Ajax, who got more points last season?")
    assert body["headline"] == "PSV: 6 points; Ajax: 0 points in 2025/26 in the league, before any points deductions"
    assert body["summary"] == "PSV: 6 points from 2 matches. Ajax: 0 points from 1 match."
    assert body["card"]["say"] == "PSV have won more points in 2025/26 in the league, before any points deductions."
    assert body["card"]["versus"] == [{"name": "PSV", "value": 6}, {"name": "Ajax", "value": 0}]
    assert body["card"]["line"].startswith("PSV: 2 wins, no draws and no losses")
    assert body["read_as"] == "Team comparison: PSV, Ajax, points, the league, 2025/26"


@pytest.mark.parametrize("question, points", [
    ("Who has more points, PSV or Ajax?", [5, 5]),
    ("Who has more pts, PSV or Ajax?", [5, 5]),
    ("Who has more points in the last five seasons, PSV or Ajax?", [11, 8]),
    ("Who has more points at home, PSV or Ajax?", [3, 1]),
    ("Who has more points away from home this season, PSV or Ajax?", [2, 4]),
    ("Who has more points in the Premier League, PSV or Ajax?", [4, 2]),
    ("Who has more points excluding the Champions League, PSV or Ajax?", [5, 5]),
])
def test_points_take_a_season_a_venue_and_a_league(ask, cup_win, question, points):
    """The AI writes "league" whatever league the question names."""
    body = ask({**POINTS, "competition": "league", "season": "every" if "five" in question else None}, question)
    assert [v["value"] for v in body["card"]["versus"]] == points
    assert "before any points deductions" in body["headline"] and "before any points deductions" in body["card"]["say"]
    totals = {r["team"]: r["points"] for r in body["proof"]}
    assert list(totals.values()) == points


def test_a_shootout_gives_one_point_each(ask, conn):
    conn.execute("update matches set home_shootout = 4, away_shootout = 3 where id = '85'")
    assert [v["value"] for v in ask(POINTS, "Who has more points, PSV or Ajax?")["card"]["versus"]] == [5, 5]


@pytest.mark.parametrize("stat", [None, "points"])
@pytest.mark.parametrize("question", [
    "Who gets more points per game, PSV or Ajax?", "Who has the better points-per-game, PSV or Ajax?", "Who has more points in the Champions League, PSV or Ajax?",
    "Who has more points in all competitions, PSV or Ajax?", "Who has more points in the games against each other, PSV or Ajax?", "Points in PSV head to head with Ajax", "Who dropped more points, PSV or Ajax?",
    "Who had more points after 10 games, PSV or Ajax?", "Who has more points after deductions, PSV or Ajax?",
    "Who has more points from their five most recent games, PSV or Ajax?", "Who had more points in October, PSV or Ajax?", "Who has more points against Manchester United, PSV or Ajax?",
])
def test_other_points_get_a_computed_answer(ask, cup_win, stat, question):
    ask({**PAIR, "stat": stat}, question)
    assert computed(ask)


@pytest.mark.parametrize("stat", [None, "wins"])
@pytest.mark.parametrize("word", ["points", "pts"])
def test_points_the_ai_missed_get_a_computed_answer(ask, stat, word):
    ask({**PAIR, "stat": stat}, f"Who has more {word}, PSV or Ajax?")
    assert computed(ask)


def test_the_ai_decides_that_a_question_is_about_points(ask):
    assert ask(POINTS, "Who has done better in the league, PSV or Ajax?")["card"]["say"].startswith("PSV and Ajax are level on points this season in the league")


def test_points_without_a_competition_are_not_counted_when_the_question_leaves_something_out(ask, cup_win):
    ask(POINTS, "Who has more points excluding the Champions League, PSV or Ajax?")
    assert computed(ask)


def test_a_league_the_question_names_is_used_when_the_ai_writes_league(ask):
    body = ask({**PAIR, "competition": "league"}, "Compare PSV and Ajax in the Premier League this season")
    assert body["read_as"] == "Team comparison: PSV, Ajax, Premier League, 2026/27"
    ask({**PAIR, "competition": "league"}, "Compare PSV and Ajax in the Champions League this season")
    assert computed(ask)


# One club's points, and clubs ranked by points

CLUB_POINTS = q("team_season_record", team="PSV", stat="points")
BY_POINTS = q("team_ranking", stat="points", limit=10)


def test_a_clubs_points_are_its_league_points(ask, cup_win):
    body = ask(CLUB_POINTS, "PSV points this season")
    assert body["headline"] == "PSV: 5 points this season in the league, before any points deductions"
    assert body["summary"] == "PSV: 5 points from 4 matches."
    assert (body["card"]["number"], body["card"]["unit"]) == (5, "points")
    assert body["card"]["say"] == "PSV have 5 points this season in the league, before any points deductions."
    # Not "League and Champions League games only."
    assert body["card"]["line"] == "1 win, 2 draws and 1 loss."
    assert [(r["competition"], r["points"]) for r in body["proof"]] == [("Premier League", 4), ("La Liga", 1), ("All competitions", 5)]
    assert body["read_as"] == "Team season record: PSV, points, the league, 2026/27"
    assert "All competitions" not in body["assumptions"]
    assert [system for system, _ in ask.ai.sent] == [answer.PICK]


@pytest.mark.parametrize("season, question, points", [
    ("last", "How many points did PSV get last season?", 6), ("every", "PSV points in the last five seasons", 11), (None, "PSV points at home", 3),
    (None, "PSV away points this season", 2), (None, "PSV points in the Premier League", 4), (None, "PSV league pts", 5),
])
def test_a_clubs_points_take_a_season_a_venue_and_a_league(ask, cup_win, season, question, points):
    body = ask({**CLUB_POINTS, "season": season}, question)
    assert (body["card"]["number"], body["proof"][-1]["points"]) == (points, points)
    assert "before any points deductions" in body["headline"] and "before any points deductions" in body["card"]["say"]


@pytest.mark.parametrize("stat, question, points, results", [
    *[(stat, "PSV record and points this season", 5, "1 win, 2 draws and 1 loss.") for stat in (None, "points", "wins")],
    (None, "PSV home record and points", 3, "1 win, no draws and 1 loss."), (None, "How many wins and points do PSV have?", 5, "1 win, 2 draws and 1 loss."),
    (None, "PSV points, wins and draws this season", 5, "1 win, 2 draws and 1 loss."),
])
def test_a_clubs_record_and_points_come_together(ask, cup_win, stat, question, points, results):
    body = ask({**CLUB_POINTS, "stat": stat}, question)
    assert (body["card"]["number"], body["card"]["line"]) == (points, results)
    assert "in the league, before any points deductions" in body["card"]["say"] and body["proof"][-1]["points"] == points
    assert not computed(ask)


@pytest.mark.parametrize("question", ["PSV record and points in the Champions League", "PSV record and points in all competitions", "PSV record and points per game", "PSV points from draws"])
def test_a_record_with_points_of_another_kind_gets_a_computed_answer(ask, cup_win, question):
    ask({**CLUB_POINTS, "stat": None}, question)
    assert computed(ask)


def test_no_points_and_one_point_are_plain_sentences(ask):
    assert ask({**CLUB_POINTS, "team": "Ajax"}, "Ajax points last season")["card"]["say"].startswith("Ajax have no points in 2025/26")
    card = ask({**CLUB_POINTS, "competition": "esp.1"}, "PSV points in La Liga this season")["card"]
    assert (card["number"], card["unit"]) == (1, "point") and card["say"].startswith("PSV have 1 point this season in La Liga")


def test_clubs_are_ranked_by_points_away_from_home(ask, cup_win):
    body = ask(BY_POINTS, "Which team has the most points away from home?")
    top = body["proof"][0]
    assert body["headline"] == "Most points away from home this season across the five leagues: Ajax with 4, before any points deductions"
    assert (top["team"], top["played"], top["points"]) == ("Ajax", 3, 4)
    assert body["card"]["say"] == "Ajax have won the most points away from home this season across the five leagues, with 4, before any points deductions."
    assert (body["card"]["number"], body["card"]["unit"]) == (4, "points")
    assert not body["card"]["line"]
    assert [system for system, _ in ask.ai.sent] == [answer.PICK]


@pytest.mark.parametrize("season, question, rows", [
    ("last", "Which Premier League team had the most points last season?", [(1, "PSV", 3)]),
    (None, "Most points at home in the Premier League", [(1, "Manchester City", 5), (2, "PSV", 3), (3, "Ajax", 1)]),
])
def test_a_ranking_by_points_takes_a_season_a_venue_and_a_league(ask, season, question, rows):
    assert ranked(ask({**BY_POINTS, "competition": "league", "season": season}, question), "points")[:3] == rows


def test_a_ranking_by_points_covers_several_seasons(ask, cup_win):
    body = ask({**BY_POINTS, "season": "every", "competition": "eng.1"}, "Premier League teams with the most points over the last five seasons")
    assert ranked(body, "points")[:3] == [(1, "Manchester City", 7), (1, "PSV", 7), (3, "Ajax", 5)]


@pytest.mark.parametrize("competition, season", [("eng.1", None), ("eng.1", "this"), ("league", None), (None, None)])
def test_points_in_one_whole_league_this_season_are_its_table(ask, conn, season, competition):
    """The table has the official points, also if the AI picks the ranking."""
    row = {"team": "Ajax", "team_id": "802", "stats": {"rank": "1", "points": "99"}}
    db.save_standings(conn, "eng.1", {"season": 2026, "groups": [{"name": "overall", "rows": [row]}]})
    body = ask({**BY_POINTS, "competition": competition, "season": season}, "Which Premier League team has the most points?")
    assert body["headline"] == "Premier League table" and body["proof"][0]["points"] == "99"
    assert body["request"]["query"] == "competition_table"


def test_a_shootout_is_a_draw_in_a_clubs_points(ask, conn):
    conn.execute("update matches set home_shootout = 4, away_shootout = 3 where id in ('85', '87')")
    assert ask(CLUB_POINTS, "PSV points this season")["card"]["number"] == 5
    assert ranked(ask({**BY_POINTS, "competition": "esp.1", "venue": "away"}, "Most away points in La Liga"), "points") == [(1, "Ajax", 3), (2, "PSV", 1)]


@pytest.mark.parametrize("request_, question, stat", [
    *[(CLUB_POINTS, "PSV points per game", stat) for stat in (None, "points", "wins")],
    *[(CLUB_POINTS, question, stat) for stat in (None, "points") for question in (
        "PSV points in the Champions League", "PSV points in all competitions", "PSV points in their last 5 games", "PSV points against relegated sides", "How many points have PSV dropped?",
        "PSV points in October", "PSV points excluding the Champions League", "How many points do PSV need to win the league?", "How many points are PSV away from the top four?",
        "What is the most points PSV have got in a season?", "PSV's lowest points total", "PSV points after deductions",
    )],
    *[(CLUB_POINTS, question, None) for question in (
        "PSV points against Ajax", "How many points off the top are PSV?", "How many points to win the league for PSV?", "How many points are PSV behind the leaders?",
        "How many points clear are PSV?", "PSV points season by season",
    )],
    *[(BY_POINTS, question, stat) for stat in (None, "points", "wins") for question in (
        "Which team has the most points per game?", "Which team has the most points in the Champions League?", "Which Premier League team has the fewest points?",
        "Most points in the last 5 games in the Premier League", "Most points against the top half in the Premier League", "Most points in the Premier League since January",
    )],
    (BY_POINTS, "Most points in a single season in the Premier League", None), (BY_POINTS, "Which Premier League team has dropped the most points?", None),
])
def test_points_of_another_kind_get_a_computed_answer(ask, cup_win, stat, request_, question):
    ask({**request_, "stat": stat}, question)
    assert computed(ask)


def test_a_table_picked_for_points_away_from_home_gets_a_computed_answer(ask):
    ask(q("competition_table", competition="eng.1"), "Which Premier League team has the most points away from home?")
    assert computed(ask)


def test_points_in_each_season_have_no_verified_answer(ask):
    ask(q("team_by_season", team="PSV", stat="points", season="every"), "PSV pts tally by season")
    assert computed(ask)
