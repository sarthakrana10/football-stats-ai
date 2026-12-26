import os
import unicodedata

from psycopg import sql
from psycopg.types.json import Jsonb

from app import times

ASKS = """
create table if not exists asks (visitor text not null, asked_at timestamptz not null);
create index if not exists asks_visitor_idx on asks (visitor, asked_at);
"""

EXAMPLES = """
create table if not exists examples (
    position int primary key,
    question text not null,
    answer jsonb not null
);
"""

SYNC_RUNS = """
create table if not exists sync_runs (
    kind text not null,
    started timestamptz not null,
    finished timestamptz not null,
    passed boolean not null,
    message text
);
"""

QUESTIONS = """
create table if not exists questions (
    id bigint generated always as identity primary key,
    asked_at timestamptz not null,
    question text not null,
    follow_up_of bigint,
    answer_status text not null check (answer_status in ('answered', 'declined', 'couldn''t verify', 'no data', 'errored')),
    verdict text check (verdict in ('correct', 'wrong')),
    answer_type text check (answer_type in ('verified', 'computed', 'declined')),
    failed_step text,
    verified_query text,
    model text,
    input_tokens int not null,
    output_tokens int not null,
    cached_tokens int not null,
    cost_usd numeric(12, 6) not null,
    time_taken_ms int not null,
    prompt_version text not null,
    flagged boolean not null default false,
    from_preview boolean not null,
    trace jsonb
);
create index if not exists questions_asked_at_idx on questions (asked_at);
alter table questions add column if not exists verdict_note text;
"""

TEST_RUNS = """
create table if not exists test_runs (
    id bigint generated always as identity primary key,
    finished_at timestamptz not null default now(),
    setup text not null,
    prompt_version text not null,
    passes int not null,
    cost_usd numeric(12, 6) not null,
    verified_questions int not null,
    verified_correct_pct numeric(5, 2) not null,
    verified_wrong_pct numeric(5, 2) not null,
    verified_bar_met boolean not null,
    computed_questions int not null,
    computed_correct_pct numeric(5, 2) not null,
    computed_wrong_pct numeric(5, 2) not null,
    computed_bar_met boolean not null
);
"""

TABLES = ASKS + EXAMPLES + SYNC_RUNS + QUESTIONS + TEST_RUNS + """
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
    away_score int not null,
    home_shootout int,
    away_shootout int
);
alter table matches add column if not exists home_shootout int;
alter table matches add column if not exists away_shootout int;
create table if not exists appearances (
    match_id text not null references matches,
    player_id text not null references players,
    team_id text not null references teams,
    started boolean not null,
    stats jsonb not null,
    primary key (match_id, player_id)
);
create table if not exists detailed_stats (
    match_id text not null references matches,
    player_id text not null,
    stats jsonb not null,
    primary key (match_id, player_id)
);
create table if not exists standings (
    competition text primary key,
    season int not null,
    groups jsonb not null
);
create table if not exists loaded_months (
    competition text not null,
    month text not null,
    primary key (competition, month)
);
create table if not exists sync_state (
    id boolean primary key default true check (id),
    synced_at timestamptz not null
);
"""


DETAILED_FROM_SEASON = 2026
MATCH_STATS = {
    "minutes": ("d", "minutes"),
    "goals": ("a", "totalGoals"),
    "assists": ("a", "goalAssists"),
    "own_goals": ("a", "ownGoals"),
    "yellow_cards": ("a", "yellowCards"),
    "red_cards": ("a", "redCards"),
    "xg": ("d", "expectedGoals"),
    "xa": ("d", "expectedAssists"),
    "shots": ("d", "totalShots"),
    "shots_on_target": ("d", "shotsOnTarget"),
    "chances_created": ("d", "shotAssists"),
    "big_chances_created": ("d", "bigChanceCreated"),
    "touches": ("d", "touches"),
    "passes": ("d", "totalPasses"),
    "accurate_passes": ("d", "accuratePasses"),
    "tackles_won": ("d", "effectiveTackles"),
    "interceptions": ("d", "interceptions"),
    "fouls_committed": ("a", "foulsCommitted"),
    "fouls_suffered": ("a", "foulsSuffered"),
}
PER90 = {
    "goals": "goals", "assists": "assists", "goals_and_assists": "goals + assists", "xg": "xg", "xa": "xa",
    "shots": "shots", "shots_on_target": "shots_on_target", "chances_created": "chances_created",
}
RATIOS = {
    "goals_per_shot": ("goals", "shots", 1),
    "goals_per_shot_on_target": ("goals", "shots_on_target", 1),
    "shots_on_target_pct": ("shots_on_target", "shots", 100),
    "pass_completion_pct": ("accurate_passes", "passes", 100),
}
QUALIFIED = {"qualified_minutes": ("minutes", 30), "qualified_shots": ("shots", 0.395),
             "qualified_shots_on_target": ("shots_on_target", 0.111)}


def ratio(top, bottom, scale):
    return (f"{scale} * sum({top}) filter (where ({bottom}) is not null)"
            f" / nullif(sum({bottom}) filter (where ({top}) is not null), 0)")


