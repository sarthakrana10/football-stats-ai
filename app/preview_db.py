import os

from psycopg import sql

from app import db

ROLE = "stats_preview"
READABLE = ("teams", "players", "matches", "appearances", "detailed_stats", "standings", "examples", "sync_state", "asks", "player_seasons_ai")


def grant(conn, schema="public"):
    role, schema = sql.Identifier(ROLE), sql.Identifier(schema)
    conn.execute(sql.SQL("grant usage on schema {} to {}").format(schema, role))
    conn.execute(sql.SQL("grant select on {} to {}").format(
        sql.SQL(", ").join(sql.SQL("{}.{}").format(schema, sql.Identifier(t)) for t in READABLE), role))
    conn.execute(sql.SQL("grant select (id, asked_at), update (flagged) on {}.questions to {}").format(schema, role))
    conn.execute(sql.SQL("grant insert on {}.asks, {}.questions to {}").format(schema, schema, role))
    conn.execute(sql.SQL("grant delete on {}.asks to {}").format(schema, role))


def main():
    with db.connect() as conn:
        db.create_tables(conn)
        conn.commit()
        db.create_login_role(conn, ROLE, os.environ["PREVIEW_DB_PASSWORD"])
        grant(conn)
        conn.commit()


if __name__ == "__main__":
    main()
