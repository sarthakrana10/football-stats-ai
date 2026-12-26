import contextlib
import copy
import json
import os
import pathlib
import urllib.error
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import psycopg
import pytest

from app import db, espn, sync

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
SCOREBOARD = f"{espn.BASE}/eng.1/scoreboard"
TODAY = date(2026, 12, 12)
MATCH_IDS = ["401878742", "401878753", "401879214", "401879218", "401879233"]
CHAMPIONS = f"{espn.BASE}/uefa.champions/scoreboard"
CHAMPIONS_MATCH = "401915285"
LATER = date(2027, 1, 15)
NO_XG_MATCH = "401878753"


def detailed_url(competition, match_id, team_id, player_id):
    return (
        f"{espn.CORE}/{competition}/events/{match_id}/competitions/{match_id}"
        f"/competitors/{team_id}/roster/{player_id}/statistics/0"
    )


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
    for match_id in MATCH_IDS:
        source = "no-xg.json" if match_id == NO_XG_MATCH else f"{match_id}-253989.json"
        responses[detailed_url("eng.1", match_id, "382", "253989")] = load(FIXTURES / "detailed" / source)
    requested = []

    def get(url):
        requested.append(url)
        if url not in responses and "/roster/" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        if url not in responses and "/standings" in url:
            return {"season": {"year": 2026}, "children": []}
        if url not in responses and "/scoreboard" in url:
            return {"events": [], "leagues": [{"season": {"startDate": "2026-11-01T04:00Z"}}]}
        return copy.deepcopy(responses[url])

    monkeypatch.setattr(espn, "get", get)
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    monkeypatch.setattr(sync, "DETAILED_MATCHES_PER_RUN", 10)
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


def test_shootout_score_is_stored(conn, fake_espn):
    summary = fake_espn.responses[f"{espn.BASE}/uefa.champions/summary?event={CHAMPIONS_MATCH}"]
    for c in summary["header"]["competitions"][0]["competitors"]:
        c["score"] = "1"
        c["shootoutScore"] = 3 if c["homeAway"] == "home" else 4
    sync.run_all(conn, TODAY)
    stored = conn.execute(
        "select home_score, away_score, home_shootout, away_shootout from matches where id = %s", (CHAMPIONS_MATCH,)
    ).fetchone()
    assert stored == {"home_score": 1, "away_score": 1, "home_shootout": 3, "away_shootout": 4}
    plain = conn.execute("select home_shootout, away_shootout from matches where id = '401879214'").fetchone()
    assert plain == {"home_shootout": None, "away_shootout": None}


def test_stored_rows_equal_the_parsed_source(conn, fake_espn):
    run_sync(conn)
    for match_id in MATCH_IDS:
        match, teams, appearances = espn.parse_match(load(FIXTURES / f"{match_id}.json"))
        stored = conn.execute("select * from matches where id = %s", (match_id,)).fetchone()
        assert {k: stored[k] for k in match if k != "kickoff"} == {k: v for k, v in match.items() if k != "kickoff"}
        assert stored["kickoff"] == datetime.fromisoformat(match["kickoff"].replace("Z", "+00:00"))
        rows = conn.execute(
            "select player_id, team_id, started, stats from appearances where match_id = %s", (match_id,)
        ).fetchall()
        expected = [{k: a[k] for k in ("player_id", "team_id", "started", "stats")} for a in appearances]
        key = lambda r: r["player_id"]
        assert sorted(rows, key=key) == sorted(expected, key=key)
        names = {r["id"]: r["name"] for r in conn.execute("select * from teams")}
        assert all(names[t[0]] == t[1] for t in teams)


def corrected(fake_espn, match_id="401879214"):
    changed = load(FIXTURES / f"{match_id}.json")
    competitors = changed["header"]["competitions"][0]["competitors"]
    next(c for c in competitors if c["homeAway"] == "home")["score"] = "9"
    fake_espn.responses[f"{espn.BASE}/eng.1/summary?event={match_id}"] = changed


def home_score(conn, match_id):
    return conn.execute("select home_score from matches where id = %s", (match_id,)).fetchone()["home_score"]


def test_nightly_correction_overwrites_a_changed_recent_match(conn, fake_espn):
    run_sync(conn)
    original = home_score(conn, "401879214")
    corrected(fake_espn)
    run_sync(conn)
    assert home_score(conn, "401879214") == original
    sync.correct(conn, "eng.1", TODAY)
    assert home_score(conn, "401879214") == 9


