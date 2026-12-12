import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

TABLES = """
create table if not exists teams (id text primary key, name text not null);
create table if not exists players (id text primary key, name text not null);
create table if not exists matches (
    id text primary key,
    competition text not null,
    season int not null,
    kickoff timestamptz not null,
    home_team_id text not null references teams,
    away_team_id text not null references teams,
    home_score int not null,
    away_score int not null
);
create table if not exists appearances (
    match_id text not null references matches,
    player_id text not null references players,
    team_id text not null references teams,
    started boolean not null,
    stats jsonb not null,
    primary key (match_id, player_id)
);
"""


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None, row_factory=dict_row)


def create_tables(conn):
    conn.execute(TABLES)


def known_match_ids(conn):
    return {r["id"] for r in conn.execute("select id from matches")}


def save_match(conn, match, teams, appearances):
    for team_id, name in teams:
        conn.execute(
            "insert into teams values (%s, %s) on conflict (id) do update set name = excluded.name",
            (team_id, name),
        )
    conn.execute(
        """insert into matches values (%(id)s, %(competition)s, %(season)s, %(kickoff)s,
               %(home_team_id)s, %(away_team_id)s, %(home_score)s, %(away_score)s)
           on conflict (id) do update set kickoff = excluded.kickoff,
               home_score = excluded.home_score, away_score = excluded.away_score""",
        match,
    )
    conn.execute("delete from appearances where match_id = %s", (match["id"],))
    for a in appearances:
        conn.execute(
            "insert into players values (%s, %s) on conflict (id) do update set name = excluded.name",
            (a["player_id"], a["player_name"]),
        )
        conn.execute(
            "insert into appearances values (%s, %s, %s, %s, %s)",
            (match["id"], a["player_id"], a["team_id"], a["started"], Jsonb(a["stats"])),
        )


def find_players(conn, name):
    return conn.execute(
        "select id, name from players where name ilike %s order by name", (f"%{name}%",)
    ).fetchall()


def recent_appearances(conn, player_id, n):
    return conn.execute(
        """select m.id as match_id, m.competition, m.kickoff,
                  (m.home_team_id = a.team_id) as at_home,
                  opp.name as opponent,
                  case when m.home_team_id = a.team_id then m.home_score else m.away_score end as goals_for,
                  case when m.home_team_id = a.team_id then m.away_score else m.home_score end as goals_against,
                  a.stats
           from appearances a
           join matches m on m.id = a.match_id
           join teams opp on opp.id = case when m.home_team_id = a.team_id
                                           then m.away_team_id else m.home_team_id end
           where a.player_id = %s
           order by m.kickoff desc
           limit %s""",
        (player_id, n),
    ).fetchall()
