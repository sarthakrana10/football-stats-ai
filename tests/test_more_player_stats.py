"""Chances created, xG, yellow cards, and goals and assists together in the Verified queries, on the small league of test_blanks."""
import pytest

from app import db
from tests.test_blanks import ask, computed, q  # noqa: F401

TOP = q("top_players", stat="yellow_cards", limit=10)
PAIR = q("player_comparison", player="Ann Bee", opponent="Cy Dee", stat="xg")


@pytest.fixture(autouse=True)
def small_league(ask, conn):  # noqa: F811
    conn.execute("delete from appearances where player_id not in ('x1', 'x2', 'x3')")


@pytest.fixture
def stats(ask, conn):  # noqa: F811
    """This season Ann is booked in both matches in England and Cy in one. Ann's xG is missing for one of her two games with Detailed stats."""
    for match, player in (("84", "x1"), ("85", "x1"), ("86", "x2"), ("81", "x2")):
        conn.execute("update appearances set stats = stats || '{\"yellowCards\": 1}' where match_id = %s and player_id = %s", (match, player))
    db.save_detailed(conn, "84", {"x1": {"expectedGoals": 0.35, "shotAssists": 2}, "x2": {"expectedGoals": 0.2, "shotAssists": 1}})
    db.save_detailed(conn, "86", {"x1": {"shotAssists": 0}, "x2": {"expectedGoals": 0.31, "shotAssists": 4}})
    db.save_detailed(conn, "88", {"x3": {"minutes": 90}})


def ranking(body, *columns):
    return [tuple(r[c] for c in ("rank", "player", "total", *columns)) for r in body["proof"]]


# Top players

def test_the_most_yellow_cards(ask, stats):  # noqa: F811
    body = ask(TOP, "Who has the most yellow cards?")
    assert ranking(body) == [(1, "Ann Bee", 2), (2, "Cy Dee", 1)]
    assert body["headline"] == "All competitions, most yellow cards this season: top 2"
    assert body["summary"] == "Ann Bee leads with 2."
    assert (body["card"]["number"], body["card"]["unit"], body["card"]["tab"]) == (2, "yellow cards", "Top yellow cards")
    assert body["card"]["say"] == "Ann Bee leads with 2 yellow cards this season in all competitions."
    assert "coverage_note" not in body and len(ask.ai.sent) == 1


def test_a_tie_on_yellow_cards_names_both(ask, stats):  # noqa: F811
    body = ask({**TOP, "team": "Ajax", "season": "every", "limit": 1}, "Most yellow cards for Ajax over the last five seasons")
    assert ranking(body) == [(1, "Cy Dee", 2)]
    body = ask({**TOP, "competition": "league", "season": "every", "venue": "home", "limit": 1}, "Most yellow cards in league home games in the last five seasons")
    assert ranking(body) == [(1, "Ann Bee", 1), (1, "Cy Dee", 1)]
    assert body["summary"] == "Ann Bee and Cy Dee lead with 1."
    assert body["card"]["unit"] == "yellow card"
    assert "with 1 yellow card at home" in body["card"]["say"]


def test_goals_and_assists_are_ranked_together_and_shown_apart(ask):  # noqa: F811
    body = ask({**TOP, "stat": "goals_and_assists"}, "Who has the most goals and assists?")
    assert ranking(body, "goals", "assists") == [(1, "Ann Bee", 5, 4, 1), (2, "Cy Dee", 3, 1, 2)]
    assert body["card"]["say"] == "Ann Bee leads with 5 goals and assists this season in all competitions."
    assert body["card"]["bars"] == [{"name": "Ann Bee", "value": 5}, {"name": "Cy Dee", "value": 3}]


