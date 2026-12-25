import json
from types import SimpleNamespace

import pytest

from app import answer, names
from tests import conftest
from tests.test_candidates import BLANK, ask, offered, play  # noqa: F401


def test_a_competition_is_never_taken_for_a_club(ask, conn):  # noqa: F811
    play(conn, 60, 2026, 25, ("n20", "La Liga Lions"), ("n21", "Premier United"), [("r20", "Serie Ann", "n20")])
    assert offered(ask("top scorers in la liga, serie a and the premier league", {"query": "none", "computed": [{"sql": "", "headline": ""}]} | dict.fromkeys(("player", "team", "opponent", "stat", "games", "competition", "limit")))) == []


NONE = {**BLANK, "query": "none", "computed": [{"sql": "", "headline": ""}]}


def told(ask, system):  # noqa: F811
    """The competitions the AI was sent with a question, or None if it wasn't asked."""
    return next((json.loads(sent).get("found", {}).get("competitions") for s, sent in ask.ai.sent if s == system), None)


@pytest.fixture
def lookalikes(ask, conn):  # noqa: F811
    """Players and a team whose names are like a competition's short name."""
    play(conn, 62, 2026, 27, ("n24", "Liga Lions"), ("n25", "Oldtown"), [
        ("r24", "David Preu", "n24"), ("r25", "Josh Prem", "n24"), ("r26", "Bundu Clark", "n24"), ("r27", "Tom Champ", "n24"), ("r28", "Ligi Serin", "n24"),
    ])


@pytest.mark.parametrize("typed, code", [
    ("the prem", "eng.1"), ("the PL", "eng.1"), ("the EPL", "eng.1"), ("the prem league", "eng.1"), ("the premeir leauge", "eng.1"),
    ("bundes", "ger.1"), ("the bundes liga", "ger.1"), ("the budnesliga", "ger.1"),
    ("the champs league", "uefa.champions"), ("the CL", "uefa.champions"), ("the UCL", "uefa.champions"), ("the Champion's League", "uefa.champions"), ("the chmapions league", "uefa.champions"),
    ("liga", "esp.1"), ("laliga", "esp.1"), ("la lgia", "esp.1"),
    ("seria a", "ita.1"), ("Série A", "ita.1"), ("ligue", "fra.1"), ("ligue one", "fra.1"), ("lige 1", "fra.1"),
])
def test_a_competition_by_its_short_or_misspelled_name(ask, lookalikes, typed, code):  # noqa: F811
    body = ask(f"most own goals in {typed} this season", NONE)
    assert "candidates" not in body and answer.NOBODY not in body["message"]
    assert list(told(ask, answer.PICK).values()) == [code]


def test_both_routes_are_sent_the_competitions_as_typed(ask, lookalikes):  # noqa: F811
    ask("most shots in the prem and seria a", {**NONE, "stat": "shots"})
    assert told(ask, answer.PICK) == told(ask, answer.COMPUTE) == {"prem": "eng.1", "seria a": "ita.1"}


@pytest.mark.usefixtures("read_by_ai")
@pytest.mark.parametrize("typed, name", [("Josh Prem", "Josh Prem"), ("liga lions", "Liga Lions")])
def test_a_full_name_that_holds_a_short_form_is_still_a_name(ask, lookalikes, typed, name):  # noqa: F811
    ask(f"{typed} goals this season", NONE)
    found = json.loads(ask.ai.sent[0][1])["found"]
    assert [*found["players"], *found["teams"]] == [name] and not found["competitions"]


@pytest.mark.usefixtures("read_by_ai")
def test_a_picked_player_wins_over_a_short_form(ask, conn):  # noqa: F811
    play(conn, 63, 2026, 28, ("n26", "Northtown"), ("n25", "Oldtown"), [("r29", "Prem", "n26")])
    ask("Prem goals", NONE, chosen={"Prem": "r29"})
    found = json.loads(ask.ai.sent[0][1])["found"]
    assert list(found["players"]) == ["Prem"] and not found["competitions"]


def test_a_competition_the_app_does_not_hold_is_declined(ask, lookalikes):  # noqa: F811
    for typed in ("the Europa League", "the World Cup", "Liga Portugal"):
        assert ask(f"top shots in {typed}", {**NONE, "stat": "shots"})["message"] == answer.OUTSIDE_DATA
        assert not told(ask, answer.PICK) and not told(ask, answer.COMPUTE)


@pytest.mark.parametrize("typed", [
    "Scottish Premier League", "Russian Premier League", "Welsh Premier League", "Saudi prem", "Austrian Bundesliga", "2. Bundesliga", "2nd Bundesliga", "Bundesliga 2", "la liga 2",
    "Women's Champions League", "AFC Champions League", "CAF Champions League", "African Champions League", "Brazilian Serie A", "Serie A women", "U21 Premier League", "ligue des champions",
])
def test_another_competition_with_the_same_name_is_not_tracked(ask, lookalikes, typed):  # noqa: F811
    body = ask(f"most own goals in the {typed} this season", NONE)
    assert "candidates" not in body and told(ask, answer.PICK) == {}


