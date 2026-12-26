"""Number words the AI wrote that aren't results, such as "by one player". Any other number that code didn't fill in is still refused."""
import pytest

from tests.test_rankings import accepted, ask, headline_rejected, schema  # noqa: F401

pytestmark = pytest.mark.usefixtures("read_by_ai")
LEAGUE = "competition = 'eng.1' and season = 2026"
RECORD = f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc fetch first 1 rows with ties"
STAR = f"select player, goals, 0 as titles from player_seasons_ai where player = 'Star' and {LEAGUE}"
THREE = f"select player, goals from player_seasons_ai where {LEAGUE} and goals between 2 and 5 order by goals"
LAST_SEASON = "select team, match_date, goals from player_matches_ai where competition = 'eng.1' and season = 2025 order by match_date fetch first {} rows with ties"
NAMED = "{1.player}, {2.player} and {3.player}"


def calls(ask, body):  # noqa: F811
    trace = ask.conn.execute("select trace from questions where id = %s", (body["question_id"],)).fetchone()["trace"]
    return [c["step"] for c in trace["calls"]]


@pytest.mark.parametrize("question, sql, headline, shown", [
    ("Most goals in a Premier League season", RECORD, "The most goals by one player in a single Premier League season is {1.goals}, by {1.player}", "The most goals by one player in a single Premier League season is 9, by Star"),
    ("Star league titles this season", STAR, "{1.player} has won {1.titles} league titles across the five leagues", "Star has won 0 league titles across the five leagues"),
    ("Which teams got relegated from the Premier League last season?", LAST_SEASON.format(3), "The bottom three of the Premier League table last season were {1.team}, {2.team} and {3.team}",
     "The bottom three of the Premier League table last season were Reds, Reds and Reds"),
    ("Most goals in a Premier League season", RECORD, "{1.player} has the most goals for one club in one season", "Star has the most goals for one club in one season"),
    ("Most goals in a Premier League season", RECORD, "{1.player} scored {1.goals} goals in one match", "Star scored 9 goals in one match"),
    ("Most goals in a Premier League season", RECORD, "{1.player} holds the record for most goals in one Premier League season, with {1.goals}", "Star holds the record for most goals in one Premier League season, with 9"),
    ("Fewest goals in the Premier League this season", THREE, f"The bottom 3 are {NAMED}", None),
    ("Fewest goals in the Premier League this season", THREE, f"Top three: {NAMED}", None),
    ("Fewest goals in the Premier League this season", THREE, f"The players in the bottom three are {NAMED}", None),
    ("Fewest goals in the Premier League this season", THREE, f"{NAMED} are the bottom three", None),
    ("Fewest goals in the Premier League this season", THREE, f"The fewest goals in the five leagues were scored by {NAMED}", None),
])
def test_a_number_word_that_is_not_a_result_needs_no_rewrite(ask, question, sql, headline, shown):  # noqa: F811
    body = accepted(ask, question, sql, headline=headline)
    assert calls(ask, body) == ["pick", "compute"]
    assert body["headline"] == (shown or body["headline"]) and "message" not in body


@pytest.mark.parametrize("question, sql, headline", [
    ("Which teams got relegated from the Premier League last season?", LAST_SEASON.format(4), "The bottom three of the Premier League table last season were {1.team}, {2.team} and {3.team}"),
    ("Fewest goals in the Premier League this season", THREE, f"The bottom four are {NAMED}"),
    ("Fewest goals in the Premier League this season", THREE, f"{NAMED} finished bottom three times"),
    ("Fewest goals in the Premier League this season", THREE, f"{NAMED} finished in the bottom three"),
    *[("Fewest goals in the Premier League this season", THREE, said) for said in (
        "{1.player} is clear of the bottom three", "{1.player} finished above the bottom three", "{1.player} have reached the top three",
        "Clear of the bottom three is {1.player}", "Outside the top three is {1.player}", "{1.player} has {1.goals} goals. He avoided the bottom three",
    )],
    ("Fewest goals in the Premier League this season", THREE, f"The bottom three are {NAMED}, with three goals"),
    *[("Star goals in the Premier League this season", STAR, "{1.player} " + said) for said in (
        "scored one goal", "has {1.goals} goals, one more than last time", "has the most goals and won one match", "scored in one match", "scored {1.goals} goals in only one match",
        "has the most goals, only in one match", "scored {1.goals} goals one match ago", "has the most goals by one", "has the most goals, ahead by one match", "is the best for one season",
        "has {1.goals} goals in one match or two", "has played one season", "has {1.goals} goals from one shot",
        "has the most goals by two players", "has won five league titles", "has won five leagues", "has won all five leagues", "has scored in five leagues", "has titles across the four leagues",
        "has {1.goals} goals and has played in one match", "has {1.goals} goals, all in one match", "has {1.goals} goals, all against one team", "has the most goals, all in one match",
        "has scored in the five leagues",
    )],
    ("Star goals in the Premier League this season", STAR, "Only one player scored 30"),
    ("Star goals in the Premier League this season", STAR, "The most goals by one player is 30"),
    ("Star goals in the Premier League this season", STAR, "Only one player has {1.goals} goals"),
])
def test_any_other_number_is_still_refused(ask, question, sql, headline):  # noqa: F811
    headline_rejected(ask, question, sql, headline=headline)  # One rewrite, and no new query.
