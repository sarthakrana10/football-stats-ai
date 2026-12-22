import json
import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app import ai_db, answer, db
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI
from tests.test_computed import NONE

LEAGUE = "competition = 'eng.1' and season = 2026"
PER90 = ("select rank() over (order by goals_per90 desc) as rank, player, goals, minutes, goals_per90 from player_seasons_ai "
         f"where {LEAGUE} and qualified_minutes order by goals_per90 desc fetch first 10 rows with ties")
PER_SHOT = ("select rank() over (order by goals_per_shot desc) as rank, player, goals, shots, goals_per_shot from player_seasons_ai "
            f"where {LEAGUE} and qualified_shots order by goals_per_shot desc fetch first 10 rows with ties")
BY_HAND = ("select rank() over (order by sum(goals) / nullif(sum(shots), 0) desc) as rank, player, sum(goals) as goals, sum(shots) as shots, "
           "sum(goals) / nullif(sum(shots), 0) as rate from player_matches_ai where {} group by player_id, player order by rate desc nulls last")
QUALIFIED_IN = f"player_id in (select player_id from player_seasons_ai where qualified_shots and {LEAGUE})"


@pytest.fixture(scope="module")
def schema():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    if conninfo_to_dict(os.environ["DATABASE_URL"]).get("host") not in ("localhost", "127.0.0.1"):
        pytest.skip("AI role tests change a cluster-wide role, so they run only against a local database")
    name = f"test_rankings_{uuid.uuid4().hex[:8]}"
    with db.connect() as conn:
        conn.execute(f"create schema {name}")
        conn.execute(f"set search_path to {name}")
        db.create_tables(conn)
        add_players(conn)
        db.refresh_ai_views(conn)
        conn.commit()
        ai_db.create_role(conn, "test")
        ai_db.grant_views(conn, name)
        conn.commit()
    yield name
    with db.connect() as conn:
        conn.execute(f"drop schema {name} cascade")
        conn.commit()


def add_players(conn):
    conn.execute("insert into teams values ('r', 'Reds'), ('b', 'Blues'), ('g', 'Greens')")
    detailed = {}

    def matches(prefix, competition, season, away, n):
        conn.execute(
            """insert into matches select %s || i, %s, %s, make_date(%s, 8, 1) + i, 'r', %s, 1, 0 from generate_series(1, %s) i""",
            (prefix, competition, season, season, away, n))

    def player(name, team, prefix, games, minutes, goals, shots):
        conn.execute("insert into players values (%s, %s) on conflict do nothing", (name.lower(), name))
        for i in range(1, games + 1):
            scored = goals if i == 1 else 0
            conn.execute("insert into appearances values (%s, %s, %s, true, %s)",
                         (f"{prefix}{i}", name.lower(), team, json.dumps({"totalGoals": scored})))
            detailed.setdefault(f"{prefix}{i}", {})[name.lower()] = {
                "minutes": minutes, "totalShots": shots if i == 1 else 0, "shotsOnTarget": scored, "totalPasses": 10, "accuratePasses": 8}

    matches("e", "eng.1", 2026, "b", 15)
    matches("x", "eng.1", 2026, "g", 1)
    matches("c", "uefa.champions", 2026, "g", 2)
    matches("o", "eng.1", 2025, "b", 10)
    player("Star", "r", "e", 10, 90, 9, 30)
    player("Star", "r", "c", 2, 90, 2, 4)
    player("Star", "r", "o", 10, 90, 4, 30)
    player("Twin One", "r", "e", 10, 90, 5, 20)
    player("Twin Two", "r", "e", 10, 90, 5, 20)
    player("Cameo", "r", "e", 1, 10, 2, 2)
    for i in range(1, 25):
        player(f"Filler {i:02}", "b", "e", 8, 60 + i, 1, 10 + i)
    for match_id, stats in detailed.items():
        db.save_detailed(conn, match_id, stats)