# Built under new names and then swapped in, so readers only wait for the swap and its indexes. One DO block is one transaction.
# shortcut: a database that already has both stored tables and their indexes is left alone, so changing these columns needs its own changeover.
AI_VIEWS = f"""
do $$ begin
if (select count(*) from pg_indexes where schemaname = current_schema()
    and indexname in ('player_matches_ai_key', 'player_matches_ai_season_idx', 'player_seasons_ai_key')) = 3 then
    return;
end if;

create materialized view player_matches_ai_new as
select a.player_id, p.name as player, a.team_id, t.name as team, a.match_id, m.competition, m.season,
       (m.kickoff at time zone 'UTC')::date as match_date, m.home_team_id = a.team_id as at_home,
       opp.name as opponent,
       case when m.home_team_id = a.team_id then m.home_score else m.away_score end as goals_for,
       case when m.home_team_id = a.team_id then m.away_score else m.home_score end as goals_against,
       a.started,
       {", ".join(f"({src}.stats->>'{key}')::numeric as {col}" for col, (src, key) in MATCH_STATS.items())}
from appearances a
join matches m on m.id = a.match_id
join players p on p.id = a.player_id
join teams t on t.id = a.team_id
join teams opp on opp.id = case when m.home_team_id = a.team_id then m.away_team_id else m.home_team_id end
left join detailed_stats d on d.match_id = a.match_id and d.player_id = a.player_id;

create materialized view player_seasons_ai_new as
with team_games as (
    select team_id, competition, season, count(*)::int as team_matches
    from (select home_team_id as team_id, competition, season from matches
          union all
          select away_team_id, competition, season from matches) g
    group by team_id, competition, season
), s as (
    select player_id, competition, season,
           (array_agg(team_id order by match_date desc, match_id desc))[1] as team_id,
           count(*)::int as apps, count(*) filter (where started)::int as starts,
           count(minutes)::int as detailed_apps,
           {", ".join(f"sum({col}) as {col}" for col in MATCH_STATS)},
           {", ".join(f"{ratio(expr, 'minutes', 90)} as {col}_per90" for col, expr in PER90.items())},
           {", ".join(f"{ratio(top, bottom, scale)} as {col}" for col, (top, bottom, scale) in RATIOS.items())}
    from player_matches_ai_new
    group by player_id, competition, season
)
select s.player_id, p.name as player, s.team_id, t.name as team, s.competition, s.season,
       s.apps, s.starts, s.detailed_apps, tg.team_matches,
       {", ".join(f"s.{col}" for col in MATCH_STATS)},
       {", ".join(f"s.{col}_per90" for col in PER90)},
       {", ".join(f"s.{col}" for col in RATIOS)},
       {", ".join(f"s.{stat} >= {rate} * tg.team_matches as {col}" for col, (stat, rate) in QUALIFIED.items())}
from s
join players p on p.id = s.player_id
join teams t on t.id = s.team_id
join team_games tg on tg.team_id = s.team_id and tg.competition = s.competition and tg.season = s.season;

execute format('drop materialized view if exists %I.player_seasons_ai', current_schema());
if exists (select from pg_matviews where schemaname = current_schema() and matviewname = 'player_matches_ai') then
    execute format('drop materialized view %I.player_matches_ai', current_schema());
else
    execute format('drop view if exists %I.player_matches_ai', current_schema());
end if;
alter materialized view player_matches_ai_new rename to player_matches_ai;
alter materialized view player_seasons_ai_new rename to player_seasons_ai;
create unique index player_matches_ai_key on player_matches_ai (player_id, match_id);
create index player_matches_ai_season_idx on player_matches_ai (season, competition);
create unique index player_seasons_ai_key on player_seasons_ai (player_id, competition, season);

if exists (select from pg_roles where rolname = 'stats_ai') then
    grant select on player_matches_ai, player_seasons_ai to stats_ai;
end if;
if exists (select from pg_roles where rolname = 'stats_preview') then
    grant select on player_seasons_ai to stats_preview;
end if;
end $$;
"""


# On their own, not in TABLES: that locks the matches against readers until it ends, and AI_VIEWS stops early on a database that has its tables.
# One index is on player_id || '', not player_id, so that only a query that says player_id || '' can use it: with a plain one, Postgres makes the all-seasons top scorers twice as slow.
# Those queries also say player_id, so that without the index they still have the primary key.
INDEXES = """
create index if not exists appearances_team_idx on appearances (team_id);
create index if not exists appearances_player_idx on appearances ((player_id || ''));
create index if not exists player_matches_ai_player_idx on player_matches_ai (player);
"""


def connect():
    return times.connect("main", os.environ["DATABASE_URL"])


def create_tables(conn):
    conn.execute(TABLES)
    conn.execute(AI_VIEWS)
    conn.execute(INDEXES)


def refresh_ai_views(conn, only_if_changed=False):
    """The mark says which rows the stored tables were built from. Every write to a row, by hand too, gives it a new place
    or transaction number (ctid, xmin). It is kept as the match table's comment, so it goes when that table is replaced."""
    with conn.transaction():  # both or neither, so the two never disagree
        # Read before refreshing: a row written meanwhile then only costs one more refresh next time.
        rows = " union all ".join(f"select concat(tableoid, ctid, xmin) as version from {table}"
                                  for table in ("appearances", "detailed_stats", "matches", "players", "teams"))
        now = conn.execute(f"""select coalesce(sum(hashtextextended(version, 0)), 0)::text as mark,
                                      obj_description('player_matches_ai'::regclass, 'pg_class') as built_from from ({rows}) r""").fetchone()
        if only_if_changed and now["mark"] == now["built_from"]:
            return
        conn.execute("refresh materialized view concurrently player_matches_ai")
        conn.execute("refresh materialized view concurrently player_seasons_ai")
        conn.execute(sql.SQL("comment on materialized view player_matches_ai is {}").format(now["mark"]))


