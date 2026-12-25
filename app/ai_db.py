import math
import os
import time

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app import db

ROLE = "stats_ai"
VIEWS = ("player_matches_ai", "player_seasons_ai")
TIMEOUT_MS = 10000
ROW_LIMIT = 500


def run(conn, query, schema="public", timeout_ms=TIMEOUT_MS, row_limit=ROW_LIMIT):
    with conn.transaction():
        conn.execute("set transaction read only")
        conn.execute(
            "select set_config('statement_timeout', %s, true), set_config('search_path', %s, true)",
            (str(timeout_ms), schema),
        )
        wrapped = "select * from (" + query.strip().rstrip(";").replace("%", "%%") + ") as ai_query limit %s"
        return conn.execute(wrapped, (row_limit,)).fetchall()


def query(text, timeout_ms=TIMEOUT_MS):
    started = time.monotonic()
    try:
        conn = psycopg.connect(os.environ["AI_DATABASE_URL"], prepare_threshold=None, row_factory=dict_row, connect_timeout=math.ceil(timeout_ms / 3000))  # for each of the host's 3 addresses
    except psycopg.Error:
        raise ConnectionError("Could not connect to the AI database") from None
    with conn, db.cut_off(conn, timeout_ms / 1000 + 2):
        connecting = round(1000 * (time.monotonic() - started))
        return run(conn, text, timeout_ms=max(timeout_ms - connecting, 1))


def create_role(conn, password):
    role = sql.Identifier(ROLE)
    db.create_login_role(conn, ROLE, password)
    with conn.transaction():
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