def test_nightly_correction_leaves_older_matches_alone(conn, fake_espn):
    run_sync(conn)
    fake_espn.requested.clear()
    sync.correct(conn, "eng.1", TODAY)
    refetched = {u.split("event=")[1] for u in fake_espn.requested if "/summary" in u}
    kickoffs = {r["id"]: r["kickoff"].date() for r in conn.execute("select id, kickoff from matches")}
    assert refetched == {i for i, d in kickoffs.items() if d >= date(2026, 12, 5)}
    assert refetched != set(MATCH_IDS)


def test_hourly_sync_only_looks_at_recent_months(conn, fake_espn):
    run_sync(conn)
    assert {u.split("dates=")[1][:6] for u in scoreboards(fake_espn)} == {"202610", "202611", "202612"}
    assert not [u for u in fake_espn.requested if u == SCOREBOARD]


def test_one_failing_competition_does_not_stop_the_others(conn, fake_espn, monkeypatch):
    def failing(url):
        if "/ger.1/" in url:
            raise OSError("ESPN down")
        return fake_espn(url)

    monkeypatch.setattr(espn, "get", failing)
    with pytest.raises(RuntimeError, match="ger.1"):
        sync.run_all(conn, TODAY)
    assert db.known_match_ids(conn) == set(MATCH_IDS) | {CHAMPIONS_MATCH}
    assert db.data_as_of(conn) is None


def test_a_clean_run_records_when_the_sync_finished(conn, fake_espn):
    assert db.data_as_of(conn) is None
    sync.run_all(conn, TODAY)
    assert db.data_as_of(conn) is not None


def detailed_of(conn, match_id, player_id):
    row = conn.execute(
        "select stats from detailed_stats where match_id = %s and player_id = %s", (match_id, player_id)
    ).fetchone()
    return row and row["stats"]


def test_sync_stores_each_players_detailed_stats(conn, fake_espn):
    run_sync(conn)
    stats = detailed_of(conn, "401879233", "253989")
    assert stats["minutes"] == 90
    assert stats["expectedGoals"] == 1.001
    assert stats["shotAssists"] == 1
    assert "avgRatingFromUser" not in stats


def test_a_value_the_source_does_not_give_is_stored_as_missing_not_zero(conn, fake_espn):
    run_sync(conn)
    stats = detailed_of(conn, NO_XG_MATCH, "253989")
    assert stats["minutes"] == 90
    assert "expectedGoals" not in stats
    assert "expectedAssists" not in stats


def test_a_player_the_source_has_no_detailed_stats_for_is_stored_empty(conn, fake_espn):
    run_sync(conn)
    assert detailed_of(conn, "401879233", "250787") == {}


def test_detailed_stats_are_fetched_once_per_match(conn, fake_espn):
    run_sync(conn)
    fake_espn.requested.clear()
    run_sync(conn)
    assert not [u for u in fake_espn.requested if "/roster/" in u]


def test_matches_before_2026_27_get_no_detailed_stats(conn, fake_espn):
    run_sync(conn)
    conn.execute("delete from detailed_stats")
    conn.execute("update matches set season = 2025")
    fake_espn.requested.clear()
    run_sync(conn)
    assert not [u for u in fake_espn.requested if "/roster/" in u]
    assert conn.execute("select count(*) as n from detailed_stats").fetchone()["n"] == 0


def test_stored_matches_without_detailed_stats_are_filled_a_few_per_run_newest_first(conn, fake_espn, monkeypatch):
    run_sync(conn)
    conn.execute("delete from detailed_stats")
    monkeypatch.setattr(sync, "DETAILED_MATCHES_PER_RUN", 2)
    sync.run(conn, "eng.1", date(2027, 6, 1))
    filled = {r["match_id"] for r in conn.execute("select distinct match_id from detailed_stats")}
    assert filled == {"401878742", "401879214"}
    sync.run(conn, "eng.1", date(2027, 6, 1))
    assert conn.execute("select count(distinct match_id) as n from detailed_stats").fetchone()["n"] == 4


def test_a_failing_detailed_request_does_not_fail_the_sync(conn, fake_espn, monkeypatch):
    original = espn.get

    def failing(url):
        if "/roster/" in url:
            raise urllib.error.HTTPError(url, 500, "Server Error", {}, None)
        return original(url)

    monkeypatch.setattr(espn, "get", failing)
    run_sync(conn)
    assert db.known_match_ids(conn) == set(MATCH_IDS)
    assert conn.execute("select count(*) as n from detailed_stats").fetchone()["n"] == 0