def test_a_missing_stat_is_left_out_of_a_ranking_and_not_zero(ask, stats):  # noqa: F811
    body = ask({**TOP, "stat": "xg"}, "Who has the most xG?")
    assert ranking(body, "games", "games counted") == [(1, "Cy Dee", 0.51, 3, 2), (2, "Ann Bee", 0.35, 4, 1)]
    assert body["card"]["say"] == "Cy Dee leads with 0.51 xG this season in all competitions."
    assert body["coverage_note"] == "Some of these players' games have no xG, and aren't counted."
    assert (body["card"]["number"], body["card"]["unit"]) == (0.51, "xG")


def test_players_level_as_shown_share_first_place(ask, stats, conn):  # noqa: F811
    db.save_detailed(conn, "84", {"x1": {"expectedGoals": 0.3512}, "x2": {"expectedGoals": 0.3488}})
    body = ask({**TOP, "stat": "xg", "competition": "eng.1", "limit": 1}, "Most xG in the Premier League")
    assert ranking(body) == [(1, "Ann Bee", 0.35), (1, "Cy Dee", 0.35)]


def test_one_team_one_venue_and_one_competition_count_for_chances_created(ask, stats):  # noqa: F811
    chances = {**TOP, "stat": "chances_created"}
    assert ranking(ask(chances, "Most chances created")) == [(1, "Cy Dee", 5), (2, "Ann Bee", 2)]
    assert ranking(ask({**chances, "competition": "eng.1"}, "Most chances created in the Premier League")) == [(1, "Ann Bee", 2), (2, "Cy Dee", 1)]
    assert ranking(ask({**chances, "team": "PSV", "venue": "home"}, "PSV's most chances created at home")) == [(1, "Ann Bee", 2)]
    assert ask({**chances, "venue": "home", "team": "Ajax"}, "Ajax's most chances created at home")["message"] == "No chances created recorded for Ajax at home this season yet."


@pytest.mark.parametrize("season, when", [("every", "in the last five seasons"), (2022, "since 2022/23")])
def test_all_seasons_of_a_detailed_stat_keep_their_note(ask, stats, season, when):  # noqa: F811
    body = ask({**TOP, "stat": "chances_created", "season": season}, f"Most chances created {when}")
    assert ranking(body)[0] == (1, "Cy Dee", 5) and "in the last five seasons" in body["headline"]
    assert "The data has chances created from 2026/27 on, so this has none for earlier seasons." in body["coverage_note"]
    before = ask({**TOP, "stat": "chances_created", "season": "last"}, "Most chances created last season")
    assert before["message"] == "The data has chances created from 2026/27 on, so this has none for earlier seasons."


    cards = ask({**TOP, "season": season}, f"Most yellow cards {when}")
    assert ranking(cards)[0] == (1, "Ann Bee", 2) and "coverage_note" not in cards


def test_one_goal_or_assist(ask, conn):  # noqa: F811
    conn.execute("update appearances set stats = case when match_id = '87' and player_id = 'x1' then '{\"totalGoals\": 1}'::jsonb else '{}' end")
    for request in (q("player_season_stat", player="Ann Bee"), q("favourite_opponents", player="Ann Bee"), TOP):
        body = ask({**request, "stat": "goals_and_assists"}, "Ann Bee goals and assists this season" if request is not TOP else "Most goals and assists this season")
        assert (body["card"]["number"], body["card"]["unit"]) == (1, "goal or assist")
    assert "leads with 1 goal or assist this season" in body["card"]["say"]


def test_an_everyday_word_is_a_ranking_by_its_stat(ask, stats):  # noqa: F811
    body = ask({**TOP, "stat": "chances_created", "competition": "eng.1"}, "Best playmaker in the Premier League")
    assert body["proof"][0]["player"] == "Ann Bee" and "Best playmaker = chances created" in body["assumptions"]


# One player

