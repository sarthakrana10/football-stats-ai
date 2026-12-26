import copy
import json
import pathlib
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import answer, db, espn
from app.main import app, get_client, get_conn
from tests.stand_in import StandInAI, post_picking

CHAMPIONS = json.loads((pathlib.Path(__file__).parent / "fixtures" / "champions" / "401915285.json").read_text())


def record(team):
    return {"opponent": None, "query": "team_season_record", "team": team, "player": None, "stat": None, "games": None, "competition": None, "limit": None}


QUESTIONS = {
    "City record": record("Manchester City"),
    "City clean sheets": record("Manchester City"),
    "Arsenal record": record("Arsenal"),
    "Nobody record": record("Nobody FC"),
    "Barcelona record": record("Barcelona"),
}


def without_id(body):
    return {k: v for k, v in body.items() if k != "question_id"}


@pytest.fixture
def ask(conn, monkeypatch):
    conn.execute("savepoint test_season_record")
    monkeypatch.setattr(answer, "today", lambda: date(2026, 12, 12))
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_client] = lambda: StandInAI(lambda question: QUESTIONS[question])
    client = TestClient(app)
    yield lambda q: without_id(post_picking(client, {"question": q}).json())
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_season_record")


def champions(conn, home=2, away=1, shootout=None, id="401915285", year=2026):
    s = copy.deepcopy(CHAMPIONS)
    s["header"]["id"] = id
    s["header"]["season"]["year"] = year
    for c in s["header"]["competitions"][0]["competitors"]:
        home_side = c["homeAway"] == "home"
        c["score"] = str(home if home_side else away)
        if shootout:
            c["shootoutScore"] = shootout[0] if home_side else shootout[1]
    db.save_match(conn, *espn.parse_match(s))


def rows(body):
    return [
        (r["competition"], r["played"], r["won"], r["drawn"], r["lost"], r["goals for"], r["goals against"], r["clean sheets"])
        for r in body["proof"]
    ]


def test_record_is_split_by_competition(ask, conn):
    champions(conn)
    body = ask("City record")
    assert rows(body) == [
        ("Premier League", 5, 1, 4, 0, 9, 7, 1),
        ("Champions League", 1, 0, 0, 1, 1, 2, 0),
        ("All competitions", 6, 1, 4, 1, 10, 9, 1),
    ]
    assert body["headline"] == "Manchester City: 1 win, 4 draws and 1 loss, 10 goals for and 9 against, 1 clean sheet this season"
    assert body["season"] == "2026/27"
    assert body["summary"] == "Played in the Premier League and Champions League."
    assert body["source"] == "ESPN"


def test_proof_rows_link_to_the_team_results(ask, conn):
    champions(conn)
    urls = [r["url"] for r in ask("City record")["proof"]]
    assert len(set(urls)) == 3
    assert all(u.startswith("https://www.espn.com/soccer/team/results/_/id/") for u in urls)


def test_one_competition_has_no_total_row(ask):
    body = ask("Arsenal record")
    assert rows(body) == [("Premier League", 1, 0, 1, 0, 2, 2, 0)]
    assert body["headline"] == "Arsenal: 0 wins, 1 draw and 0 losses, 2 goals for and 2 against, 0 clean sheets this season"


def test_a_shootout_is_a_draw_whoever_wins_it(ask, conn):
    champions(conn, 1, 1, shootout=(3, 4))
    assert rows(ask("City record"))[1] == ("Champions League", 1, 0, 1, 0, 1, 1, 0)
    champions(conn, 1, 1, shootout=(5, 4))
    assert rows(ask("City record"))[1] == ("Champions League", 1, 0, 1, 0, 1, 1, 0)


def test_the_headline_and_card_count_a_shootout_as_a_draw(ask, conn):
    champions(conn, 1, 1, shootout=(3, 4))
    body = ask("City record")
    assert body["headline"] == "Manchester City: 1 win, 5 draws and 0 losses, 10 goals for and 8 against, 1 clean sheet this season"
    assert body["card"] == {
        "tab": "Manchester City, season", "chips": ["What about all five seasons?"], "number": 1, "unit": "win",
        "say": "Manchester City have 1 win, 5 draws and no losses this season.", "line": "10 goals for and 8 against, 1 clean sheet. League and Champions League games only.",
    }


def test_the_card_answers_a_clean_sheets_question_with_clean_sheets(ask):
    card = ask("City clean sheets")["card"]
    assert (card["number"], card["unit"]) == (1, "clean sheet")
    assert card["say"] == "Manchester City have kept 1 clean sheet this season."
    assert card["line"] == "1 win, 4 draws and no losses. League and Champions League games only."


def test_only_the_current_season_counts(ask, conn):
    champions(conn, 0, 0, id="900001", year=2025)
    body = ask("City record")
    assert [r[0] for r in rows(body)] == ["Premier League"]
    assert body["season"] == "2026/27"


def test_clean_sheet_is_a_match_without_a_goal_against(ask, conn):
    champions(conn, 0, 3)
    assert rows(ask("City record"))[1] == ("Champions League", 1, 1, 0, 0, 3, 0, 1)


def test_team_with_no_match_this_season(ask, conn):
    champions(conn, id="900001", year=2025)
    conn.execute("update matches set kickoff = kickoff - interval '1 year' where id = '900001'")
    body = ask("Barcelona record")
    assert "in the last five seasons" in body["headline"]
    assert "Barcelona haven't played in the competitions I cover this season." in body["card"]["line"]


def test_team_not_found(ask):
    assert ask("Nobody record") == {
        "message": answer.nobody("Nobody FC")
    }
