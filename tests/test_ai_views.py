import json
import os
import pathlib
import uuid

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app import ai_db, db, espn, preview_db

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
HAALAND = "253989"
FODEN = "250787"


@pytest.fixture(scope="module")
def schema():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    if conninfo_to_dict(os.environ["DATABASE_URL"]).get("host") not in ("localhost", "127.0.0.1"):
        pytest.skip("AI role tests change a cluster-wide role, so they run only against a local database")
    name = f"test_ai_{uuid.uuid4().hex[:8]}"
    with db.connect() as conn:
        conn.execute(f"create schema {name}")
        conn.execute(f"set search_path to {name}")
        db.create_tables(conn)
        for f in FIXTURES.glob("*.json"):
            db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
        for match_id in ["401878742", "401878753", "401879214", "401879218", "401879233"]:
            source = "no-xg.json" if match_id == "401878753" else f"{match_id}-253989.json"
            stats = espn.parse_detailed(json.loads((FIXTURES / "detailed" / source).read_text()))
            db.save_detailed(conn, match_id, {HAALAND: stats})
        add_boundary_players(conn)
        db.refresh_ai_views(conn)
        conn.commit()
        ai_db.create_role(conn, "test")
        ai_db.grant_views(conn, name)
        conn.commit()
    yield name
    with db.connect() as conn:
        conn.execute(f"drop schema {name} cascade")
        conn.commit()


@pytest.fixture
def old_database(schema):
    """A database from before the match table was stored: a plain match view, with both roles already let in."""
    name = f"test_ai_{uuid.uuid4().hex[:8]}"
    with db.connect() as conn:
        db.create_login_role(conn, preview_db.ROLE, "test")
        conn.execute(f"create schema {name}")
        conn.execute(f"set search_path to {name}")
        db.create_tables(conn)
        matches, seasons = (conn.execute("select pg_get_viewdef(%s::regclass) as sql", (v,)).fetchone()["sql"] for v in ai_db.VIEWS)
        conn.execute("drop materialized view player_seasons_ai, player_matches_ai")
        conn.execute(f"create view player_matches_ai as {matches}")
        conn.execute(f"create materialized view player_seasons_ai as {seasons}")
        conn.execute("create unique index player_seasons_ai_key on player_seasons_ai (player_id, competition, season)")
        ai_db.grant_views(conn, name)
        preview_db.grant(conn, name)
        for f in FIXTURES.glob("*.json"):
            db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
        conn.commit()
        conn.autocommit = True  # as the sync connects
        yield conn, name
        conn.execute(f"drop schema {name} cascade")


def add_boundary_players(conn):
    conn.execute("insert into teams values ('t1', 'Team One'), ('t2', 'Team Two')")
    conn.execute("insert into players values ('under', 'Under Cutoff'), ('at', 'At Cutoff')")
    conn.execute(
        """insert into matches select 'b' || i, 'test.1', 2026, now(), 't1', 't2', 0, 0
           from generate_series(1, 1000) i"""
    )
    conn.execute(
        """insert into appearances values ('b1', 'under', 't1', true, '{"totalGoals": 0}'),
                                          ('b1', 'at', 't1', true, '{"totalGoals": 0}')"""
    )
    db.save_detailed(conn, "b1", {
        "under": {"minutes": 29999, "totalShots": 394, "shotsOnTarget": 110},
        "at": {"minutes": 30000, "totalShots": 395, "shotsOnTarget": 111},
    })


@pytest.fixture
def ai(schema):
    url = make_conninfo(os.environ["DATABASE_URL"], user=ai_db.ROLE, password="test")
    with psycopg.connect(url, row_factory=dict_row) as conn:
        yield conn


def run(ai, schema, sql, **kwargs):
    return ai_db.run(ai, sql, schema=schema, **kwargs)


def season(ai, schema, player):
    return run(ai, schema, f"select * from player_seasons_ai where player_id = '{player}'")[0]