def known_match_ids(conn):
    return {r["id"] for r in conn.execute("select id from matches")}


def save_match(conn, match, teams, appearances):
    conn.execute(
        """insert into teams select * from unnest(%s::text[], %s::text[])
           on conflict (id) do update set name = excluded.name""",
        ([t[0] for t in teams], [t[1] for t in teams]),
    )
    conn.execute(
        """insert into matches (id, competition, season, kickoff, home_team_id, away_team_id,
               home_score, away_score, home_shootout, away_shootout)
           values (%(id)s, %(competition)s, %(season)s, %(kickoff)s, %(home_team_id)s, %(away_team_id)s,
               %(home_score)s, %(away_score)s, %(home_shootout)s, %(away_shootout)s)
           on conflict (id) do update set kickoff = excluded.kickoff,
               home_score = excluded.home_score, away_score = excluded.away_score,
               home_shootout = excluded.home_shootout, away_shootout = excluded.away_shootout""",
        match,
    )
    conn.execute("delete from appearances where match_id = %s", (match["id"],))
    conn.execute(
        """insert into players select * from unnest(%s::text[], %s::text[])
           on conflict (id) do update set name = excluded.name""",
        ([a["player_id"] for a in appearances], [a["player_name"] for a in appearances]),
    )
    conn.execute(
        """insert into appearances
           select %s, * from unnest(%s::text[], %s::text[], %s::boolean[], %s::jsonb[])""",
        (
            match["id"],
            [a["player_id"] for a in appearances],
            [a["team_id"] for a in appearances],
            [a["started"] for a in appearances],
            [Jsonb(a["stats"]) for a in appearances],
        ),
    )


def fold_map():
    pairs = {}
    for code in range(0xC0, 0x250):
        char = chr(code)
        base = unicodedata.normalize("NFKD", char)[0].lower()
        if base.isascii() and base != char:
            pairs[char] = base
    pairs.update({"ø": "o", "Ø": "o", "æ": "a", "Æ": "a", "œ": "o", "Œ": "o", "ß": "s", "đ": "d", "Đ": "d", "ł": "l", "Ł": "l", "ı": "i"})
    return pairs


FOLD = fold_map()
ALIASES = {"jr": "junior", "sr": "senior", "utd": "united"}
# Club nicknames, in plain lower case, and the one club each means. The page gets the same list with the names.
NICKNAMES = {
    "spurs": "Tottenham Hotspur", "man city": "Manchester City", "man utd": "Manchester United", "man united": "Manchester United", "man u": "Manchester United",
    "wolves": "Wolverhampton Wanderers", "villa": "Aston Villa", "notts forest": "Nottingham Forest",
    "barca": "Barcelona", "atleti": "Atlético Madrid", "atletico": "Atlético Madrid", "athletic bilbao": "Athletic Club",
    "bayern": "Bayern Munich", "bayern munchen": "Bayern Munich", "bvb": "Borussia Dortmund", "gladbach": "Borussia Mönchengladbach", "koln": "FC Cologne",
    "inter": "Internazionale", "inter milan": "Internazionale", "milan": "AC Milan", "juve": "Juventus", "roma": "AS Roma",
    "psg": "Paris Saint-Germain", "rennes": "Stade Rennais", "sporting lisbon": "Sporting CP", "copenhagen": "F.C. København",
}


def save_detailed(conn, match_id, stats):
    conn.execute("delete from detailed_stats where match_id = %s", (match_id,))
    conn.execute(
        "insert into detailed_stats select %s, * from unnest(%s::text[], %s::jsonb[])",
        (match_id, list(stats), [Jsonb(v) for v in stats.values()]),
    )


def matches_without_detailed(conn, competition, since_season, n):
    return conn.execute(
        """select id from matches m
           where competition = %s and season >= %s
             and exists (select 1 from appearances a where a.match_id = m.id)
             and not exists (select 1 from detailed_stats d where d.match_id = m.id)
           order by kickoff desc limit %s""",
        (competition, since_season, n),
    ).fetchall()


def match_players(conn, match_id):
    return conn.execute(
        "select player_id, team_id from appearances where match_id = %s", (match_id,)
    ).fetchall()


def names(conn, everyone=False):
    """The players and teams, best known first: everyone, or those the page suggests while a visitor types. A team has no club.
    How well known a player is: 2 points for each Appearance and 3 for each goal or assist, with this season counted three times."""
    return conn.execute(
        """with now as (select max(season) as season from player_seasons_ai),
           famous as (
               select player_id as id, max(player) as name,
                      (array_agg(team_id order by s.season desc, apps desc))[1] as team_id,
                      (array_agg(team order by s.season desc, apps desc))[1] as club,
                      sum((2 * apps + 3 * (coalesce(goals, 0) + coalesce(assists, 0))) * case when s.season = now.season then 3 else 1 end) as fame
               from player_seasons_ai s, now
               group by player_id
               -- Everyone from this season, plus anyone with about a full season of games before it.
               having %s or bool_or(s.season = now.season) or sum(apps) >= 38
           )
           select id, name, club from (
               select id, name, club, fame from famous
               union all
               -- A team sits just below its best-known player.
               select team_id, club, null, max(fame) / 2 from famous group by team_id, club
           ) everyone
           order by fame desc, name""",
        (everyone,),
    ).fetchall()