@pytest.mark.parametrize("typed, code", [
    ("German Bundesliga", "ger.1"), ("Italian Serie A", "ita.1"), ("English Premier League", "eng.1"), ("English prem", "eng.1"), ("Spanish La Liga", "esp.1"), ("French Ligue 1", "fra.1"),
    ("UEFA Champions League", "uefa.champions"), ("European Champions League", "uefa.champions"), ("Bundesliga 2 seasons ago", "ger.1"), ("Bundesliga 2024/25", "ger.1"),
    ("top 2 Premier League", "eng.1"), ("best Spanish Champions League", "uefa.champions"),
])
def test_a_competition_with_its_own_country_or_a_number_beside_it_is_tracked(ask, typed, code):  # noqa: F811
    ask(f"most own goals, {typed}", NONE)
    assert list(told(ask, answer.PICK).values()) == [code]


@pytest.mark.usefixtures("read_by_ai")
def test_a_player_named_like_a_country_is_still_found_beside_a_competition(ask, conn):  # noqa: F811
    play(conn, 64, 2026, 28, ("n27", "Westtown"), ("n25", "Oldtown"), [("r30", "Stephen Ireland", "n27")])
    ask("Stephen Ireland Premier League goals", NONE)
    found = json.loads(ask.ai.sent[0][1])["found"]
    assert list(found["players"]) == ["Stephen Ireland"] and list(found["competitions"].values()) == ["eng.1"]


@pytest.mark.parametrize("question", ["most goals in league 1 season", "who will lead the league", "best series a team had"])
def test_ordinary_words_are_no_misspelled_competition(ask, question):  # noqa: F811
    ask(question, NONE)
    assert told(ask, answer.PICK) == {}


@pytest.mark.parametrize("typed, word, off", [
    ("salha", "salah", 1), ("halland", "haaland", 1), ("vini", "vinicius", 1), ("cane", "kane", 1), ("totenhem", "tottenham", 2), ("son", "sun", None), ("messi", "mendy", None), ("haaland", "haaland", 0),
])
def test_how_far_off_a_word_is(typed, word, off):
    assert names.distance(typed, word) == off


def test_names_are_read_again_after_ten_minutes(ask, conn, monkeypatch):  # noqa: F811
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(names, "names_index", conftest.names_index)
    monkeypatch.setattr(names, "time", SimpleNamespace(monotonic=lambda: clock.now))
    ask("Haaland goals")
    play(conn, 61, 2026, 26, ("n22", "Newtown"), ("905", "Al Nassr"), [("r22", "Zed Newman", "n22")])
    clock.now += 599
    assert "Zed Newman" not in str(offered(ask("Haaland or Newman")))
    clock.now += 1
    assert ("Newman", ["Zed Newman"]) in offered(ask("Haaland or Newman"))


@pytest.fixture
def index(conn, monkeypatch):
    everyone = ["Mohamed Salah", "Alaa Smith", "Erling Haaland", "Vinicius Junior", "Harry Kane", "Sané", "Ane Hal", "Halan Aalborg", "Vi Li", "O Neil", "Tottenham Hotspur", "Hottenham"]
    monkeypatch.setattr(names.db, "names", lambda conn, everyone_=None, **_: [{"id": str(i), "name": n, "club": None if "Totten" in n else "Any"} for i, n in enumerate(everyone)])
    return names.Index(conn)


def test_a_misspelled_word_finds_everyone_it_could_mean(index):
    words = index.with_word.keys() | index.with_nickname_word.keys()
    letters = "ahkstz1"
    typed = set(words)
    for word in words:
        for i in range(len(word) + 1):
            typed |= {word[:i], word[:i] + word[i + 1:], word[:i] + word[i + 1:i + 2] + word[i:i + 1] + word[i + 2:]}
            typed |= {word[:i] + letter + word[j:] for letter in letters for j in (i, i + 1)}
    for word in typed - {""}:
        like = {}
        for table in (index.with_word, index.with_nickname_word):
            for other, rows in table.items():
                for i in rows if names.distance(word, other) is not None else ():
                    like[i] = min(names.distance(word, other), like.get(i, 9))
        assert index.near(word) == like, word


def test_a_word_said_again_is_not_compared_again(index, monkeypatch):
    compared, distance = [], names.distance
    monkeypatch.setattr(names, "distance", lambda typed, word: compared.append(typed) or distance(typed, word))
    index.near("halland")
    once = len(compared)
    assert index.near("halland") and len(compared) == once < len(index.with_word)


def test_endless_different_words_are_not_all_remembered(index):
    for i in range(1000):
        index.near(f"salah{i}")
    assert len(index.found_near) <= names.WORDS_REMEMBERED