def newest_match_id(conn):
    return conn.execute("select id from matches order by kickoff desc limit 1").fetchone()["id"]


def test_a_match_with_no_appearances_does_not_take_a_slot(conn, fake_espn, monkeypatch):
    run_sync(conn)
    conn.execute("delete from detailed_stats")
    match = {
        "id": "999", "competition": "eng.1", "season": 2026, "kickoff": "2026-12-13T15:00Z",
        "home_team_id": "382", "away_team_id": "359", "home_score": 0, "away_score": 0,
        "home_shootout": None, "away_shootout": None,
    }
    db.save_match(conn, match, [("382", "Manchester City"), ("359", "Arsenal")], [])
    monkeypatch.setattr(sync, "DETAILED_MATCHES_PER_RUN", 1)
    sync.run(conn, "eng.1", date(2027, 6, 1))
    filled = {r["match_id"] for r in conn.execute("select distinct match_id from detailed_stats")}
    assert len(filled) == 1 and "999" not in filled


def test_a_match_that_keeps_failing_does_not_block_the_ones_behind_it(conn, fake_espn, monkeypatch):
    run_sync(conn)
    conn.execute("delete from detailed_stats")
    stuck = newest_match_id(conn)
    original = espn.get

    def failing(url):
        if "/roster/" in url and f"/events/{stuck}/" in url:
            raise urllib.error.HTTPError(url, 500, "Server Error", {}, None)
        return original(url)

    monkeypatch.setattr(espn, "get", failing)
    monkeypatch.setattr(sync, "DETAILED_MATCHES_PER_RUN", 1)
    sync.run(conn, "eng.1", date(2027, 6, 1))
    filled = {r["match_id"] for r in conn.execute("select distinct match_id from detailed_stats")}
    assert len(filled) == 1 and stuck not in filled


def test_a_passing_sync_records_a_passed_run(conn, fake_espn):
    sync.job(conn, [], TODAY)
    [run] = conn.execute("select * from sync_runs order by started desc").fetchall()
    assert run["kind"] == "sync"
    assert run["passed"] is True
    assert run["message"] is None
    assert run["started"] <= run["finished"]


def test_a_failing_nightly_correction_records_a_failed_run_and_still_fails(conn, fake_espn, monkeypatch):
    def failing(url):
        if "/ger.1/" in url:
            raise OSError("ESPN down")
        return fake_espn(url)

    monkeypatch.setattr(espn, "get", failing)
    with pytest.raises(RuntimeError, match="ger.1"):
        sync.job(conn, ["correct"], TODAY)
    [run] = conn.execute("select * from sync_runs order by started desc").fetchall()
    assert run["kind"] == "correct"
    assert run["passed"] is False
    assert run["message"] == "Sync failed for ger.1"


def test_a_load_records_a_load_run(conn, fake_espn):
    sync.job(conn, ["load", "2"], LATER)
    assert [r["kind"] for r in conn.execute("select * from sync_runs order by started desc").fetchall()] == ["load"]


def test_runs_older_than_30_days_are_deleted(conn, fake_espn):
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    db.record_sync_run(conn, "sync", old, old)
    sync.job(conn, [], TODAY)
    assert [r["started"] > old for r in conn.execute("select * from sync_runs order by started desc").fetchall()] == [True]


def ask_logged(conn, days_ago, **fields):
    return db.save_question(conn, {
        "asked_at": datetime.now(timezone.utc) - timedelta(days=days_ago), "question": f"{days_ago} {fields}",
        "answer_status": "answered", "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "cost_usd": 0,
        "time_taken_ms": 0, "prompt_version": "v", "from_preview": False, "trace": {"calls": []}, **fields,
    })


def test_nightly_correction_deletes_old_questions_and_clears_old_traces(conn, fake_espn, monkeypatch):
    monkeypatch.setattr(sync, "reconcile_all", lambda conn: None)
    kept = ask_logged(conn, 29)
    cleared = ask_logged(conn, 31)
    flagged = ask_logged(conn, 31, flagged=True)
    judged = ask_logged(conn, 31, verdict="wrong")
    ask_logged(conn, 91)
    ask_logged(conn, 91, flagged=True)
    ask_logged(conn, 91, verdict="correct")
    sync.job(conn, ["correct"], TODAY)
    rows = {r["id"]: r["trace"] for r in conn.execute("select id, trace from questions")}
    assert rows == {kept: {"calls": []}, cleared: None, flagged: {"calls": []}, judged: {"calls": []}}