def limits(side):
    """The WHERE conditions the Verified queries share. side is the SQL for the team the Answer is about, or the player's team in that match."""
    return f"""(%(seasons)s::int[] is null or m.season = any(%(seasons)s))
             and (%(competitions)s::text[] is null or m.competition = any(%(competitions)s))
             and (%(at_home)s::boolean is null or (m.home_team_id = {side}) = %(at_home)s)
             and (%(against)s::text is null or %(against)s = case when m.home_team_id = {side} then m.away_team_id else m.home_team_id end)"""


def recent_team_matches(conn, team_id, n, only):
    """A team's matches, newest first: the last n, or all of them if n is None."""
    return conn.execute(
        f"""select m.id as match_id, m.competition, m.season, m.kickoff,
                  (m.home_team_id = %(team)s) as at_home,
                  opp.name as opponent,
                  case when m.home_team_id = %(team)s then m.home_score else m.away_score end as goals_for,
                  case when m.home_team_id = %(team)s then m.away_score else m.home_score end as goals_against,
                  case when m.home_team_id = %(team)s then m.home_shootout else m.away_shootout end as shootout_for,
                  case when m.home_team_id = %(team)s then m.away_shootout else m.home_shootout end as shootout_against
           from matches m
           join teams opp on opp.id = case when m.home_team_id = %(team)s
                                           then m.away_team_id else m.home_team_id end
           where %(team)s in (m.home_team_id, m.away_team_id)
             and {limits("%(team)s")}
           order by m.kickoff desc
           limit %(n)s""",
        {"team": team_id, "n": n, **only},
    ).fetchall()


# 3 for a win and 1 for a draw. A match decided by a shootout is a draw.
POINTS = "3 * count(*) filter (where gf > ga) + count(*) filter (where gf = ga)"


def team_season_record(conn, team_id, only):
    return conn.execute(
        f"""select m.season, m.competition,
                  count(*)::int as played,
                  count(*) filter (where gf > ga)::int as won,
                  count(*) filter (where gf = ga)::int as drawn,
                  count(*) filter (where gf < ga)::int as lost,
                  sum(gf)::int as goals_for,
                  sum(ga)::int as goals_against,
                  count(*) filter (where ga = 0)::int as clean_sheets,
                  ({POINTS})::int as points
           from matches m
           cross join lateral (select case when m.home_team_id = %(team)s then m.home_score else m.away_score end as gf,
                                      case when m.home_team_id = %(team)s then m.away_score else m.home_score end as ga) s
           where %(team)s in (m.home_team_id, m.away_team_id)
             and {limits("%(team)s")}
           group by m.season, m.competition
           order by m.season, m.competition""",
        {"team": team_id, **only},
    ).fetchall()


# Each stat a team is ranked by: its column in team_season_record, and how to count it.
TEAM_COUNTS = {
    "goals": ("goals_for", "sum(gf)"),
    "goals_conceded": ("goals_against", "sum(ga)"),
    "clean_sheets": ("clean_sheets", "count(*) filter (where ga = 0)"),
    "wins": ("won", "count(*) filter (where gf > ga)"),
    "draws": ("drawn", "count(*) filter (where gf = ga)"),
    "losses": ("lost", "count(*) filter (where gf < ga)"),
    "points": ("points", POINTS),
}


def team_ranking(conn, stat, n, uneven, only):
    """The teams with the most of a stat, or the fewest goals conceded. If uneven, only those with half as many matches as the team with the most."""
    fewest = stat == "goals_conceded"
    return conn.execute(
        f"""select * from (
               select *, rank() over (order by total {"" if fewest else "desc"})::int as pos from (
                   select t.id as team_id, t.name, count(*)::int as played, ({TEAM_COUNTS[stat][1]})::int as total, ceil(max(count(*)) over () / 2.0)::int as cutoff
                   from matches m
                   cross join lateral (values (m.home_team_id, m.home_score, m.away_score), (m.away_team_id, m.away_score, m.home_score)) s (team_id, gf, ga)
                   join teams t on t.id = s.team_id
                   where {limits("s.team_id")}
                   group by t.id, t.name
               ) counted
               where (not %(uneven)s or played >= cutoff) and (%(fewest)s or total > 0)
           ) ranked
           where pos <= %(n)s
           order by pos, name""",
        {"n": n, "uneven": uneven, "fewest": fewest, **only},
    ).fetchall()


def league_winners(conn, seasons, competitions):
    """The club with the most Club points in each League and season, with the oldest season first. Goal difference decides between clubs level on points, and then goals scored."""
    return conn.execute(
        f"""select distinct on (season, array_position(%(competitions)s, competition)) c.*, t.name as team from (
               select m.competition, m.season, s.team_id, ({POINTS})::int as points, sum(gf - ga)::int as difference, sum(gf) as goals
               from matches m
               cross join lateral (values (m.home_team_id, m.home_score, m.away_score), (m.away_team_id, m.away_score, m.home_score)) s (team_id, gf, ga)
               where m.season = any(%(seasons)s) and m.competition = any(%(competitions)s)
               group by m.competition, m.season, s.team_id
           ) c
           join teams t on t.id = c.team_id
           order by season, array_position(%(competitions)s, competition), points desc, difference desc, goals desc""",
        {"seasons": seasons, "competitions": competitions},
    ).fetchall()


