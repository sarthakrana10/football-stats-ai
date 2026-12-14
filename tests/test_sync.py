import copy
import json
import os
import pathlib
import uuid
from datetime import date

import pytest

from app import db, espn, sync

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
SCOREBOARD = f"{espn.BASE}/eng.1/scoreboard"
TODAY = date(2026, 12, 12)
MATCH_IDS = ["401878742", "401878753", "401879214", "401879218", "401879233"]
CHAMPIONS = f"{espn.BASE}/uefa.champions/scoreboard"
CHAMPIONS_MATCH = "401915285"
LATER = date(2027, 1, 15)


def load(path):
    return json.loads(path.read_text())


@pytest.fixture
def conn():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    conn = db.connect()
    schema = f"test_{uuid.uuid4().hex[:8]}"
    conn.execute(f"create schema {schema}")
    conn.execute(f"set local search_path to {schema}")
    db.create_tables(conn)
    yield conn
    conn.rollback()
    conn.close()


@pytest.fixture
def fake_espn(monkeypatch):
    responses = {
        SCOREBOARD: load(FIXTURES / "espn" / "season.json"),
        f"{SCOREBOARD}?dates=202611&limit=1000": load(FIXTURES / "espn" / "202611.json"),
        f"{SCOREBOARD}?dates=202612&limit=1000": load(FIXTURES / "espn" / "202612.json"),
    }
    for match_id in MATCH_IDS:
        responses[f"{espn.BASE}/eng.1/summary?event={match_id}"] = load(FIXTURES / f"{match_id}.json")
    responses[f"{CHAMPIONS}?dates=202612&limit=1000"] = load(FIXTURES / "champions" / "202612.json")
    responses[f"{espn.BASE}/uefa.champions/summary?event={CHAMPIONS_MATCH}"] = load(
        FIXTURES / "champions" / f"{CHAMPIONS_MATCH}.json"
    )
    responses[f"{espn.STANDINGS}/eng.1/standings"] = load(FIXTURES / "standings" / "eng.1.json")
    responses[f"{espn.STANDINGS}/uefa.champions/standings"] = load(FIXTURES / "standings" / "uefa.champions.json")
    requested = []

    def get(url):
        requested.append(url)
        if url not in responses and "/standings" in url:
            return {"season": {"year": 2026}, "children": []}
        if url not in responses and "/scoreboard" in url:
            return {"events": [], "leagues": [{"season": {"startDate": "2026-11-01T04:00Z"}}]}
        return copy.deepcopy(responses[url])

    monkeypatch.setattr(espn, "get", get)
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    get.responses = responses
    get.requested = requested
    return get


def run_sync(conn):
    sync.run(conn, "eng.1", TODAY)


def match_ids_of(conn, player_name):
    rows = conn.execute(
        "select a.match_id from appearances a join players p on p.id = a.player_id where p.name = %s",
        (player_name,),
    ).fetchall()
    return {r["match_id"] for r in rows}


def total_goals(conn, player_name, match_id):
    return conn.execute(
        """select (a.stats ->> 'totalGoals')::int as goals from appearances a
           join players p on p.id = a.player_id where p.name = %s and a.match_id = %s""",
        (player_name, match_id),
    ).fetchone()["goals"]


def test_sync_stores_only_completed_matches(conn, fake_espn):
    run_sync(conn)
    assert db.known_match_ids(conn) == set(MATCH_IDS)


def test_sync_copies_every_tracked_competition(conn, fake_espn):
    sync.run_all(conn, TODAY)
    assert db.known_match_ids(conn) == set(MATCH_IDS) | {CHAMPIONS_MATCH}
    assert match_ids_of(conn, "Erling Haaland") >= {"401879214", CHAMPIONS_MATCH}
    competitions = {r["competition"] for r in conn.execute("select competition from matches")}
    assert competitions == {"eng.1", "uefa.champions"}


def stored_table(conn, competition):
    row = conn.execute("select season, groups from standings where competition = %s", (competition,)).fetchone()
    return row["season"], [(g["name"], [r["team"] for r in g["rows"]]) for g in row["groups"]]


def test_sync_stores_the_standings_in_espns_order(conn, fake_espn):
    run_sync(conn)
    season, groups = stored_table(conn, "eng.1")
    assert season == 2026
    assert [name for name, _ in groups] == ["overall"]
    teams = [t["team"]["displayName"] for t in fake_espn.responses[f"{espn.STANDINGS}/eng.1/standings"]["children"][0]["standings"]["entries"]]
    assert groups[0][1] == teams


def test_sync_stores_the_champions_league_standings(conn, fake_espn):
    sync.run_all(conn, TODAY)
    assert len(stored_table(conn, "uefa.champions")[1][0][1]) == 36
    assert conn.execute("select count(*) as n from standings").fetchone()["n"] == 2