def test_season_view_gives_totals_and_per_90(ai, schema):
    row = season(ai, schema, HAALAND)
    assert row["player"] == "Erling Haaland"
    assert row["team"] == "Manchester City"
    assert (row["competition"], row["season"]) == ("eng.1", 2026)
    assert (row["apps"], row["team_matches"], row["minutes"]) == (5, 5, 450)
    assert row["goals"] == 4
    assert float(row["goals_per90"]) == pytest.approx(0.8)


def test_rates_use_only_games_where_both_numbers_are_known(ai, schema):
    row = season(ai, schema, HAALAND)
    assert (row["detailed_apps"], float(row["xg"])) == (5, pytest.approx(4.388))
    assert float(row["xg_per90"]) == pytest.approx(4.388 * 90 / 360)
    assert (row["shots"], row["shots_on_target"]) == (12, 6)
    assert float(row["goals_per_shot"]) == pytest.approx(4 / 12)
    assert float(row["shots_on_target_pct"]) == pytest.approx(50)


def test_match_view_has_one_row_per_player_per_match(ai, schema):
    rows = run(ai, schema, f"select * from player_matches_ai where player_id = '{HAALAND}' order by match_date")
    assert [r["match_id"] for r in rows] == ["401879233", "401878753", "401879218", "401879214", "401878742"]
    no_xg = rows[1]
    assert (no_xg["opponent"], no_xg["at_home"], no_xg["minutes"], no_xg["goals"]) == ("Arsenal", False, 90, 1)
    assert no_xg["xg"] is None


def test_na_detailed_stats_stay_null(ai, schema):
    row = season(ai, schema, FODEN)
    assert (row["apps"], row["goals"]) == (3, 0)
    assert row["detailed_apps"] == 0
    for column in ["minutes", "xg", "shots", "goals_per90", "goals_per_shot", "pass_completion_pct",
                   "qualified_minutes", "qualified_shots", "qualified_shots_on_target"]:
        assert row[column] is None, column


def test_qualified_flags_follow_fbref_cutoffs_at_the_boundary(ai, schema):
    under, at = season(ai, schema, "under"), season(ai, schema, "at")
    assert under["team_matches"] == at["team_matches"] == 1000
    flags = ["qualified_minutes", "qualified_shots", "qualified_shots_on_target"]
    assert [under[f] for f in flags] == [False, False, False]
    assert [at[f] for f in flags] == [True, True, True]


def test_views_keep_every_player(ai, schema):
    assert run(ai, schema, "select count(*) as n from player_seasons_ai")[0]["n"] == 2 + len(
        run(ai, schema, "select distinct player_id from player_matches_ai where competition = 'eng.1'"))


def test_ai_role_cannot_read_base_tables(ai, schema):
    for table in ["matches", "appearances", "detailed_stats", "players", "asks"]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            run(ai, schema, f"select * from {table}")


@pytest.mark.parametrize("statement", [
    "insert into matches (id) values ('x')",
    "update appearances set started = false",
    "delete from players",
    "insert into player_matches_ai (player_id) values ('x')",
    "create table sneaky (id int)",
    "create table public.sneaky (id int)",
])
def test_ai_role_cannot_write_or_create(ai, schema, statement):
    with pytest.raises(psycopg.errors.SyntaxError):
        run(ai, schema, statement)
    with ai.transaction():
        ai.execute("set transaction read write")
        ai.execute(f"set local search_path to {schema}")
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.ObjectNotInPrerequisiteState)):
            ai.execute(statement)


def test_ai_role_is_read_only_by_default(ai):
    assert ai.execute("show default_transaction_read_only").fetchone()["default_transaction_read_only"] == "on"
    assert ai.execute("show statement_timeout").fetchone()["statement_timeout"] == "10s"


def test_slow_query_is_stopped_by_the_time_limit(ai, schema):
    with pytest.raises(psycopg.errors.QueryCanceled):
        run(ai, schema, "select pg_sleep(2)", timeout_ms=100)
    assert run(ai, schema, "select 1 as ok") == [{"ok": 1}]