def finals(conn, seasons):
    """The last Champions League match of each season, with the oldest season first. The winner is null if it was level and has no shootout score."""
    return conn.execute(
        """select f.*, t.name as team from (
               select distinct on (m.season) m.id as match_id, m.competition, m.season, m.kickoff, m.home_team_id, m.away_team_id, home.name as home, away.name as away,
                      m.home_score, m.away_score, m.home_shootout, m.away_shootout,
                      case when m.home_score > m.away_score or m.home_score = m.away_score and m.home_shootout > m.away_shootout then m.home_team_id
                           when m.home_score < m.away_score or m.home_score = m.away_score and m.home_shootout < m.away_shootout then m.away_team_id end as team_id
               from matches m
               join teams home on home.id = m.home_team_id
               join teams away on away.id = m.away_team_id
               where m.season = any(%(seasons)s) and m.competition = 'uefa.champions'
               order by m.season, m.kickoff desc
           ) f
           left join teams t on t.id = f.team_id
           order by season""",
        {"seasons": seasons},
    ).fetchall()


def biggest_results(conn, stat, team_id, n, only):
    """Matches by goal difference, for wins or losses, or by goals scored. Home and away are the named team's, or else the winner's or loser's."""
    beaten = {"wins": ">", "losses": "<"}.get(stat)
    side = f"case when m.home_score {beaten} m.away_score then m.home_team_id when m.away_score {beaten} m.home_score then m.away_team_id end" if beaten else "coalesce(%(team)s, m.home_team_id)"
    size = "abs(m.home_score - m.away_score)" if beaten else "m.home_score + m.away_score"
    return conn.execute(
        f"""select * from (
               select m.id as match_id, m.competition, m.kickoff, home.name as home, away.name as away, m.home_score, m.away_score, {size} as size,
                      rank() over (order by {size} desc)::int as pos
               from matches m
               join teams home on home.id = m.home_team_id
               join teams away on away.id = m.away_team_id
               where {side} is not null and (%(team)s::text is null or {side} = %(team)s and %(team)s in (m.home_team_id, m.away_team_id))
                 and {limits(side)}
           ) ranked
           where pos <= %(n)s
           order by pos, kickoff desc""",
        {"team": team_id, "n": n, **only},
    ).fetchall()


def head_to_head(conn, team_a, team_b, n, only):
    """The last n meetings, or all of them if n is None. Home and away are team_a's."""
    return conn.execute(
        f"""select m.id as match_id, m.competition, m.season, m.kickoff,
                  m.home_team_id, home.name as home, away.name as away,
                  m.home_score, m.away_score, m.home_shootout, m.away_shootout
           from matches m
           join teams home on home.id = m.home_team_id
           join teams away on away.id = m.away_team_id
           where %(a)s in (m.home_team_id, m.away_team_id)
             and {limits("%(a)s")}
           order by m.kickoff desc
           limit %(n)s""",
        {"a": team_a, "n": n, **only, "against": team_b},
    ).fetchall()


def matches_around(conn, day, team_ids, player_id=None):
    """The match on a day, and the nearest one on each side of it, of all these teams and with this player: by -1 for before, 0 and 1 for after."""
    return {r["side"]: r for r in conn.execute(
        """select distinct on (side) * from (
               select m.kickoff, d.day, sign(d.day - %(day)s::date)::int as side, m.home_team_id, m.home_score, m.away_score, home.name as home, away.name as away
               from matches m
               cross join lateral (select (m.kickoff at time zone 'UTC')::date as day) d
               join teams home on home.id = m.home_team_id
               join teams away on away.id = m.away_team_id
               where %(teams)s::text[] <@ array[m.home_team_id, m.away_team_id]
                 and (%(player)s::text is null or exists (select from appearances a where a.match_id = m.id and a.player_id = %(player)s))
           ) played
           order by side, abs(day - %(day)s::date), kickoff""",
        {"day": day, "teams": team_ids, "player": player_id},
    )}


def appearances(conn, player_id, only, n=None, team_id=None):
    """A player's Appearances, newest first: the last n, or all of them. team_id counts only those for that team."""
    return conn.execute(
        f"""select m.id as match_id, m.competition, m.season, m.kickoff,
                  (m.home_team_id = a.team_id) as at_home,
                  opp.id as opponent_id, opp.name as opponent,
                  case when m.home_team_id = a.team_id then m.home_score else m.away_score end as goals_for,
                  case when m.home_team_id = a.team_id then m.away_score else m.home_score end as goals_against,
                  a.stats, d.stats as detailed
           from appearances a
           join matches m on m.id = a.match_id
           left join detailed_stats d on d.match_id = a.match_id and d.player_id = a.player_id
           join teams opp on opp.id = case when m.home_team_id = a.team_id
                                           then m.away_team_id else m.home_team_id end
           where a.player_id = %(player)s and a.player_id || '' = %(player)s and (%(team)s::text is null or a.team_id = %(team)s) and {limits("a.team_id")}
           order by m.kickoff desc
           limit %(n)s""",
        {"player": player_id, "team": team_id, "n": n, **only},
    ).fetchall()