def test_a_players_yellow_cards(ask, stats):  # noqa: F811
    body = ask(q("player_season_stat", player="Ann Bee", stat="yellow_cards"), "Ann Bee yellow cards this season")
    assert body["headline"] == "Ann Bee (PSV): 2 yellow cards this season (2 Premier League, 0 La Liga)"
    assert [r["yellow cards"] for r in body["proof"]] == [0, 0, 1, 1]
    assert (body["card"]["number"], body["card"]["unit"], body["card"]["say"]) == (2, "yellow cards", "Ann Bee has 2 yellow cards this season.")
    one = ask(q("player_season_stat", player="Ann Bee", stat="yellow_cards", venue="away"), "Ann Bee away yellow cards this season")
    assert "1 yellow card away from home" in one["headline"] and one["card"]["unit"] == "yellow card"


@pytest.mark.parametrize("request_, question, headline", [
    (q("player_recent_form", player="Ann Bee", games=3), "Ann Bee yellow cards in her last 3 games", "Ann Bee (PSV): 1 yellow card in his last 3 games"),
    (q("player_by_season", player="Cy Dee", season="every"), "Cy Dee yellow cards each season", "2024/25 1, 2025/26 0, 2026/27 1"),
    ({**q("big_games", player="Ann Bee"), "at_least": 1}, "How many games has Ann Bee had 1 or more yellow cards in?", "2 games with 1 or more yellow cards in 4 games this season"),
    (q("favourite_opponents", player="Ann Bee"), "Who has Ann Bee got the most yellow cards against?", "2 against Ajax"),
])
def test_the_other_player_totals_take_yellow_cards(ask, stats, request_, question, headline):  # noqa: F811
    body = ask({**request_, "stat": "yellow_cards"}, question)
    assert headline in body["headline"] and any("yellow cards" in r for r in body["proof"])
    assert body["answer_type"] == "verified"


# Two players

def test_a_comparison_by_yellow_cards(ask, stats):  # noqa: F811
    body = ask({**PAIR, "stat": "yellow_cards"}, "Ann Bee or Cy Dee: who has more yellow cards?")
    assert body["headline"] == "Ann Bee (PSV): 2 yellow cards; Cy Dee (Ajax): 1 yellow card this season"
    assert (body["summary"], body["card"]["say"]) == ("Ann Bee has more yellow cards.", "Ann Bee has more yellow cards this season.")
    assert body["proof"][-1]["yellow cards"] == 1


def test_a_comparison_by_a_detailed_stat_says_how_many_games_have_it(ask, stats):  # noqa: F811
    body = ask(PAIR, "Compare Ann Bee and Cy Dee by xG")
    assert body["headline"] == "Ann Bee (PSV): 0.35 xG from 1 of 4 games; Cy Dee (Ajax): 0.51 xG from 2 of 3 games this season"
    assert body["card"]["versus"] == [{"name": "Ann Bee", "value": 0.35}, {"name": "Cy Dee", "value": 0.51}]
    assert body["card"]["line"].startswith("Ann Bee: 0.35 xG from 1 of 4 games. Cy Dee: 0.51 xG from 2 of 3 games.")
    assert [(r["player"], r["competition"], r["xG"]) for r in body["proof"]][:3] == [("Ann Bee", "Premier League", 0.35), ("Ann Bee", "La Liga", "n/a"), ("Ann Bee", "All competitions", 0.35)]
    every = ask({**PAIR, "season": "every"}, "Compare Ann Bee and Cy Dee by xG in the last five seasons")
    assert "The data has xG from 2026/27 on" in every["coverage_note"]


def test_a_comparison_never_beats_a_player_without_the_stat(ask, stats):  # noqa: F811
    body = ask({**PAIR, "opponent": "Vic Zed"}, "Compare Ann Bee and Vic Zed by xG")
    assert body["headline"] == "Ann Bee (PSV): 0.35 xG from 1 of 4 games; Vic Zed (Manchester United): xG n/a this season"
    assert body["summary"] == "Vic Zed's xG isn't available." and "versus" not in body["card"]
    assert body["card"]["say"] == "Vic Zed's xG isn't available this season."
    assert body["card"]["line"].startswith("Ann Bee: 0.35 xG from 1 of 4 games.")
    neither = ask({**PAIR, "season": "last"}, "Compare Ann Bee and Cy Dee by xG last season")
    assert neither["card"]["say"] == "Ann Bee and Cy Dee's xG isn't available in 2025/26."


