import os

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app import db

ROLE = "stats_ai"
VIEWS = ("player_matches_ai", "player_seasons_ai")
TIMEOUT_MS = 5000
ROW_LIMIT = 500


def connect():
    return psycopg.connect(os.environ["AI_DATABASE_URL"], prepare_threshold=None, row_factory=dict_row)


def run(conn, query, schema="public", timeout_ms=TIMEOUT_MS, row_limit=ROW_LIMIT):
    with conn.transaction():
        conn.execute("set transaction read only")
        conn.execute(
            "select set_config('statement_timeout', %s, true), set_config('search_path', %s, true)",
            (str(timeout_ms), schema),
        )
        wrapped = "select * from (" + query.strip().rstrip(";").replace("%", "%%") + ") as ai_query limit %s"
        return conn.execute(wrapped, (row_limit,)).fetchall()


def create_role(conn, password):
    role = sql.Identifier(ROLE)
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (ROLE,))
        if not conn.execute("select 1 from pg_roles where rolname = %s", (ROLE,)).fetchone():
            conn.execute(sql.SQL("create role {} nosuperuser nocreatedb nocreaterole noinherit").format(role))
        conn.execute(sql.SQL("alter role {} with login password {}").format(role, sql.Literal(password)))
        conn.execute(sql.SQL("alter role {} set default_transaction_read_only = on").format(role))
        conn.execute(sql.SQL("alter role {} set statement_timeout = {}").format(role, sql.Literal(TIMEOUT_MS)))


def grant_views(conn, schema="public"):
    conn.execute(sql.SQL("grant usage on schema {} to {}").format(sql.Identifier(schema), sql.Identifier(ROLE)))
    conn.execute(sql.SQL("grant select on {} to {}").format(
        sql.SQL(", ").join(sql.Identifier(schema, v) for v in VIEWS), sql.Identifier(ROLE)))


def main():
    with db.connect() as conn:
        db.create_tables(conn)
        conn.commit()
        create_role(conn, os.environ["AI_DB_PASSWORD"])
        grant_views(conn)
        conn.commit()


if __name__ == "__main__":
    main()