def test_hourly_sync_leaves_the_question_log_alone(conn, fake_espn):
    old = ask_logged(conn, 91)
    sync.job(conn, [], TODAY)
    assert [r["id"] for r in conn.execute("select id from questions")] == [old]


def test_nightly_correction_passes_when_yesterdays_spend_is_a_dollar_or_less(conn, fake_espn, monkeypatch):
    monkeypatch.setattr(sync, "reconcile_all", lambda conn: None)
    ask_logged(conn, 1, cost_usd=0.6)
    ask_logged(conn, 1, cost_usd=0.4)
    ask_logged(conn, 0, cost_usd=5)
    ask_logged(conn, 2, cost_usd=5)
    sync.job(conn, ["correct"], TODAY)
    [run] = conn.execute("select * from sync_runs").fetchall()
    assert run["passed"] is True


def test_nightly_correction_fails_with_the_amount_after_the_rest_of_its_work(conn, fake_espn, monkeypatch):
    reconciled = []
    monkeypatch.setattr(sync, "reconcile_all", reconciled.append)
    ask_logged(conn, 1, cost_usd=0.9)
    ask_logged(conn, 1, cost_usd=0.5)
    old = ask_logged(conn, 91)
    with pytest.raises(RuntimeError, match=r"^Spend yesterday: \$1\.40$"):
        sync.job(conn, ["correct"], TODAY)
    assert reconciled == [conn]
    assert old not in [r["id"] for r in conn.execute("select id from questions")]
    [run] = conn.execute("select * from sync_runs").fetchall()
    assert run["passed"] is False and run["message"] == "Spend yesterday: $1.40"


def test_spend_is_reported_even_when_reconciliation_fails(conn, fake_espn, monkeypatch):
    def differences(conn):
        raise RuntimeError("Reconciliation found differences:\neng.1: Arsenal 30 v 31")
    monkeypatch.setattr(sync, "reconcile_all", differences)
    ask_logged(conn, 1, cost_usd=1.4)
    with pytest.raises(RuntimeError, match=r"Arsenal 30 v 31\nSpend yesterday: \$1\.40$"):
        sync.job(conn, ["correct"], TODAY)


def test_preview_questions_do_not_count_towards_spend(conn, fake_espn, monkeypatch):
    monkeypatch.setattr(sync, "reconcile_all", lambda conn: None)
    ask_logged(conn, 1, cost_usd=0.9)
    ask_logged(conn, 1, cost_usd=5, from_preview=True)
    sync.job(conn, ["correct"], TODAY)


def season_goals(conn, player_name):
    row = conn.execute("select goals from player_seasons_ai where player = %s", (player_name,)).fetchone()
    return row and row["goals"]


def test_a_sync_refreshes_the_ai_season_totals(conn, fake_espn):
    assert season_goals(conn, "Erling Haaland") is None
    sync.run_all(conn, TODAY)
    assert season_goals(conn, "Erling Haaland") == 4


def test_a_load_refreshes_the_ai_season_totals(conn, fake_espn):
    sync.job(conn, ["load"], TODAY)
    assert season_goals(conn, "Erling Haaland") == 4


def test_a_sync_with_a_failed_competition_still_refreshes_the_ai_season_totals(conn, fake_espn, monkeypatch):
    monkeypatch.setattr(espn, "get", lambda url: (_ for _ in ()).throw(OSError("ESPN down")) if "/ger.1/" in url else fake_espn(url))
    with pytest.raises(RuntimeError, match="ger.1"):
        sync.run_all(conn, TODAY)
    assert season_goals(conn, "Erling Haaland") == 4


def match_goals(conn):
    return conn.execute("select sum(goals) as goals from player_matches_ai where player = 'Erling Haaland' and competition = 'eng.1'").fetchone()["goals"]


def test_a_sync_refreshes_the_stored_match_table(conn, fake_espn):
    sync.run_all(conn, TODAY)
    assert match_goals(conn) == 4
    conn.execute("update appearances set stats = jsonb_set(stats, '{totalGoals}', '0') where player_id = '253989'")
    assert match_goals(conn) == 4
    sync.run_all(conn, TODAY)
    assert (match_goals(conn), season_goals(conn, "Erling Haaland")) == (0, 0)