@pytest.fixture
def ask(schema):
    ai = StandInAI(None)
    url = make_conninfo(os.environ["DATABASE_URL"], user=ai_db.ROLE, password="test")
    with db.connect() as conn, psycopg.connect(url, row_factory=dict_row) as ai_conn:
        conn.execute(f"set search_path to {schema}")
        app.dependency_overrides[get_conn] = lambda: conn
        app.dependency_overrides[get_client] = lambda: ai
        app.dependency_overrides[get_run_sql] = lambda: lambda sql: ai_db.run(ai_conn, sql, schema=schema)

        def post(question, *sqls, headline="Done", **extra):
            ai.sent.clear()
            ai.requests = lambda q, previous: {**NONE, "computed": [{"sql": s, "headline": headline} for s in sqls]}
            post.conn = conn
            conn.execute("delete from asks")
            return TestClient(app).post("/api/ask", json={"question": question, **extra}, headers={"x-forwarded-for": "203.0.113.30"}).json()

        post.problems = lambda: [json.loads(c).get("problem") for s, c in ai.sent if s == answer.COMPUTE][1:]
        yield post
        app.dependency_overrides.clear()
        conn.rollback()


def rejected(ask, question, sql, problem, **extra):
    assert ask(question, sql, **extra).get("message") == answer.COULDNT_VERIFY
    assert problem in ask.problems()[0]


def accepted(ask, question, sql, **extra):
    body = ask(question, sql, **extra)
    assert ask.problems() == []
    return body


def test_a_rate_ranking_shows_the_inputs_the_rate_and_the_cutoff(ask):
    body = accepted(ask, "Best goals per 90 in the Premier League", PER90, headline="{1.player}: {1.goals_per90}")
    assert body["headline"] == "Star: 0.9"
    assert sorted(body["proof"][:3], key=lambda r: r["player"]) == [
        {"rank": 1, "player": "Star", "goals": 9, "minutes": 900, "goals_per90": 0.9},
        {"rank": 2, "player": "Twin One", "goals": 5, "minutes": 900, "goals_per90": 0.5},
        {"rank": 2, "player": "Twin Two", "goals": 5, "minutes": 900, "goals_per90": 0.5},
    ]
    assert body["cutoff_note"] == "Qualified: 450 to 480+ min (30 per squad game). 27 of 28 players."


def test_a_rate_ranking_without_the_qualified_filter_is_retried(ask):
    body = ask("Best goals per 90 in the Premier League", PER90.replace(" and qualified_minutes", ""), PER90)
    assert body["proof"][0]["player"] == "Star"
    assert "qualified_minutes" in ask.problems()[0]
    row = ask.conn.execute("select trace from questions where id = %s", (body["question_id"],)).fetchone()
    assert row["trace"]["sql"].count("select rank()") == 2 and "count(distinct" not in row["trace"]["sql"]


def test_the_cutoff_note_for_one_team_has_one_cutoff(ask):
    body = accepted(ask, "Best goals per shot at Reds", PER_SHOT.replace("where", "where team = 'Reds' and"))
    assert body["cutoff_note"] == "Qualified: 7+ shots (0.395 per squad game). 3 of 4 players."


@pytest.mark.parametrize("sql", [
    PER_SHOT.replace("qualified_shots", "qualified_minutes"),
    PER_SHOT.replace("and qualified_shots", "and not qualified_shots"),
    PER_SHOT.replace("and qualified_shots", "and qualified_shots = false"),
    PER_SHOT.replace("and qualified_shots", "and (qualified_shots or goals > 0)"),
    PER_SHOT.replace("and qualified_shots", "").replace("player,", "player, qualified_shots,"),
    BY_HAND.format(LEAGUE),
    f"select player, goals / nullif(shots, 0) as rate from player_seasons_ai where {LEAGUE} order by 2 desc nulls last",
    f"with r as (select player, goals, shots, goals * 1.0 / nullif(shots, 0) as x from player_seasons_ai where {LEAGUE}) select * from r order by x desc nulls last limit 5",
    f"select player, goals_per_shot from player_seasons_ai where {LEAGUE} and goals_per_shot = (select max(goals_per_shot) from player_seasons_ai where {LEAGUE})",
    f"select * from (select rank() over (order by goals_per_shot desc nulls last) as rank, player, goals, shots, goals_per_shot, qualified_shots from player_seasons_ai where {LEAGUE}) r where rank <= 10 and qualified_shots",
    f"select player, goals_per_shot from player_seasons_ai where {LEAGUE} and team in (select team from player_seasons_ai where player = 'Star') order by goals_per_shot desc nulls last",
    f"select player, goals_per_shot from player_seasons_ai where {LEAGUE} union all select player, goals_per_shot from player_seasons_ai where {LEAGUE} and goals > 99 order by goals_per_shot desc nulls last",
])
def test_every_way_of_skipping_the_shots_cutoff_is_caught(ask, sql):
    rejected(ask, "Best finishers by goals per shot", sql, "add qualified_shots")


