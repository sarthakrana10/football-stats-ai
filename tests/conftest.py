import json
import os
import pathlib
import uuid

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app import ai_db, db, espn, names, plain

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def is_local(url):
    return conninfo_to_dict(url).get("host") in ("localhost", "127.0.0.1")


def pytest_xdist_auto_num_workers(config):
    """A process for each core, but only one when files are named or the database isn't a local one."""
    if any(".py" in arg for arg in config.args) or not is_local(os.environ.get("DATABASE_URL", "")):
        return 0
    return os.cpu_count()


def use_own_database(url, worker):
    """Counting a question locks the whole database until the test file is done, so each process gets a database of its own."""
    shared = psycopg.connect(url, autocommit=True)

    def one_at_a_time(change):
        """Roles belong to the whole server, and Postgres fails when two processes change one at once."""
        def changed(*args):
            shared.execute("select pg_advisory_lock(hashtext('test setup'))")
            try:
                return change(*args)
            finally:
                shared.execute("select pg_advisory_unlock(hashtext('test setup'))")
        return changed

    def create(name):
        if not shared.execute("select 1 from pg_database where datname = %s", (name,)).fetchone():
            shared.execute(psycopg.sql.SQL("create database {}").format(psycopg.sql.Identifier(name)))

    name = f"{shared.info.dbname}_{worker}"
    one_at_a_time(create)(name)
    os.environ["DATABASE_URL"] = make_conninfo(url, dbname=name)
    db.create_login_role = one_at_a_time(db.create_login_role)
    ai_db.create_role = one_at_a_time(ai_db.create_role)


def pytest_configure():
    if os.environ.get("PYTEST_XDIST_WORKER") and is_local(os.environ.get("DATABASE_URL", "")):
        use_own_database(os.environ["DATABASE_URL"], os.environ["PYTEST_XDIST_WORKER"])


@pytest.fixture(scope="module")
def conn():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    conn = db.connect()
    schema = f"test_{uuid.uuid4().hex[:8]}"
    conn.execute(f"create schema {schema}")
    conn.execute(f"set local search_path to {schema}")
    db.create_tables(conn)
    for f in FIXTURES.glob("*.json"):
        db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
    yield conn
    conn.rollback()
    conn.close()


@pytest.fixture(scope="module")
def saved_league(conn):
    """The league of test_blanks, saved once for each file."""
    from tests.test_blanks import save_league
    save_league(conn)


names_index = names.names_index
built = {}  # The names read so far, by the data they were read from, as most tests start from the same data.


@pytest.fixture(autouse=True)
def fresh_names(monkeypatch):
    """Tests add players as they go, so names are read again as soon as the data changes."""
    read, seen, last = db.names, [], []

    def fresh_index(conn):
        # Comparing all the data is slow, so it waits until this transaction has written more rows. Undoing a write within a test is not noticed.
        at = (db.names, *conn.execute("""select pg_current_xact_id_if_assigned()::text as transaction, current_user as reader, sum(n_tup_ins + n_tup_upd + n_tup_del) as writes
                                         from pg_stat_xact_user_tables where relname in ('appearances', 'players', 'teams', 'matches')""").fetchone().values())
        if at[1] and last == [at] and names.index is not None:
            return names_index(conn)
        last[:] = [at]
        now = conn.execute("""select (select md5(string_agg(a::text, '' order by match_id, player_id)) from appearances a) as a,
                              (select md5(string_agg(x::text, '' order by id)) from (select id, name from players union all select id, name from teams) x) as b,
                              (select md5(string_agg(m::text, '' order by id)) from matches m) as c, current_user as reader""").fetchone()
        data = tuple(now.values())
        if seen != [data]:
            seen[:] = [data]
            names.index = built.get(data) if db.names is fresh_names else None  # A test may time or replace the reading.
        index = names_index(conn)
        if db.names is fresh_names:
            built[data] = index
        return index

    class Unrefreshed:
        """Reads what the season table would hold. Refreshing it here would lock out the other connections a test uses."""
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, params):
            view, matches = (self.conn.execute("select pg_get_viewdef(%s::regclass) as sql", (v,)).fetchone()["sql"].rstrip(";").replace("%", "%%")
                             for v in ("player_seasons_ai", "player_matches_ai"))
            view = view.replace("FROM player_matches_ai", f"FROM ({matches}) as player_matches_ai")
            return self.conn.execute(sql.replace("from player_seasons_ai", f"from ({view}) as player_seasons_ai").replace("as player_seasons_ai s,", "as s,"), params)

    def fresh_names(conn, everyone=False):
        may_read = conn.execute("select has_table_privilege('player_matches_ai', 'select') as ok").fetchone()["ok"]
        return read(Unrefreshed(conn) if may_read else conn, everyone)

    monkeypatch.setattr(names, "names_index", fresh_index)
    monkeypatch.setattr(names, "index", None)
    monkeypatch.setattr(db, "names", fresh_names)


@pytest.fixture
def read_by_ai(monkeypatch):
    """For tests of what happens after the AI has read a question, asked with one so plain that code would read it."""
    monkeypatch.setattr(plain, "read_plain", lambda *_: None)