def test_a_failed_refresh_keeps_the_old_rows_and_records_a_failed_run(conn, fake_espn):
    sync.job(conn, [], TODAY)
    synced = conn.execute("select * from sync_state").fetchall()
    conn.execute("update appearances set stats = jsonb_set(stats, '{totalGoals}', '0') where player_id = '253989'")
    conn.execute("drop index player_seasons_ai_key")  # the season table can no longer be refreshed, after the match table was
    with pytest.raises(psycopg.Error):
        sync.job(conn, [], TODAY)
    assert (match_goals(conn), season_goals(conn, "Erling Haaland")) == (4, 4)
    run = conn.execute("select * from sync_runs order by finished desc limit 1").fetchone()
    assert not run["passed"] and "player_seasons_ai" in run["message"]
    assert conn.execute("select * from sync_state").fetchall() == synced


@pytest.fixture
def quiet(conn, fake_espn):
    """A database where the last runs have saved everything ESPN has. The season table can't be refreshed any more, so a run that tries to fails."""
    for _ in range(3):
        sync.run_all(conn, TODAY)
    conn.execute("drop index player_seasons_ai_key")
    return conn


def test_an_hour_with_nothing_new_does_not_refresh_the_stored_tables(quiet):
    sync.run_all(quiet, TODAY)
    sync.run_all(quiet, TODAY)


def test_the_nightly_run_and_a_load_always_refresh(quiet, monkeypatch):
    monkeypatch.setattr(sync, "correct", sync.run)  # nothing is saved again, so only the kind of run differs
    for args in (["correct"], ["load"]):
        with pytest.raises(psycopg.Error, match="player_seasons_ai"):
            sync.job(quiet, args, TODAY)


@pytest.mark.parametrize("edit", [
    "update players set name = 'E. Haaland' where id = '253989'",
    "update teams set name = 'City' where id = '382'",
    "update matches set home_score = home_score + 1 where id = '401878742'",
    "update appearances set started = not started where player_id = '253989' and match_id = '401878742'",
    "update detailed_stats set stats = jsonb_set(stats, '{touches}', '999') where player_id = '253989' and match_id = '401878742'",
    "delete from appearances where player_id = '253989'",
])
def test_an_hourly_sync_picks_up_rows_edited_by_hand(conn, fake_espn, edit):
    def stored():
        return conn.execute("select * from player_matches_ai order by match_id, player_id").fetchall()
    for _ in range(3):
        sync.run_all(conn, TODAY)
    before = stored()
    assert conn.execute(edit).rowcount
    sync.run_all(conn, TODAY)
    after = stored()
    assert after != before
    db.refresh_ai_views(conn)
    assert after == stored()


def test_a_run_that_died_after_saving_a_match_is_made_up_for_by_the_next(conn, fake_espn, monkeypatch):
    db.refresh_ai_views(conn)  # up to date with an empty database
    assert season_goals(conn, "Erling Haaland") is None
    saved = []

    def dies(url):
        if "/summary" in url:
            if len(saved) == 4:
                raise KeyboardInterrupt
            saved.append(url)
        return fake_espn(url)

    monkeypatch.setattr(espn, "get", dies)
    with pytest.raises(KeyboardInterrupt):
        sync.run_all(conn, TODAY)
    assert conn.execute("select count(*) from matches").fetchone()["count"] == 4
    assert season_goals(conn, "Erling Haaland") is None

    def nothing_new(url):
        return {"events": [], "leagues": [{"season": {"startDate": "2026-11-01T04:00Z"}}]} if "/scoreboard" in url else fake_espn(url)

    monkeypatch.setattr(espn, "get", nothing_new)
    monkeypatch.setattr(sync, "fill_detailed", lambda conn, competition: None)  # the next run writes nothing itself
    sync.run_all(conn, TODAY)
    assert conn.execute("select count(distinct match_id) from player_matches_ai").fetchone()["count"] == 4
    assert season_goals(conn, "Erling Haaland") > 0


FINAL = "401862897"  # PSG won it 4-3 on penalties. CHAMPIONS_MATCH had none.