@pytest.mark.parametrize("statement", [
    "select 1; set statement_timeout = 0",
    "commit; set statement_timeout = 0; select pg_sleep(1)",
    "set statement_timeout = 0",
])
def test_ai_query_cannot_escape_its_limits(ai, schema, statement):
    with pytest.raises(psycopg.errors.SyntaxError):
        run(ai, schema, statement)
    with pytest.raises(psycopg.errors.QueryCanceled):
        run(ai, schema, "select pg_sleep(2)", timeout_ms=100)


def test_ai_query_may_use_percent_signs_and_a_trailing_semicolon(ai, schema):
    assert run(ai, schema, "select 'a%b' as text, 7 % 3 as rest;") == [{"text": "a%b", "rest": 1}]


def test_results_are_capped_by_the_row_limit(ai, schema):
    assert len(run(ai, schema, "select * from player_matches_ai", row_limit=3)) == 3


def stored(conn):
    return conn.execute("""select c.relname as name, c.oid from pg_class c join pg_namespace n on n.oid = c.relnamespace
                           where n.nspname = current_schema() and (c.relkind = 'm' or c.relname like 'player_%_ai%') order by 1""").fetchall()


def test_an_old_database_changes_over_to_the_stored_match_table(old_database, ai):
    conn, name = old_database
    before = run(ai, name, "select * from player_matches_ai order by match_id, player_id")
    ai.commit()
    assert len(before) > 100

    db.create_tables(conn)

    assert conn.execute("select relkind from pg_class where oid = 'player_matches_ai'::regclass").fetchone()["relkind"] == "m"
    assert run(ai, name, "select * from player_matches_ai order by match_id, player_id") == before
    assert run(ai, name, "select sum(apps) as n from player_seasons_ai")[0]["n"] == len(before)
    ai.commit()
    assert conn.execute("select has_table_privilege(%s, 'player_seasons_ai', 'select') as ok", (preview_db.ROLE,)).fetchone()["ok"]
    assert not conn.execute("select has_table_privilege(%s, 'player_matches_ai', 'select') as ok", (preview_db.ROLE,)).fetchone()["ok"]

    built = stored(conn)
    assert {"player_matches_ai_key", "player_matches_ai_season_idx", "player_seasons_ai_key"} <= {r["name"] for r in built}
    db.create_tables(conn)
    assert stored(conn) == built, "a later sync built the tables again"
    db.refresh_ai_views(conn)


@pytest.mark.parametrize("missing", ["materialized view player_seasons_ai", "index player_matches_ai_key", "index player_matches_ai_season_idx"])
def test_a_missing_table_or_index_is_built_again(old_database, missing):
    conn, _ = old_database
    db.create_tables(conn)
    names = [r["name"] for r in stored(conn)]
    conn.execute(f"drop {missing}")
    db.create_tables(conn)
    assert [r["name"] for r in stored(conn)] == names
    db.refresh_ai_views(conn)


def test_a_changeover_that_fails_leaves_the_old_views_readable(old_database, ai):
    conn, name = old_database
    conn.execute("create view in_the_way as select * from player_seasons_ai")
    before = stored(conn)
    with pytest.raises(psycopg.errors.DependentObjectsStillExist):
        db.create_tables(conn)
    assert stored(conn) == before
    assert run(ai, name, "select count(*) as n from player_matches_ai")[0]["n"] > 100


def test_readers_are_not_blocked_while_the_tables_are_refreshed(old_database, ai):
    conn, name = old_database
    db.create_tables(conn)
    with conn.transaction():
        conn.execute("delete from appearances")
        db.refresh_ai_views(conn)
        for view in ai_db.VIEWS:
            assert run(ai, name, f"select count(*) as n from {view}", timeout_ms=2000)[0]["n"] > 0
        ai.commit()
    assert [run(ai, name, f"select count(*) as n from {view}")[0]["n"] for view in ai_db.VIEWS] == [0, 0]