@pytest.mark.parametrize("sql", [
    BY_HAND.format(f"{LEAGUE} and {QUALIFIED_IN}"),
    BY_HAND.format(f"m.competition = 'eng.1' and m.season = 2026 and s.qualified_shots").replace("from player_matches_ai", "from player_matches_ai m join player_seasons_ai s using (player_id, season, competition)")
    .replace("goals)", "m.goals)").replace("shots)", "m.shots)").replace("shots,", "m.shots,").replace("as m.shots", "as shots").replace("player_id, player ", "player_id, m.player ").replace("rank, player,", "rank, m.player,"),
    f"with q as (select * from player_seasons_ai where {LEAGUE} and qualified_shots is true) select rank() over (order by goals_per_shot desc) as rank, player, goals, shots, goals_per_shot as rate from q order by 5 desc",
    f"select * from (select rank() over (order by goals_per_shot desc) as rank, player, goals, shots, round(goals_per_shot, 2) as rate from player_seasons_ai where {LEAGUE} and qualified_shots) r where rank <= 10 order by rank",
])
def test_every_sound_way_of_ranking_by_goals_per_shot_passes(ask, sql):
    body = accepted(ask, "Best finishers by goals per shot", sql)
    assert (body["proof"][0]["player"], body["proof"][0]["goals"], body["proof"][0]["shots"]) == ("Star", 9, 30)
    assert body["cutoff_note"] == "Qualified: 6 to 7+ shots (0.395 per squad game). 27 of 28 players."


@pytest.mark.parametrize("filtered", [
    "(player_id, season, competition) in (select player_id, season, competition from player_seasons_ai where qualified_shots)",
    "exists (select 1 from player_seasons_ai s where s.player_id = m.player_id and s.season = m.season and s.competition = m.competition and s.qualified_shots)",
])
def test_the_cutoff_note_follows_a_filter_tied_to_the_ranked_matches(ask, filtered):
    sql = BY_HAND.format(f"{LEAGUE} and {filtered}").replace("player_matches_ai", "player_matches_ai m")
    assert accepted(ask, "Best goals per shot", sql)["cutoff_note"] == "Qualified: 6 to 7+ shots (0.395 per squad game). 27 of 28 players."


def test_the_cutoff_note_has_no_count_when_the_ranking_mixes_seasons(ask):
    sql = ("select rank() over (order by b.goals_per90 - a.goals_per90 desc) as rank, b.player, b.goals, b.minutes, b.goals_per90 - a.goals_per90 as change "
           "from player_seasons_ai a join player_seasons_ai b on b.player_id = a.player_id and b.competition = a.competition "
           "where a.season = 2025 and b.season = 2026 and a.qualified_minutes and b.qualified_minutes order by change desc")
    body = accepted(ask, "Who improved his goals per 90 most this season compared with last season?", sql)
    assert body["cutoff_note"] == "Qualified: 30+ min per squad game."


def test_per_game_averages_need_a_cutoff_too(ask):
    sql = f"select player, avg(goals) as average from player_matches_ai where {LEAGUE} group by player_id, player order by average desc"
    rejected(ask, "Most goals per game", sql, "qualified_minutes")


@pytest.mark.parametrize("drop, named", [("goals, ", "goals"), ("minutes, ", "minutes"), ("rank() over (order by goals_per90 desc) as rank, ", "rank"), (", goals_per90", "the rate")])
def test_a_rate_ranking_missing_a_proof_column_is_caught(ask, drop, named):
    rejected(ask, "Best goals per 90", PER90.replace(drop, "", 1), f"Add: {named}")


def test_rankings_return_up_to_twenty_rows(ask):
    sql = PER90.replace(" fetch first 10 rows with ties", "")
    assert [r["rank"] for r in accepted(ask, "Best goals per 90", sql)["proof"]] == [1, 2, 2, *range(4, 21)]


def test_where_one_player_ranks_keeps_his_row_and_the_cutoff(ask):
    sql = f"select * from ({PER90.replace(' fetch first 10 rows with ties', '')}) r where player = 'Filler 24'"
    body = accepted(ask, "Where does Filler 24 rank for goals per 90?", sql)
    assert body["proof"][0]["rank"] == 27
    assert "27 of 28 players" in body["cutoff_note"]


