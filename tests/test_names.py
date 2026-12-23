from types import SimpleNamespace

import pytest

from app import names
from tests import conftest
from tests.test_candidates import ask, offered, play  # noqa: F401


def test_a_competition_is_never_taken_for_a_club(ask, conn):  # noqa: F811
    play(conn, 60, 2026, 25, ("n20", "La Liga Lions"), ("n21", "Premier United"), [("r20", "Serie Ann", "n20")])
    assert offered(ask("top scorers in la liga, serie a and the premier league", {"query": "none", "computed": [{"sql": "", "headline": ""}]} | dict.fromkeys(("player", "team", "opponent", "stat", "games", "competition", "limit")))) == []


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