def last_seasons_for(conn, players, teams):
    """The last season in which each of these players had an Appearance for each of these teams, by player and team. A pair without one is left out."""
    return {(r["player_id"], r["team_id"]): r["season"] for r in conn.execute(
        """select a.player_id, a.team_id, max(m.season) as season from appearances a join matches m on m.id = a.match_id
           where a.player_id = any(%(players)s) and a.player_id || '' = any(%(players)s) and a.team_id = any(%(teams)s)
           group by a.player_id, a.team_id""",
        {"players": players, "teams": teams},
    )}


def played_in(conn, players, since):
    """The seasons, from this one on, and Tracked competitions in which each of these players had an Appearance, as (player, season, competition)."""
    return {(r["player_id"], r["season"], r["competition"]) for r in conn.execute(
        """select distinct a.player_id, m.season, m.competition from appearances a join matches m on m.id = a.match_id
           where a.player_id = any(%(players)s) and a.player_id || '' = any(%(players)s) and m.season >= %(since)s""",
        {"players": players, "since": since},
    )}


def games_by_club(conn, player_id, since):
    """How many Appearances a player had for each team in each competition and season from this one on, by (competition, season, team)."""
    return {(r["competition"], r["season"], r["team_id"]): r["games"] for r in conn.execute(
        """select m.competition, m.season, a.team_id, count(*)::int as games from appearances a join matches m on m.id = a.match_id
           where a.player_id = %(player)s and a.player_id || '' = %(player)s and m.season >= %(since)s
           group by m.competition, m.season, a.team_id""",
        {"player": player_id, "since": since},
    )}


def clubs_played_in(conn, teams, since):
    """The seasons, from this one on, and Tracked competitions in which each of these teams had a match, as (team, season, competition)."""
    return {(r["id"], r["season"], r["competition"]) for r in conn.execute(
        """select distinct t.id, m.season, m.competition from matches m join teams t on t.id in (m.home_team_id, m.away_team_id)
           where t.id = any(%(teams)s) and m.season >= %(since)s""",
        {"teams": teams, "since": since},
    )}


def top_players(conn, stat, n, team_id, only):
    """team_id counts only what players did for that team, whichever team they are at now. A game without a Detailed stat isn't counted, and "counted" is how many have it."""
    parts = stat.split("_and_")
    detailed = MATCH_STATS[parts[0]][0] == "d"
    value = lambda s: f"({MATCH_STATS[s][0]}.stats->>'{MATCH_STATS[s][1]}')::numeric"
    # The source has the other stats for every game. Reading the stats is slow, so each is read only once.
    sums = {s: f"sum({value(s)})" if detailed else f"sum(coalesce({value(s)}, 0))" for s in parts}
    counted = f"count(*)::int as games, count({value(stat)})::int as counted" if detailed else ", ".join(f"{total}::int as {s}" for s, total in sums.items())
    # Ranked as it is shown, so that two players on the same number are level.
    total = f"round({' + '.join(sums.values())}, 2)"
    return conn.execute(
        f"""select * from (
               select p.id as player_id, p.name, {total}::float as total, {counted},
                      rank() over (order by {total} desc nulls last) as pos
               from appearances a
               join matches m on m.id = a.match_id
               join players p on p.id = a.player_id
               {"left join detailed_stats d on d.match_id = a.match_id and d.player_id = a.player_id" if detailed else ""}
               where (%(team)s::text is null or a.team_id = %(team)s) and {limits("a.team_id")}
               group by p.id, p.name
           ) ranked
           where pos <= %(n)s and total > 0
           order by total desc, name""",
        {"team": team_id, "n": n, **only},
    ).fetchall()


def rate_parts(stat):
    """What a rate divides, what it divides by, and the flag of the players Qualified for it."""
    top, bottom = RATIOS[stat][:2] if stat in RATIOS else (PER90[stat.removesuffix("_per90")], "minutes")
    return top, bottom, next((flag for flag, (counted, _) in QUALIFIED.items() if counted == bottom), "qualified_minutes")


def rate_ranking(conn, stat, n, competition, season):
    """The Qualified players with the best rate."""
    top, bottom, flag = rate_parts(stat)
    return conn.execute(
        f"""select * from (
               select player_id, player, team, ({top})::float as top, {bottom}::float as bottom, {stat}::float as rate, rank() over (order by {stat} desc)::int as pos
               from player_seasons_ai
               where competition = %s and season = %s and {flag} and {stat} is not null
           ) ranked
           where pos <= %s
           order by pos, player""",
        (competition, season, n),
    ).fetchall()


def current_season(conn):
    return conn.execute("select max(season) as season from matches").fetchone()["season"]


def loaded_months(conn):
    return {(r["competition"], r["month"]) for r in conn.execute("select * from loaded_months")}


def mark_month_loaded(conn, competition, month):
    conn.execute(
        "insert into loaded_months values (%s, %s) on conflict do nothing", (competition, month)
    )


HOURLY_LIMIT = 30
DAILY_LIMIT = 500


