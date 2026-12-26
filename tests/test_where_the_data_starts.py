"""Answers over every season say in their first sentence that the data starts in 2022/23, on the small league of test_blanks. Ann has 11 goals in it."""
import pytest
from fastapi.testclient import TestClient

from app import answer
from app.main import OutOfTime, app, get_client
from tests.stand_in import StandInAI
from tests.test_blanks import AJAX, GOALS, HERS, MEETINGS, PAIR, RECORD, TOP, UTD, ask, ask_sql, play  # noqa: F401
from tests.test_records import BIGGEST, RUN

NO_EARLIER = "I don't have seasons before that."
BOTH_KINDS = "League and Champions League games only."
ALL = HERS.format("")
HERS_ALL = "select player, sum(goals) as goals from player_matches_ai where player = 'Ann Bee' group by player_id, player"


def repairs(ask):  # noqa: F811
    return sum(system == answer.FIX for system, _ in ask.ai.sent)


@pytest.fixture
def says(ask_sql):  # noqa: F811
    """The reply to a question answered with this sentence, and after a rewrite with that one."""
    def post(headline, repair="", question="Ann Bee goals as a sub", seasons="every", sql=HERS_ALL):
        body = ask_sql(question, (seasons, sql), headline=headline, repair=repair)
        assert ask_sql.problems() == []
        return body
    return post


# Computed Answers

@pytest.mark.parametrize("headline, say", [
    ("{1.player} has {1.goals} goals", "Since 2022/23, Ann Bee has 11 goals."),
    ("The top scorer is {1.player}", "Since 2022/23, the top scorer is Ann Bee."),
    ("Premier League fans saw {1.goals} goals", "Since 2022/23, Premier League fans saw 11 goals."),
    ("Yes, {1.player} has {1.goals} goals", "Yes, since 2022/23, Ann Bee has 11 goals."),
    ("No, she has {1.goals} goals", "No, since 2022/23, she has 11 goals."),
    # What the AI already says of the seasons isn't said twice.
    ("Since 2022/23, {1.player} has {1.goals} goals", "Since 2022/23, Ann Bee has 11 goals."),
    ("{1.player} has {1.goals} goals since 2022/23", "Since 2022/23, Ann Bee has 11 goals."),
    ("{1.player}, since 2022/23, has {1.goals} goals", "Since 2022/23, Ann Bee has 11 goals."),
    ("{1.player} has {1.goals} goals since the 2022/23 season, more than anyone", "Since 2022/23, Ann Bee has 11 goals, more than anyone."),
    ("From 2022/23 to 2026/27, {1.player} has {1.goals} goals", "Since 2022/23, Ann Bee has 11 goals."),
    ("Yes, in the last five seasons, {1.player} has {1.goals} goals", "Yes, since 2022/23, Ann Bee has 11 goals."),
    ("Yes, since 2022/23, {1.player} has {1.goals} goals", "Yes, since 2022/23, Ann Bee has 11 goals."),
    ("{1.player} has the most goals in the last five seasons of the Premier League", "Since 2022/23, Ann Bee has the most goals in the Premier League."),
    ("In the last five seasons of the Premier League, {1.player} has {1.goals} goals", "Since 2022/23, in the Premier League, Ann Bee has 11 goals."),
    # A name keeps its capital.
    ("In-Beom Hwang trails {1.player}", "Since 2022/23, In-Beom Hwang trails Ann Bee."),
])
def test_a_computed_answer_over_every_season_starts_with_the_first(says, headline, say):
    body = says(headline)
    assert body["card"]["say"] == say and body["headline"] == say.rstrip(".")
    assert body["card"]["line"] == BOTH_KINDS


@pytest.mark.parametrize("question, seasons, sql, headline", [
    ("Ann Bee goals as a sub this season", None, HERS_ALL.replace("group", "and season = 2026 group"), "{1.player} has {1.goals} goals"),
    ("Ann Bee goals as a sub in 2024/25", None, HERS_ALL.replace("group", "and season = 2024 group"), "{1.player} has {1.goals} goals"),
    ("Ann Bee goals as a sub in the last five seasons", "every", HERS_ALL, "{1.player} has {1.goals} goals in the last five seasons"),
    ("Ann Bee goals as a sub since 2022/23", "every", HERS_ALL, "{1.player} has {1.goals} goals since 2022/23"),
    ("Ann Bee goals in 2022/23 to 2026/27 as a sub", "every", HERS_ALL, "{1.player} has {1.goals} goals"),
    ("Ann Bee goals as a sub since the start of 2024/25", None, HERS_ALL.replace("group", "and season >= 2024 group"), "{1.player} has {1.goals} goals"),
])
def test_seasons_the_fan_named_are_not_named_again(says, question, seasons, sql, headline):
    body = says(headline, question=question, seasons=seasons, sql=sql)
    assert body["card"]["say"].startswith("Ann Bee has ") and NO_EARLIER not in str(body)


