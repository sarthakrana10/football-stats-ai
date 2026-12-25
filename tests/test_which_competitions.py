"""The Card says which competitions count when the fan names none, on the small league of test_blanks."""
import pytest

from tests.test_blanks import AJAX, GOALS, HERS, MEETINGS, PAIR, RECORD, TOP, ask, ask_sql, computed, cup, q  # noqa: F401

LINE = "League and Champions League games only."
EVERYONE = {**TOP, "competition": None}


@pytest.mark.parametrize("request_, question, line", [
    (GOALS, "Ann Bee goals", f"In 5 games. 2 in the Premier League, 2 in La Liga, 5 in the Champions League. {LINE}"),
    (GOALS, "Ann Bee goals in all competitions", f"In 5 games. 2 in the Premier League, 2 in La Liga, 5 in the Champions League. {LINE}"),
    (GOALS, "How many goals has Premier League star Ann Bee scored in all competitions?", f"In 5 games. 2 in the Premier League, 2 in La Liga, 5 in the Champions League. {LINE}"),
    (q("player_recent_form", player="Ann Bee", stat="goals", games=6), "Ann Bee last 6 games", f"In 2025/26 and 2026/27. {LINE}"),
    (q("player_by_season", player="Ann Bee", stat="goals", season="every"), "Ann Bee goals each season", f"In the last five seasons. {LINE}"),
    (EVERYONE, "Top scorers", LINE),
    (PAIR, "Compare Ann Bee and Cy Dee goals", LINE),
])
def test_a_verified_card_says_which_competitions_count_after_the_seasons(ask, cup, request_, question, line):  # noqa: F811
    assert ask(request_, question)["card"]["line"] == line
    assert not computed(ask)


@pytest.mark.parametrize("request_, question", [
    ({**GOALS, "competition": "league"}, "Ann Bee league goals"),
    ({**GOALS, "competition": "eng.1"}, "Ann Bee Premier League goals"),
    ({**RECORD, "competition": "uefa.champions"}, "PSV Champions League record"),
    (TOP, "Top scorers in the Premier League"),
    (GOALS, "Ann Bee league and Champions League goals"),
    (q("team_comparison", team="PSV", opponent="Ajax", stat="points"), "Who has more points, PSV or Ajax?"),
    # One match.
    (q("player_recent_form", player="Ann Bee", stat="goals", games=1), "Ann Bee's last game"),
    (q("team_recent_form", team="PSV", games=1), "PSV's last match"),
])
def test_a_verified_card_leaves_it_out_for_a_named_competition_or_the_league(ask, cup, request_, question):  # noqa: F811
    body = ask(request_, question)
    assert LINE not in body["card"].get("line", "") and not computed(ask)


@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("question, sql, said", [
    ("Ann Bee goals", HERS.format(" and season = 2026"), True),
    ("Ann Bee goals this season in all competitions", HERS.format(" and season = 2026"), True),
    ("Ann Bee goals this season", HERS.format(" and season = 2026 and competition in ('eng.1', 'esp.1', 'uefa.champions')"), True),
    ("Ann Bee goals this season in each competition", "select competition, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' and season = 2026 group by competition order by goals desc", True),
    ("Ann Bee goals this season", "select sum(goals) as goals, sum(goals) filter (where competition = 'uefa.champions') as european from player_matches_ai where player = 'Ann Bee' and season = 2026", True),
    ("Ann Bee goals this season", "select sum(goals) as goals from (select goals from player_matches_ai where player = 'Ann Bee' and season = 2026 and competition = 'eng.1' "
     "union all select goals from player_matches_ai where player = 'Ann Bee' and season = 2026 and competition = 'uefa.champions') m", True),
    # The query counts one kind of competition.
    ("Ann Bee goals this season", HERS.format(" and season = 2026 and competition <> 'uefa.champions'"), False),
    ("Ann Bee league goals this season", HERS.format(" and season = 2026 and competition <> 'uefa.champions'"), False),
    ("Ann Bee goals this season in the Premier League and the Champions League", HERS.format(" and season = 2026 and competition in ('eng.1', 'uefa.champions')"), False),
    ("Ann Bee goals this season outside the Premier League", HERS.format(" and season = 2026 and competition <> 'eng.1'"), False),
])
def test_a_computed_card_says_it_in_the_same_words(ask_sql, cup, question, sql, said):  # noqa: F811
    body = ask_sql(question, (None, sql))
    assert body["card"]["line"] == (f"In 2026/27. {LINE}" if said else "In 2026/27."), body


LAST = "(select {} from player_matches_ai where team = 'PSV'{})"


@pytest.mark.parametrize("condition, end, said", [
    ("match_date = '2026-11-09'", "", False), ("match_id = '86'", "", False), ("match_id in ('86')", "", False),
    (f"match_id = {LAST.format('match_id', ' order by match_date desc limit 1')}", "", False), (f"match_date = {LAST.format('max(match_date)', '')}", "", False),
    ("season >= 2022", " order by match_date desc limit 1", False),
    # The best of all games, several games, and a game that only says which opponent.
    ("season >= 2022", " order by goals_for desc, match_date desc limit 1", True), ("season >= 2022", " order by match_date desc limit 2", True), ("match_id in ('86', '87')", "", True),
    (f"opponent = {LAST.format('opponent', ' order by match_date desc limit 1')}", "", True),
])
def test_a_computed_card_about_one_match_leaves_it_out(ask_sql, condition, end, said):  # noqa: F811
    sql = f"select match_date, opponent, goals_for from player_matches_ai where player = 'Ann Bee' and {condition}{end}"
    body = ask_sql("A match of Ann Bee", ("every", sql), headline="Done")
    assert (LINE in body["card"].get("line", "")) is said