def record_question(conn, visitor):
    conn.execute("select pg_advisory_xact_lock(17)")
    conn.execute("delete from asks where asked_at < now() - interval '1 day'")
    hour = conn.execute(
        """select count(*) as n, extract(epoch from min(asked_at) + interval '1 hour' - now()) as wait
           from asks where visitor = %s and asked_at > now() - interval '1 hour'""",
        (visitor,),
    ).fetchone()
    day = conn.execute(
        """select count(*) as n, extract(epoch from min(asked_at) + interval '1 day' - now()) as wait
           from asks"""
    ).fetchone()
    if day["n"] >= DAILY_LIMIT:
        return "day", float(day["wait"])
    if hour["n"] >= HOURLY_LIMIT:
        return "hour", float(hour["wait"])
    conn.execute("insert into asks values (%s, now())", (visitor,))
    return None


def spring_matches(conn, competition, since):
    """The matches from February to June, when a Champions League match can go to penalties."""
    return conn.execute(
        """select m.id, (m.kickoff at time zone 'utc')::date as day, h.name as home, a.name as away, m.home_score, m.away_score
           from matches m join teams h on h.id = m.home_team_id join teams a on a.id = m.away_team_id
           where m.competition = %s and m.kickoff >= %s and extract(month from m.kickoff at time zone 'utc') between 2 and 6
           order by m.kickoff, m.id""",
        (competition, since),
    ).fetchall()


def save_shootout(conn, match):
    conn.execute("update matches set home_shootout = %(home_shootout)s, away_shootout = %(away_shootout)s where id = %(id)s", match)


def recent_match_ids(conn, competition, since):
    return [
        r["id"]
        for r in conn.execute(
            "select id from matches where competition = %s and kickoff >= %s order by kickoff",
            (competition, since),
        )
    ]


def mark_synced(conn, at=None):
    conn.execute(
        """insert into sync_state values (true, coalesce(%s, now()))
           on conflict (id) do update set synced_at = excluded.synced_at""",
        (at,),
    )


def data_as_of(conn):
    row = conn.execute("select synced_at from sync_state").fetchone()
    return row["synced_at"] if row else None


def save_standings(conn, competition, table):
    conn.execute(
        """insert into standings values (%s, %s, %s)
           on conflict (competition) do update set season = excluded.season, groups = excluded.groups""",
        (competition, table["season"], Jsonb(table["groups"])),
    )


def standings(conn, competition):
    return conn.execute(
        "select season, groups from standings where competition = %s", (competition,)
    ).fetchone()


def team_results(conn, competition, season):
    return conn.execute(
        """select t.team_id, t.goals_for, t.goals_against from (
               select home_team_id as team_id, home_score as goals_for, away_score as goals_against, kickoff
               from matches where competition = %(c)s and season = %(s)s
               union all
               select away_team_id, away_score, home_score, kickoff
               from matches where competition = %(c)s and season = %(s)s
           ) t order by t.kickoff""",
        {"c": competition, "s": season},
    ).fetchall()


def season_goals(conn, competition, season):
    return {
        r["player_id"]: (r["name"], r["total"], r["clubs"], r["recent"])
        for r in conn.execute(
            """select p.id as player_id, p.name, sum((a.stats->>'totalGoals')::numeric)::int as total,
                      count(distinct a.team_id) as clubs,
                      coalesce(sum((a.stats->>'totalGoals')::numeric)
                               filter (where m.kickoff > now() - interval '24 hours'), 0)::int as recent
               from appearances a
               join matches m on m.id = a.match_id
               join players p on p.id = a.player_id
               where m.competition = %s and m.season = %s
               group by p.id, p.name""",
            (competition, season),
        )
    }


def save_examples(conn, examples):
    conn.execute("delete from examples")
    for position, (question, answer) in enumerate(examples):
        conn.execute("insert into examples values (%s, %s, %s)", (position, question, Jsonb(answer)))


def examples(conn):
    return conn.execute("select question, answer from examples order by position").fetchall()


def record_sync_run(conn, kind, started, finished, message=None):
    conn.execute(
        "insert into sync_runs values (%s, %s, %s, %s, %s)",
        (kind, started, finished, message is None, message),
    )
    conn.execute("delete from sync_runs where started < now() - interval '30 days'")


def last_sync_runs(conn):
    rows = conn.execute("select distinct on (kind) * from sync_runs order by kind, finished desc").fetchall()
    return {r["kind"]: r for r in rows}


SYNC_FAILED = "Sync failed for "


def competition_health(conn, competitions, since_season):
    return conn.execute(
        """select c as competition,
                  (select max(finished) from sync_runs
                   where kind in ('sync', 'correct')
                     and not (starts_with(coalesce(message, ''), %(prefix)s)
                              and c = any(string_to_array(split_part(substr(message, length(%(prefix)s) + 1), E'\n', 1), ', ')))
                  ) as last_synced,
                  (select count(*) from matches m
                   where m.competition = c and m.season >= %(since)s
                     and exists (select 1 from appearances a where a.match_id = m.id)
                     and not exists (select 1 from detailed_stats d where d.match_id = m.id))::int as backlog
           from unnest(%(competitions)s::text[]) with ordinality as t(c, n) order by n""",
        {"prefix": SYNC_FAILED, "since": since_season, "competitions": competitions},
    ).fetchall()


def database_bytes(conn):
    return conn.execute("select pg_database_size(current_database()) as n").fetchone()["n"]