def test_a_stat_that_starts_this_season_does_not_start_in_the_first(ask_sql, conn):  # noqa: F811
    conn.execute("""insert into detailed_stats (match_id, player_id, stats) values ('84', 'x1', '{"minutes": 90}')""")
    body = ask_sql("Ann Bee career minutes as a starter", ("every", "select sum(minutes) as minutes from player_matches_ai where player = 'Ann Bee' and started"), headline="{1.minutes} minutes")
    assert body["card"]["say"] == "90 minutes." and body["card"]["line"].startswith("In 2026/27.") and NO_EARLIER not in str(body)


@pytest.mark.parametrize("question, words", [("Who scored in PSV's last match?", False), ("Who scored in the biggest win PSV ever had?", True)])
def test_one_match_only_does_if_the_fan_asks_about_all_time(says, question, words):
    body = says("{1.player} scored {1.goals}", question=question, sql="select player, goals from player_matches_ai where team = 'PSV' and match_id = '84' and goals > 0")
    assert body["card"]["say"].startswith("Since 2022/23, ") == words


# All-time words

@pytest.mark.parametrize("question", ["Ann Bee career goals as a sub", "Most goals Ann Bee ever scored as a sub", "Ann Bee all-time goals as a sub", "Ann Bee goals as a sub in history"])
def test_an_all_time_question_is_also_told_that_there_is_nothing_earlier(says, question):
    body = says("{1.player} has {1.goals} goals", question=question)
    assert (body["card"]["say"], body["card"]["line"]) == ("Since 2022/23, Ann Bee has 11 goals.", f"{NO_EARLIER} {BOTH_KINDS}")
    assert "coverage_note" not in body


def test_the_start_of_the_data_is_said_once(says):
    body = says("{1.player} has {1.goals} goals", question="Ann Bee career goals since 2015 as a sub")
    assert body["card"]["line"].startswith(NO_EARLIER) and "coverage_note" not in body


@pytest.mark.parametrize("request_, question, say", [
    ({**GOALS, "season": "every"}, "Ann Bee career goals", "Since 2022/23, Ann Bee has 11 goals."),
    ({**PAIR, "season": "every"}, "Ann Bee vs Cy Dee career goals", "Since 2022/23, Ann Bee has more goals."),
    ({**TOP, "season": "every"}, "Premier League all-time top scorer", "Since 2022/23, "),
    ({**RECORD, "season": "every"}, "PSV all-time record", "Since 2022/23, PSV have "),
    ({**BIGGEST, "team": None, "season": "every"}, "Biggest win ever", "Since 2022/23, the biggest win is "),
    ({**RUN, "season": "every"}, "PSV longest unbeaten run ever", "Since 2022/23, PSV's longest unbeaten run is 4 matches."),
    ({**MEETINGS, "games": None}, "PSV all-time record against Ajax", "Since 2022/23, "),
])
def test_so_is_a_verified_one(ask, request_, question, say):  # noqa: F811
    body = ask(request_, question)
    card = body["card"]
    assert card["say"].startswith(say) and card["line"].startswith(NO_EARLIER)
    assert "last five seasons" not in f"{card['say']} {card['line']}".lower() and "coverage_note" not in body


@pytest.mark.parametrize("request_, question, say", [
    ({**BIGGEST, "team": "St. Pauli"}, "St. Pauli biggest win ever", "Since 2022/23, St. Pauli's biggest win is St. Pauli 5-0 Ajax."),
    ({**BIGGEST, "team": "Ajax", "stat": "losses"}, "Ajax biggest defeat ever", "Since 2022/23, Ajax's biggest defeat is St. Pauli 5-0 Ajax."),
    ({**RUN, "team": "St. Pauli"}, "St. Pauli longest unbeaten run ever", "Since 2022/23, St. Pauli's longest unbeaten run is 2 matches."),
])
def test_a_full_stop_in_a_name_ends_no_sentence(ask, conn, request_, question, say):  # noqa: F811
    paul = ("x6", "Pau Lee", ("806", "St. Pauli"), 0, 0)
    play(conn, 61, 2025, 3, ("806", "St. Pauli"), UTD, (4, 0), [paul])
    play(conn, 62, 2025, 4, ("806", "St. Pauli"), AJAX, (5, 0), [paul])
    body = ask({**request_, "season": "every"}, question)
    assert body.get("card", {}).get("say") == say, body