EVERY_MATCH = {"seasons": None, "competitions": None, "at_home": None, "against": None}


def add_a_transfer(conn):
    """Mover scored for two teams in two seasons, "At Cutoff" ties with him, and "Under Cutoff" has no goals recorded at all."""
    conn.execute("insert into players values ('mover', 'Mover')")
    conn.execute("insert into matches values ('old', 'test.1', 2025, '2025-09-01', 't1', 't2', 2, 0), ('cup', 'test.2', 2026, '2026-09-01', 't1', 't2', 0, 3)")
    conn.execute("""insert into appearances values ('old', 'mover', 't1', true, '{"totalGoals": 2, "goalAssists": 1}'), ('cup', 'mover', 't2', true, '{"totalGoals": 3}'),
                                                   ('b2', 'at', 't1', true, '{"totalGoals": 5}'), ('b2', 'under', 't1', true, '{}')""")


@pytest.fixture
def transfer(schema):
    with db.connect() as conn:
        conn.execute(f"set search_path to {schema}")
        conn.execute("delete from appearances where match_id not like 'b%'")
        add_a_transfer(conn)
        db.refresh_ai_views(conn)
        yield lambda key="goals", n=10, team=None, **only: [(r["name"], r["total"]) for r in db.top_players(conn, key, n, team, {**EVERY_MATCH, **only})], conn
        conn.rollback()


def test_top_players_are_added_up_over_clubs_seasons_and_competitions(transfer):
    top, _ = transfer
    assert top() == top(n=1) == [("At Cutoff", 5), ("Mover", 5)]
    assert top(seasons=[2026]) == [("At Cutoff", 5), ("Mover", 3)]
    assert top(competitions=["test.1"]) == [("At Cutoff", 5), ("Mover", 2)]
    assert top("assists") == [("Mover", 1)]
    assert top("goals_and_assists") == [("Mover", 6), ("At Cutoff", 5)]
    assert top(seasons=[2024]) == []


def test_top_players_of_one_team_or_venue_or_against_one_team(transfer):
    top, _ = transfer
    assert top(team="t2") == [("Mover", 3)]
    assert top(at_home=False) == [("Mover", 3)]
    assert top(against="t1") == [("Mover", 3)]


def save_a_goal(conn):
    match = {"id": "new", "competition": "test.1", "season": 2027, "kickoff": "2027-08-20", "home_team_id": "t1", "away_team_id": "t2", "home_score": 1, "away_score": 0, "home_shootout": None, "away_shootout": None}
    db.save_match(conn, match, [("t1", "Team One"), ("t2", "Team Two")], [{"player_id": "mover", "player_name": "Mover", "team_id": "t1", "started": True, "stats": {"totalGoals": 1}}])


def test_top_players_count_a_match_as_soon_as_it_is_saved(transfer):
    top, conn = transfer
    save_a_goal(conn)
    assert top() == [("Mover", 6), ("At Cutoff", 5)]
    assert top(seasons=[2027]) == [("Mover", 1)]
    db.refresh_ai_views(conn)
    assert top() == [("Mover", 6), ("At Cutoff", 5)]


def test_top_players_come_from_the_stored_table_again_after_a_refresh(transfer):
    top, conn = transfer
    save_a_goal(conn)
    db.refresh_ai_views(conn)
    conn.execute("delete from appearances")
    assert top() == [("Mover", 6), ("At Cutoff", 5)]


def test_top_players_with_the_same_name_and_total_keep_one_order(transfer):
    top, conn = transfer
    conn.execute("insert into players select 'twin' || i, 'Twin' from generate_series(1, 9) i")
    conn.execute("""insert into appearances select 'b4', 'twin' || i, 't1', true, '{"totalGoals": 9}' from generate_series(9, 1, -1) i""")
    db.refresh_ai_views(conn)
    for team in (None, "t1"):
        assert [r["player_id"] for r in db.top_players(conn, "goals", 1, team, EVERY_MATCH)] == [f"twin{i}" for i in range(1, 10)]