def insert_row(conn, table, row):
    columns = ", ".join(row)
    values = ", ".join(f"%({k})s" for k in row)
    return conn.execute(f"insert into {table} ({columns}) values ({values}) returning id", row).fetchone()["id"]


def save_question(conn, row):
    return insert_row(conn, "questions", {**row, "trace": Jsonb(row["trace"])})


def save_test_run(conn, row):
    return insert_row(conn, "test_runs", row)


def spend_yesterday(conn):
    return conn.execute(
        """select coalesce(sum(cost_usd), 0) as spend from questions
           where not from_preview and (asked_at at time zone 'utc')::date = (now() at time zone 'utc')::date - 1"""
    ).fetchone()["spend"]


def prune_questions(conn):
    conn.execute("delete from questions where asked_at < now() - interval '90 days'")
    conn.execute(
        """update questions set trace = null
           where asked_at < now() - interval '30 days' and trace is not null and not flagged and verdict is null"""
    )


def export_tables(conn):
    return {t: conn.execute(f"select * from {t}").fetchall() for t in ("questions", "test_runs")}


def flag_question(conn, question_id):
    return conn.execute("update questions set flagged = true where id = %s and asked_at > now() - interval '1 day'", (question_id,)).rowcount == 1


def create_login_role(conn, role, password):
    name = sql.Identifier(role)
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (role,))
        if not conn.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone():
            conn.execute(sql.SQL("create role {} nosuperuser nocreatedb nocreaterole noinherit").format(name))
        conn.execute(sql.SQL("alter role {} with login password {}").format(name, sql.Literal(password)))


ANSWER_STATUSES = ("answered", "declined", "couldn't verify", "no data", "errored")
NEEDS_REVIEW = "(flagged or (answer_status in ('couldn''t verify', 'errored') and verdict is null))"


def admin_questions(conn, status, answer_type, verdict, since, until):
    where, params = [], []
    if status == "needs review":
        where.append(NEEDS_REVIEW)
    elif status != "all":
        where.append("answer_status = %s")
        params.append(status)
    if answer_type:
        where.append("answer_type = %s")
        params.append(answer_type)
    if verdict == "none":
        where.append("verdict is null")
    elif verdict:
        where.append("verdict = %s")
        params.append(verdict)
    if since:
        where.append("(asked_at at time zone 'utc')::date >= %s")
        params.append(since)
    if until:
        where.append("(asked_at at time zone 'utc')::date <= %s")
        params.append(until)
    return conn.execute(
        f"""select id, asked_at, question, answer_status, answer_type, verdict, flagged, cost_usd from questions
            where {" and ".join(where) or "true"} order by asked_at desc, id desc limit 200""",
        params,
    ).fetchall()


def admin_question(conn, question_id):
    return conn.execute("select * from questions where id = %s", (question_id,)).fetchone()


def admin_overview(conn):
    tiles = conn.execute(
        f"""with q as (select *, (now() at time zone 'utc')::date - (asked_at at time zone 'utc')::date as age
                      from questions where not from_preview)
           select count(*) filter (where age < 7) as questions_7d,
                  round(100.0 * count(*) filter (where age < 7 and answer_status = 'answered')
                        / nullif(count(*) filter (where age < 7), 0)) as answered_pct,
                  count(*) filter (where {NEEDS_REVIEW}) as needs_review,
                  coalesce(sum(cost_usd) filter (where age = 0), 0) as today,
                  coalesce(sum(cost_usd) filter (where age < 7), 0) as week,
                  coalesce(sum(cost_usd), 0) as total
           from q"""
    ).fetchone()
    counts = sql.SQL(", ").join(
        sql.SQL("count(q.id) filter (where answer_status = {}) as {}").format(s, sql.Identifier(s)) for s in ANSWER_STATUSES)
    days = conn.execute(
        sql.SQL("""select d::date::text as day, {}
           from generate_series((now() at time zone 'utc')::date - 29, (now() at time zone 'utc')::date, interval '1 day') d
           left join questions q on not q.from_preview and (q.asked_at at time zone 'utc')::date = d::date
           group by d order by d""").format(counts)
    ).fetchall()
    return {
        "questions_7d": tiles["questions_7d"],
        "answered_pct": tiles["answered_pct"],
        "needs_review": tiles["needs_review"],
        "spend": {k: tiles[k] for k in ("today", "week", "total")},
        "last_sync": data_as_of(conn),
        "days": days,
    }


def admin_accuracy(conn):
    return {
        "runs": conn.execute("select * from test_runs order by finished_at desc, id desc").fetchall(),
        "verdicts": conn.execute(
            """select coalesce(answer_type, 'no type') as answer_type,
                      count(*) filter (where verdict = 'correct') as correct,
                      count(*) filter (where verdict = 'wrong') as wrong,
                      count(*) filter (where verdict is null) as no_verdict
               from questions where not from_preview and asked_at > now() - interval '30 days'
               group by 1 order by 1 desc"""
        ).fetchall(),
    }


def set_verdict(conn, question_id, verdict, note):
    return conn.execute("update questions set verdict = %s, verdict_note = %s, flagged = false where id = %s", (verdict, note, question_id)).rowcount == 1


def clear_flag(conn, question_id):
    return conn.execute("update questions set flagged = false where id = %s", (question_id,)).rowcount == 1
