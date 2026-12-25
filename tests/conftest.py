import json
import os
import pathlib
import uuid

import pytest

from app import db, espn, names

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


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


names_index = names.names_index


@pytest.fixture(autouse=True)
def fresh_names(monkeypatch):
    """Tests add players as they go, so names and top players are read as soon as the data changes."""
    read, read_top, seen = db.names, db.top_players, []

    def fresh_index(conn):
        now = conn.execute("""select (select md5(string_agg(a::text, '' order by match_id, player_id)) from appearances a) as a,
                              (select md5(string_agg(x::text, '' order by id)) from (select id, name from players union all select id, name from teams) x) as b""").fetchone()
        if seen != [now]:
            seen[:] = [now]
            names.index = None
        return names_index(conn)

    class Unrefreshed:
        """Reads what the season table would hold after a sync. Refreshing it here would lock out the other connections a test uses."""
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, params):
            view, matches = (self.conn.execute("select pg_get_viewdef(%s::regclass) as sql", (v,)).fetchone()["sql"].rstrip(";").replace("%", "%%")
                             for v in ("player_seasons_ai", "player_matches_ai"))
            view = view.replace("FROM player_matches_ai", f"FROM ({matches}) as player_matches_ai")
            return self.conn.execute(sql.replace("from player_seasons_ai", f"from ({view}) as player_seasons_ai").replace("as player_seasons_ai s,", "as s,"), params)

    def unrefreshed(conn):
        may_read = conn.execute("select has_table_privilege('player_matches_ai', 'select') as ok").fetchone()["ok"]
        return Unrefreshed(conn) if may_read else conn

    monkeypatch.setattr(names, "names_index", fresh_index)
    monkeypatch.setattr(names, "index", None)
    monkeypatch.setattr(db, "names", lambda conn, everyone=False: read(unrefreshed(conn), everyone))
    monkeypatch.setattr(db, "top_players", lambda conn, *args: read_top(unrefreshed(conn), *args))