# The AI picks the wrong stat

@pytest.mark.parametrize("request_, question", [
    ({**TOP, "stat": "goals"}, "Top scorers excluding own goals"), (q("player_season_stat", player="Ann Bee", stat="goals"), "Ann Bee goals, not counting own goals"),
    (q("player_season_stat", player="Ann Bee", stat="goals"), "Ann Bee goals but don't count own goals"), ({**TOP, "stat": "chances_created"}, "Who has the most key passes?"),
    ({**TOP, "stat": "xg"}, "Most expected goals this season"), (TOP, "Most bookings this season"),
])
def test_a_stat_that_was_read_right_is_verified(ask, stats, request_, question):  # noqa: F811
    assert ask(request_, question)["answer_type"] == "verified" and not computed(ask)


@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("request_, question", [
    ({**TOP, "stat": "goals"}, "Who has scored the most own goals?"), ({**TOP, "stat": "goals"}, "Most own goals excluding the Champions League"),
    ({**TOP, "stat": "goals"}, "Who has gone longest without own goals?"), (q("team_ranking", stat="goals", limit=10), "Which team has the most goals excluding own goals?"),
    ({**TOP, "stat": "goals"}, "Who has the most expected goals?"), (q("player_season_stat", player="Ann Bee", stat="assists"), "Ann Bee expected assists"),
    ({**TOP, "stat": "goals"}, "Who has the most bookings?"), ({**TOP, "stat": "assists"}, "Who has the most key passes?"),
])
def test_another_stat_by_any_of_its_names_is_never_shown(ask, stats, request_, question):  # noqa: F811
    ask(request_, question)
    assert computed(ask)


@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("request_, question", [
    ({**TOP, "stat": "goals"}, "Who has the most yellow cards?"), (TOP, "Who has the most red cards?"),
    ({**TOP, "stat": "chances_created"}, "Who has the most big chances created?"), ({**TOP, "stat": "goals"}, "Who has the most xG?"),
    ({**PAIR, "stat": None}, "Compare Ann Bee and Cy Dee by yellow cards"), (q("player_season_stat", player="Ann Bee", stat="assists"), "Ann Bee chances created"),
    (TOP, "Who has the fewest yellow cards?"), ({**TOP, "stat": "xg"}, "Who has the most xG per 90?"), (TOP, "Who gets the most yellow cards per game?"),
])
def test_a_stat_or_order_the_question_does_not_ask_for_is_never_shown(ask, stats, request_, question):  # noqa: F811
    ask(request_, question)
    assert computed(ask)


def test_a_rate_named_with_another_stat_is_still_verified(ask, stats, conn):  # noqa: F811
    db.save_detailed(conn, "84", {"x1": {"minutes": 90, "totalShots": 4, "expectedGoals": 0.4}})
    db.refresh_ai_views(conn)
    for stat, question in (("goals_per_shot", "Best goals from shots in the Premier League"), ("xg_per90", "Best xG per 90 minutes in the Premier League")):
        assert ask(q("rate_ranking", stat=stat, competition="eng.1", limit=5), question)["answer_type"] == "verified"


@pytest.mark.parametrize("request_, question", [
    (q("team_season_record", team="PSV"), "PSV yellow cards this season"), (q("team_season_record", team="PSV", stat="points"), "PSV yellow cards this season"),
    (q("team_ranking", stat="points", limit=10), "Which team has the most yellow cards?"),
])
def test_a_clubs_cards_are_never_its_record_or_its_points(ask, stats, request_, question):  # noqa: F811
    ask(request_, question)
    assert computed(ask)