@pytest.fixture
def spring(conn, fake_espn):
    """The 2026 final and a match moved to that spring as the app first saved them, without a shootout score, beside matches the job leaves alone."""
    def stored(match_id, **changes):
        match, teams, appearances = espn.parse_match(load(FIXTURES / "champions" / f"{match_id}.json"))
        db.save_match(conn, {**match, "home_shootout": None, "away_shootout": None, **changes}, teams, appearances)

    stored(FINAL)
    stored(CHAMPIONS_MATCH, kickoff="2026-04-28T19:00Z")
    for match_id in (FINAL, CHAMPIONS_MATCH):
        fake_espn.responses[f"{espn.BASE}/uefa.champions/summary?event={match_id}"] = load(FIXTURES / "champions" / f"{match_id}.json")
    stored(FINAL, id="league", competition="eng.1")
    stored(FINAL, id="january", kickoff="2026-01-31T20:00Z")
    stored(FINAL, id="july", kickoff="2026-07-01T00:00Z")
    stored(FINAL, id="not covered", season=2021, kickoff="2022-05-28T19:00Z")
    return conn


def everything(conn):
    return [conn.execute(f"select * from {table} order by 1, 2").fetchall() for table in ("matches", "teams", "players", "appearances", "sync_runs")]


def shootout_scores(conn):
    return {r["id"]: (r["home_shootout"], r["away_shootout"])
            for r in conn.execute("select * from matches where home_shootout is not null or away_shootout is not null")}


def test_the_shootout_job_fetches_only_spring_champions_league_matches_and_saves_their_shootouts(spring, fake_espn, monkeypatch, capsys):
    waits = []
    monkeypatch.setattr(sync.time, "sleep", waits.append)
    sync.job(spring, ["shootouts"], TODAY)
    assert fake_espn.requested == [f"{espn.BASE}/uefa.champions/summary?event={m}" for m in (CHAMPIONS_MATCH, FINAL)]
    assert waits == [1, 1]
    assert shootout_scores(spring) == {FINAL: (4, 3)}
    assert "Fetched 2 of 2 matches, 1 with a shootout score" in capsys.readouterr().out
    assert db.last_sync_runs(spring)["shootouts"]["passed"] is True


def test_the_shootout_job_run_twice_gives_the_same_data(spring):
    before = everything(spring)
    sync.job(spring, ["shootouts"], TODAY)
    once = everything(spring)
    sync.job(spring, ["shootouts"], TODAY)
    assert everything(spring)[:4] == once[:4]
    assert once[1:4] == before[1:4]


def test_one_failed_match_does_not_stop_the_shootout_job(spring, fake_espn, monkeypatch, capsys):
    def failing(url):
        if CHAMPIONS_MATCH in url:
            raise OSError("ESPN down")
        return fake_espn(url)

    monkeypatch.setattr(espn, "get", failing)
    with pytest.raises(RuntimeError, match=CHAMPIONS_MATCH):
        sync.job(spring, ["shootouts"], TODAY)
    assert shootout_scores(spring) == {FINAL: (4, 3)}
    assert "Fetched 1 of 2 matches, 1 with a shootout score" in capsys.readouterr().out


def test_the_shootout_job_can_print_its_matches_without_fetching_or_saving(spring, fake_espn, capsys):
    before = everything(spring)
    spring.execute("set local transaction_read_only = on")
    sync.job(spring, ["shootouts", "print"], TODAY)
    assert everything(spring) == before
    assert fake_espn.requested == []
    out = capsys.readouterr().out
    assert f"2026-05-30 {FINAL} Paris Saint-Germain 1-1 Arsenal" in out
    assert "2 matches to fetch" in out


@pytest.mark.parametrize("args", [["shootouts", "prnt"], ["shootouts", "--print"], ["shootouts", "print", "x"], ["lod"], ["load", "x"], ["export"], ["correct", "x"]])
def test_a_job_that_does_not_exist_fails_before_it_reaches_the_database(monkeypatch, args):
    monkeypatch.setattr(db, "connect", lambda: pytest.fail("reached the database"))
    monkeypatch.setattr(sync.sys, "argv", ["sync", *args])
    with pytest.raises(SystemExit, match=f"No such job: {' '.join(args)}"):
        sync.main()


@pytest.mark.parametrize("args", [[], ["correct"], ["load"], ["load", "3"], ["export", "export"], ["shootouts"], ["shootouts", "print"]])
def test_the_jobs_the_workflows_start_are_run(conn, monkeypatch, args):
    ran = []
    monkeypatch.setattr(db, "connect", lambda: contextlib.nullcontext(SimpleNamespace()))
    monkeypatch.setattr(db, "create_tables", lambda _: None)
    monkeypatch.setattr(sync, "job", lambda _, given, today: ran.append(given))
    monkeypatch.setattr(sync.sys, "argv", ["sync", *args])
    sync.main()
    assert ran == [args]