def test_sync_replaces_changed_standings(conn, fake_espn):
    run_sync(conn)
    entries = fake_espn.responses[f"{espn.STANDINGS}/eng.1/standings"]["children"][0]["standings"]["entries"]
    entries.reverse()
    sync.run(conn, "eng.1", TODAY)
    assert stored_table(conn, "eng.1")[1][0][1][0] == "Crystal Palace"
    assert conn.execute("select count(*) as n from standings").fetchone()["n"] == 1


def scoreboards(fake_espn):
    return [u for u in fake_espn.requested if "/scoreboard?dates=" in u]


def test_load_covers_the_five_seasons_in_resumable_chunks(conn, fake_espn):
    sync.load(conn, LATER, max_months=10)
    first = scoreboards(fake_espn)
    assert len(first) == 10
    fake_espn.requested.clear()
    sync.load(conn, LATER)
    second = scoreboards(fake_espn)
    finished = [u for u in first + second if "dates=202701" not in u]
    assert len(finished) == len(set(finished))
    assert {u.split("dates=")[1][:6] for u in first + second} == {
        f"{y}{m:02d}" for y, m in [(2022 + (7 + i) // 12, (7 + i) % 12 + 1) for i in range(54)]
    }
    assert db.known_match_ids(conn) == set(MATCH_IDS) | {CHAMPIONS_MATCH}


def test_load_run_again_requests_only_the_current_month(conn, fake_espn):
    sync.load(conn, LATER)
    fake_espn.requested.clear()
    sync.load(conn, LATER)
    assert {u.split("dates=")[1][:6] for u in scoreboards(fake_espn)} == {"202701"}


def test_unused_substitutes_get_no_appearance(conn, fake_espn):
    run_sync(conn)
    assert match_ids_of(conn, "Phil Foden") == {"401879233", "401878753", "401879214"}
    assert match_ids_of(conn, "Rúben Dias") == {"401879233", "401879214", "401878742"}


def test_own_goal_is_not_credited_and_penalty_is(conn, fake_espn):
    run_sync(conn)
    assert total_goals(conn, "Levi Colwill", "401878742") == 1
    assert total_goals(conn, "Erling Haaland", "401879214") == 1


def test_second_run_skips_stored_matches(conn, fake_espn):
    run_sync(conn)
    fake_espn.requested.clear()
    run_sync(conn)
    assert not [u for u in fake_espn.requested if "/summary" in u]
    assert db.known_match_ids(conn) == set(MATCH_IDS)


def test_month_with_1000_events_fails_the_sync(conn, fake_espn):
    month = fake_espn.responses[f"{SCOREBOARD}?dates=202611&limit=1000"]
    month["events"] = [{"id": str(i), "status": {"type": {"completed": False}}} for i in range(1000)]
    with pytest.raises(AssertionError):
        run_sync(conn)


def test_resaving_a_changed_match_replaces_its_rows(conn, fake_espn):
    run_sync(conn)
    changed = load(FIXTURES / "401879214.json")
    competitors = changed["header"]["competitions"][0]["competitors"]
    next(c for c in competitors if c["homeAway"] == "home")["score"] = "9"
    removed = changed["rosters"][0]["roster"].pop(0)
    before = conn.execute("select count(*) as n from appearances where match_id = '401879214'").fetchone()["n"]
    db.save_match(conn, *espn.parse_match(changed))
    after = conn.execute("select count(*) as n from appearances where match_id = '401879214'").fetchone()["n"]
    assert after == before - 1
    assert match_ids_of(conn, removed["athlete"]["displayName"]).isdisjoint({"401879214"})
    stored = conn.execute("select home_score from matches where id = '401879214'").fetchone()
    assert stored["home_score"] == 9


def test_rows_equal_the_live_tables(conn, fake_espn):
    run_sync(conn)
    queries = {
        "matches": "select * from {t}matches where id = any(%(ids)s) order by id",
        "appearances": """select match_id, player_id, team_id, started, stats from {t}appearances
                          where match_id = any(%(ids)s) order by match_id, player_id""",
        "teams": """select * from {t}teams where id in
                    (select home_team_id from {t}matches where id = any(%(ids)s)
                     union select away_team_id from {t}matches where id = any(%(ids)s)) order by id""",
        "players": """select * from {t}players where id in
                      (select player_id from {t}appearances where match_id = any(%(ids)s)) order by id""",
    }
    for name, query in queries.items():
        new = conn.execute(query.format(t=""), {"ids": MATCH_IDS}).fetchall()
        live = conn.execute(query.format(t="public."), {"ids": MATCH_IDS}).fetchall()
        assert new, name
        assert new == live, name