@pytest.mark.parametrize("question, sql", [
    ("Most goals in the Premier League", f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc fetch first 3 rows with ties"),
    ("Most goals, with the rate", f"select player, goals, goals_per90 from player_seasons_ai where {LEAGUE} order by goals desc, goals_per90 desc fetch first 3 rows with ties"),
    ("Who has beaten his xG by most?", f"select player, goals - shots * 0.1 as over from player_seasons_ai where {LEAGUE} order by over desc fetch first 1 rows with ties"),
    ("Cameo's goals per 90 in the Premier League", f"select player, goals_per90 from player_seasons_ai where {LEAGUE} and player = 'Cameo'"),
    ("Compare Star and Cameo by goals per 90", f"select player, goals_per90 from player_seasons_ai where {LEAGUE} and player in ('Star', 'Cameo') order by goals_per90 desc"),
    ("Star's best season by goals per 90", "select player, season, competition, goals_per90 from player_seasons_ai where player ilike 'star' order by goals_per90 desc limit 1"),
    ("Which team has the best goals per shot?", f"select team, sum(goals) / sum(shots) as rate from player_seasons_ai where {LEAGUE} group by team order by rate desc"),
    ("Best goals per shot in a single match", f"select player, match_date, goals, shots, goals / shots as rate from player_matches_ai where {LEAGUE} and shots > 5 order by rate desc fetch first 5 rows with ties"),
    ("Star's goals in each game", f"select goals from player_matches_ai where {LEAGUE} and player = 'Star'"),
    ("Star's goals season by season", "select season, sum(goals) as goals from player_seasons_ai where player = 'Star' group by season order by season"),
    ("Star's goals by season and competition", "select player, season, competition, goals from player_seasons_ai where player = 'Star' order by season"),
    ("Who has the highest share of his team's goals?", f"select player, goals * 100.0 / sum(goals) over (partition by team) as share_pct from player_seasons_ai where {LEAGUE} order by share_pct desc"),
    ("Hours played this season", f"select player, minutes / 60 as hours from player_seasons_ai where {LEAGUE} order by hours desc"),
    ("Average goals per 90 in the league", f"select avg(goals_per90) as average from player_seasons_ai where {LEAGUE}"),
    ("Most goals by a regular player", f"select player, goals from player_seasons_ai where {LEAGUE} and qualified_minutes order by goals desc"),
])
def test_questions_without_a_rate_ranking_have_no_cutoff(ask, question, sql):
    assert "cutoff_note" not in accepted(ask, question, sql)


def test_a_total_ranking_with_a_cutoff_is_caught(ask):
    rejected(ask, "Most goals", f"select player, goals from player_seasons_ai where {LEAGUE} and qualified_minutes order by goals desc", "remove the qualified filter")


@pytest.mark.parametrize("sql", [
    f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc limit 2",
    f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc, player limit 2",
    f"select player, goals from (select player, goals, row_number() over (order by goals desc) as n from player_seasons_ai where {LEAGUE}) r where n <= 2",
    PER90.replace("fetch first 10 rows with ties", "limit 2"),
])
def test_a_limit_that_drops_tied_players_is_caught(ask, sql):
    rejected(ask, "Best players", sql, "tied with the last row")


@pytest.mark.parametrize("sql", [
    "with n(name) as (values ('Star'), ('Cameo')) select player, goals from player_seasons_ai join n on n.name = player where {}",
    "(select player, goals from player_seasons_ai where {} order by goals desc fetch first 3 rows with ties)",
    "select t.x, (select sum(goals) from player_seasons_ai where {}) as goals from generate_series(1, 2) as t(x)",
    'select player as "Player Name", goals as "Total Goals" from player_seasons_ai where {} order by "Total Goals" desc',
])
def test_unusual_sql_is_not_rejected(ask, sql):
    accepted(ask, "Goals", sql.format(LEAGUE))


def test_a_limit_that_drops_no_tie_passes(ask):
    accepted(ask, "Most goals", f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc limit 1")
    accepted(ask, "Star's last 5 games", f"select match_date, goals from player_matches_ai where {LEAGUE} and player = 'Star' order by match_date desc limit 5")
    accepted(ask, "Star's best match for each player", f"select player, goals from (select player, goals, row_number() over (partition by player_id order by goals desc) as n from player_matches_ai where {LEAGUE}) r where n = 1 order by goals desc")


def test_duplicate_player_rows_are_caught(ask):
    rejected(ask, "Most goals this season", "select player, goals from player_seasons_ai where season = 2026 order by goals desc", "more than one row")
    accepted(ask, "Most goals this season", "select player, sum(goals) as goals from player_seasons_ai where season = 2026 group by player_id, player order by goals desc")
    accepted(ask, "Most goals this season", "select player, competition, goals from player_seasons_ai where season = 2026 order by goals desc")


TOTALS = f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc"


@pytest.mark.parametrize("question, sql, problem", [
    ("Top 5 scorers", TOTALS + " limit 1", "top 5"),
    ("Show me the top two scorers", TOTALS, "top 2"),
    ("Who has the most goals?", TOTALS.split(" order")[0], "Order the rows"),
    ("Star's goals season by season", "select player, goals from player_seasons_ai where player = 'Star' and competition = 'eng.1'", "one row per season"),
])
def test_a_wrong_shape_is_caught(ask, question, sql, problem):
    rejected(ask, question, sql, problem)


@pytest.mark.parametrize("question, sql", [
    ("Top 2 scorers", TOTALS + " fetch first 2 rows with ties"),
    ("Top 40 scorers", TOTALS + " limit 40"),
    ("Top 5 leagues: who has the most goals?", TOTALS + " limit 1"),
    ("Who has the most goals?", TOTALS),
    ("Who has scored against Blues?", TOTALS.split(" order")[0] + " and goals > 0"),
])
def test_a_fitting_shape_passes(ask, question, sql):
    accepted(ask, question, sql)


GOALS = "select player, sum(goals) as goals from player_seasons_ai where player = 'Star' and {} group by player"


@pytest.mark.parametrize("question, seasons", [
    ("Star's goals", "season = 2025"),
    ("Star's goals", "true"),
    ("Star's goals", "season in (2025, 2026)"),
    ("Star's goals last season", "season = 2026"),
    ("Star's goals in 2025/26", "season = 2026"),
    ("Star's goals this season compared with last season", "season = 2026"),
])
def test_a_season_the_question_does_not_ask_for_is_caught(ask, question, seasons):
    rejected(ask, question, GOALS.format(seasons), "The question is about")


@pytest.mark.parametrize("question, seasons", [
    ("Star's goals", "season = 2026"),
    ("Star's goals", "season >= 2026"),
    ("Star's goals last season", "season = 2025"),
    ("Star's goals last season", "season = 2026 - 1"),
    ("Star's goals in 2025-26", "season = 2025"),
    ("Star's goals since 2025/26", "season >= 2025"),
    ("Star's goals this season compared with last season", "season in (2025, 2026)"),
    ("Star's career goals", "true"),
    ("Star's goals across all seasons", "true"),
    ("Star's goals in 2025", "season = 2025"),
])
def test_a_season_that_fits_the_question_passes(ask, question, seasons):
    accepted(ask, question, GOALS.format(seasons))


def test_a_follow_up_keeps_the_previous_season(ask):
    previous = {"previous_question": "Star's assists last season"}
    accepted(ask, "And goals?", GOALS.format("season = 2025"), **previous)
    rejected(ask, "And goals?", GOALS.format("season = 2026"), "season = 2025", **previous)
    accepted(ask, "And this season?", GOALS.format("season = 2026"), **previous)


def test_a_date_window_needs_no_season(ask):
    accepted(ask, "Star's goals", "select sum(goals) as goals from player_matches_ai where player = 'Star' and match_date >= '2026-08-01'")


@pytest.mark.parametrize("sql, problem", [
    (f"select player, minutes * 2 as minutes, minutes * 200.0 / 90 as minutes_pct from player_matches_ai where {LEAGUE} and player = 'Star'", "minutes_pct"),
    (f"select a.player, sum(a.minutes) as minutes from player_matches_ai a cross join player_matches_ai b where a.season = 2026 and b.season = 2026 and a.player = 'Star' group by a.player_id, a.player", "120 minutes"),
])
def test_impossible_values_are_caught(ask, sql, problem):
    rejected(ask, "Star's minutes", sql, problem)


def test_real_minutes_pass(ask):
    accepted(ask, "Most minutes", f"select player, minutes, apps from player_seasons_ai where {LEAGUE} order by minutes desc")
    accepted(ask, "Most minutes", f"select player, sum(minutes) as minutes, count(*) as games from player_matches_ai where {LEAGUE} group by player_id, player order by minutes desc")