@pytest.mark.parametrize("latest, full, then, say, line", [
    ("and for Ajax?", "Ann Bee goals for Ajax", {**GOALS, "team": "Ajax"}, "Ann Bee has 4 goals for Ajax in the last five seasons.", BOTH_KINDS),
    ("in her career?", "Ann Bee career goals", {**GOALS, "season": "every"}, "Since 2022/23, Ann Bee has 11 goals.", NO_EARLIER),
    ("in her career for PSV?", "Ann Bee career goals for PSV", {**GOALS, "team": "PSV", "season": "every"}, "Since 2022/23, Ann Bee has 7 goals for PSV.", NO_EARLIER),
])
def test_a_follow_up_gets_the_seasons_of_the_whole_question(ask, latest, full, then, say, line):  # noqa: F811
    first = ask(GOALS, "Ann Bee goals this season")
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda *_: then, {latest: full})
    body = TestClient(app).post("/api/ask", json={"question": latest, "earlier": [{"question": "Ann Bee goals this season", "headline": first["card"]["say"]}], "follow_up_of": first["question_id"],
                                                  "chosen": {"Ajax": "802", "PSV": "801"}, "known": first["names"]}).json()
    assert body.get("rewritten") == full and body["card"]["say"] == say and line in body["card"]["line"], body


@pytest.mark.parametrize("request_, question, words", [
    ({**GOALS, "season": "every"}, "Ann Bee goals in all seasons", "in the last five seasons."),
    ({**BIGGEST, "team": None}, "Biggest win", "The biggest win in the last five seasons"),
    (GOALS, "Ann Bee goals this season", "this season."),
    ({**GOALS, "season": "every"}, "Ann Bee career goals in the last five seasons", "in the last five seasons."),
])
def test_other_verified_sentences_stay(ask, request_, question, words):  # noqa: F811
    card = ask(request_, question)["card"]
    assert words in card["say"] and "Since" not in card["say"] and NO_EARLIER not in str(card)


# Records

@pytest.mark.parametrize("said", [
    "holds the record with {1.goals} goals", "holds the Premier League record for goals", "has a record {1.goals} goals", "is the record scorer", "set a record of {1.goals} goals for goals",
    "is a record-breaker", "shares the record", "has the club record", "set a new record against Ajax", "holds the record against Ajax",
])
def test_a_record_gets_one_rewrite(says, ask, said):  # noqa: F811
    body = says("{1.player} " + said, "{1.player} has the most goals, {1.goals}")
    assert body["headline"] == "Since 2022/23, Ann Bee has the most goals, 11" and repairs(ask) == 1


@pytest.mark.parametrize("said", [
    "has a head-to-head record of {1.goals} wins", "has a record of {1.goals} wins", "has the best away record", "has the better head-to-head record", "did not record a goal",
    "improved PSV's record against Ajax", "has a winning record against Ajax", "has an unbeaten record against Ajax", "has a {1.goals}-{1.goals}-{1.goals} record against Ajax",
    "has a record of {1.goals}-{1.goals}-{1.goals}",
])
def test_a_record_of_results_needs_none(says, ask, said):  # noqa: F811
    assert says("{1.player} " + said)["headline"].startswith("Since 2022/23, Ann Bee ") and repairs(ask) == 0


@pytest.mark.parametrize("headline, say", [
    ("{1.player} has the most goals in history", "Since 2022/23, Ann Bee has the most goals."),
    ("{1.player} has the most goals in Premier League history", "Since 2022/23, Ann Bee has the most goals in the Premier League."),
    ("{1.player} has the most goals in the history of the Premier League", "Since 2022/23, Ann Bee has the most goals in the Premier League."),
    ("{1.player} has {1.goals} goals across her whole spell at the club", "Since 2022/23, Ann Bee has 11 goals."),
    ("In PSV's history, {1.player} has {1.goals} goals", "Since 2022/23, Ann Bee has 11 goals."),
    ("In their history, the top scorer is {1.player}", "Since 2022/23, the top scorer is Ann Bee."),
    ("{1.player} is the all-time top scorer", "Since 2022/23, Ann Bee is the top scorer."),
])
def test_code_takes_out_history_and_a_whole_spell_without_a_rewrite(says, ask, headline, say):  # noqa: F811
    assert says(headline)["card"]["say"] == say and repairs(ask) == 0


HOLDS = "{1.player} holds the record with {1.goals} goals"


@pytest.mark.parametrize("repair", ["", "{1.player} has 40 goals", "{1.nothing}", "{1.player} still holds the record"])
def test_a_right_answer_is_never_lost_over_that_word(says, ask, repair):  # noqa: F811
    assert says(HOLDS, repair)["card"]["say"] == "Since 2022/23, Ann Bee holds the record with 11 goals." and repairs(ask) == 1


def test_nor_when_the_rewrite_takes_too_long(says, monkeypatch):
    def late(*_, **__):
        raise OutOfTime("The AI call took over 9.0 seconds")
    monkeypatch.setattr(answer, "repaired_headline", late)
    assert says(HOLDS)["card"]["say"] == "Since 2022/23, Ann Bee holds the record with 11 goals."


def test_a_rewrite_of_a_wrong_sentence_is_kept_if_that_word_is_its_only_fault(says):
    assert says("{1.player} has 40 goals", HOLDS)["headline"] == "Since 2022/23, Ann Bee holds the record with 11 goals"


def test_a_wrong_sentence_is_still_refused(says):
    assert says("{1.player} holds the record with 40 goals", "{1.player} has 41 goals")["message"] == answer.COULDNT_VERIFY
