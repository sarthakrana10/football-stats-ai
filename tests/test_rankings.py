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
        app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: ai_db.run(ai_conn, sql, schema=schema, timeout_ms=timeout_ms)

        def post(question, *sqls, headline="Done", pick=NONE, repair="", **extra):
            ai.sent.clear()
            ai.requests = lambda q, previous: {**pick, "computed": [{"sql": s, "headline": headline} for s in sqls], "repair": repair}
            post.conn = conn
            conn.execute("delete from asks")
            return TestClient(app).post("/api/ask", json={"question": question, **extra}, headers={"x-forwarded-for": "203.0.113.30"}).json()

        post.problems = lambda: [json.loads(c).get("problem") for s, c in ai.sent if s == answer.COMPUTE][1:]
        post.repairs = lambda: [json.loads(c) for s, c in ai.sent if s == answer.FIX]
        yield post
        app.dependency_overrides.clear()
        conn.rollback()


def rejected(ask, question, sql, problem, **extra):
    assert ask(question, sql, **extra).get("message") == answer.COULDNT_VERIFY
    assert problem in ask.problems()[0]


def headline_rejected(ask, question, sql, **extra):
    """The headline is at fault, so the query is kept, and one that is still wrong after the repair is never shown."""
    assert ask(question, sql, **extra).get("message") == answer.COULDNT_VERIFY
    assert (ask.problems(), len(ask.repairs())) == ([], 1)


def accepted(ask, question, sql, **extra):
    body = ask(question, sql, **extra)
    assert (ask.problems(), ask.repairs()) == ([], [])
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
    PER_SHOT.replace("and qualified_shots", "and (qualified_shots or goals > 0)"),
    PER_SHOT.replace("and qualified_shots", "").replace("player,", "player, qualified_shots,"),
    BY_HAND.format(LEAGUE),
    f"select player, goals / nullif(shots, 0) as rate from player_seasons_ai where {LEAGUE} order by 2 desc nulls last",
    f"with r as (select player, goals, shots, goals * 1.0 / nullif(shots, 0) as x from player_seasons_ai where {LEAGUE}) select * from r order by x desc nulls last limit 5",
    f"select player, goals_per_shot from player_seasons_ai where {LEAGUE} and goals_per_shot = (select max(goals_per_shot) from player_seasons_ai where {LEAGUE})",
    f"select * from (select rank() over (order by goals_per_shot desc nulls last) as rank, player, goals, shots, goals_per_shot, qualified_shots from player_seasons_ai where {LEAGUE}) r where rank <= 10 and qualified_shots",
    f"select player, goals_per_shot from player_seasons_ai where {LEAGUE} and team in (select team from player_seasons_ai where player = 'Star') order by goals_per_shot desc nulls last",
])
def test_every_way_of_skipping_the_shots_cutoff_is_caught(ask, sql):
    rejected(ask, "Best finishers by goals per shot", sql, "add qualified_shots")


@pytest.mark.parametrize("sql", [
    BY_HAND.format(f"{LEAGUE} and {QUALIFIED_IN}"),
    f"with q as (select * from player_seasons_ai where {LEAGUE} and qualified_shots is true) select rank() over (order by goals_per_shot desc) as rank, player, goals, shots, goals_per_shot as rate from q order by 5 desc",
    f"select * from (select rank() over (order by goals_per_shot desc) as rank, player, goals, shots, round(goals_per_shot, 2) as rate from player_seasons_ai where {LEAGUE} and qualified_shots) r where rank <= 10 order by rank",
])
def test_every_sound_way_of_ranking_by_goals_per_shot_passes(ask, sql):
    body = accepted(ask, "Best finishers by goals per shot", sql)
    assert (body["proof"][0]["player"], body["proof"][0]["goals"], body["proof"][0]["shots"]) == ("Star", 9, 30)
    assert body["cutoff_note"] == "Qualified: 6 to 7+ shots (0.395 per squad game). 27 of 28 players."


def test_the_cutoff_note_has_no_count_when_the_ranking_mixes_seasons(ask):
    sql = ("select rank() over (order by b.goals_per90 - a.goals_per90 desc) as rank, b.player, b.goals, b.minutes, b.goals_per90 - a.goals_per90 as change "
           "from player_seasons_ai a join player_seasons_ai b on b.player_id = a.player_id and b.competition = a.competition "
           "where a.season = 2025 and b.season = 2026 and a.qualified_minutes and b.qualified_minutes order by change desc")
    body = accepted(ask, "Who improved his goals per 90 most this season compared with last season?", sql)
    assert body["cutoff_note"] == "Qualified: 30+ min per squad game."


def test_a_union_ranked_by_a_rate_without_the_cutoff_is_caught(ask):
    half = f"select player, goals_per_shot from player_seasons_ai where {LEAGUE}"
    rejected(ask, "Best goals per shot", f"{half} union all {half} order by goals_per_shot desc", "qualified filter")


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
    ("Who has beaten his xG by most?", f"select player, goals - shots * 0.1 as over from player_seasons_ai where {LEAGUE} order by over desc fetch first 1 rows with ties"),
    ("Cameo's goals per 90 in the Premier League", f"select player, goals_per90 from player_seasons_ai where {LEAGUE} and player = 'Cameo'"),
    ("Compare Star and Cameo by goals per 90", f"select player, goals_per90 from player_seasons_ai where {LEAGUE} and player in ('Star', 'Cameo') order by goals_per90 desc"),
    ("Star's best season by goals per 90", "select player, season, competition, goals_per90 from player_seasons_ai where player ilike 'star' order by goals_per90 desc limit 1"),
    ("Which team has the best goals per shot?", f"select team, sum(goals) / sum(shots) as rate from player_matches_ai where {LEAGUE} group by team order by rate desc"),
    ("Best goals per shot in a single match", f"select player, match_date, goals, shots, goals / shots as rate from player_matches_ai where {LEAGUE} and shots > 5 order by rate desc fetch first 5 rows with ties"),
    ("Star's goals season by season", "select season, sum(goals) as goals from player_seasons_ai where player = 'Star' group by season order by season"),
    ("Who has the highest share of his team's goals?", f"select player, goals * 100.0 / sum(goals) over (partition by team) as share_pct from player_seasons_ai where {LEAGUE} order by share_pct desc"),
    ("Hours played this season", f"select player, minutes / 60 as hours from player_seasons_ai where {LEAGUE} order by hours desc"),
    ("Most goals by a qualified player", f"select player, goals from player_seasons_ai where {LEAGUE} and qualified_minutes order by goals desc"),
])
def test_questions_without_a_rate_ranking_have_no_cutoff(ask, question, sql):
    assert "cutoff_note" not in accepted(ask, question, sql)


def test_a_total_ranking_with_a_cutoff_is_caught(ask):
    rejected(ask, "Most goals", f"select player, goals from player_seasons_ai where {LEAGUE} and qualified_minutes order by goals desc", "remove the qualified filter")


@pytest.mark.parametrize("sql", [
    f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc limit 2",
    f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc, player limit 2",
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
    accepted(ask, "Most goals this season in each competition", "select player, competition, goals from player_seasons_ai where season = 2026 order by goals desc")


TOTALS = f"select player, goals from player_seasons_ai where {LEAGUE} order by goals desc"


@pytest.mark.parametrize("question, sql, problem", [
    ("Top 5 scorers", TOTALS + " limit 1", "top 5"),
    ("Show me the top 2 scorers", TOTALS, "top 2"),
    ("Who has the most goals?", TOTALS.split(" order")[0], "Order the rows"),
    ("Star's goals season by season", "select player, goals from player_seasons_ai where player = 'Star' and competition = 'eng.1'", "one row per season"),
])
def test_a_wrong_shape_is_caught(ask, question, sql, problem):
    rejected(ask, question, sql, problem)


@pytest.mark.parametrize("question, sql", [
    ("Top 2 scorers", TOTALS + " fetch first 2 rows with ties"),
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
    ("Star's goals last season", "season = 2026"),
    ("Star's goals the season before last", "season = 2025"),
    ("Star's goals two seasons ago", "season = 2025"),
    ("Star's goals in 2025/26", "season = 2026"),
    ("Star's goals this season compared with last season", "season = 2026"),
])
def test_a_season_the_question_does_not_ask_for_is_caught(ask, question, seasons):
    rejected(ask, question, GOALS.format(seasons), "The question is about")


@pytest.mark.parametrize("question, seasons", [
    ("Star's goals", "season = 2026"),
    ("Star's goals last season", "season = 2025"),
    ("Star's goals last season and the season before last", "season in (2024, 2025)"),
    ("Star's goals last season", "season = 2026 - 1"),
    ("Star's goals since 2025/26", "season >= 2025"),
    ("Star's goals this season compared with last season", "season in (2025, 2026)"),
    ("Star's career goals", "true"),
    ("Star's goals in 2025", "season = 2025"),
])
def test_a_season_that_fits_the_question_passes(ask, question, seasons):
    accepted(ask, question, GOALS.format(seasons))


def test_season_words_are_left_alone_when_the_query_reads_more_than_one_season(ask):
    sql = ("select player, sum(case when season = 2026 then goals else 0 end) as now, sum(case when season < 2026 then goals else 0 end) as before "
           "from player_matches_ai where player = 'Star' group by player_id, player")
    body = ask("Is Star improving?", sql, headline="{1.now} this season, against {1.before} last season", repair="{1.now} now, {1.before} before")
    assert body["headline"] == "11 now, 4 before"


@pytest.mark.parametrize("words", ["the season before last", "two seasons ago", "the season before last season"])
def test_the_season_before_last_is_the_current_one_minus_two(ask, words):
    sql = f"select player, sum(goals) + 1 as goals from player_matches_ai where player = 'Star' and season = {{}} group by player"
    pick = {**NONE, "query": "player_season_stat", "player": "Star", "stat": "goals"}
    rejected(ask, f"Star's goals {words}", sql.format(2025), "season 2024", pick=pick, headline=f"{{1.goals}} {words}")


def test_a_follow_up_keeps_the_previous_season(ask):
    previous = {"previous_question": "Star's assists last season"}
    accepted(ask, "And goals?", GOALS.format("season = 2025"), **previous)
    rejected(ask, "And goals?", GOALS.format("season = 2026"), "about season 2025", **previous)
    accepted(ask, "And this season?", GOALS.format("season = 2026"), **previous)


def test_a_date_window_needs_no_season(ask):
    accepted(ask, "Star's goals", "select sum(goals) as goals from player_matches_ai where player = 'Star' and match_date >= '2026-08-01'")


@pytest.mark.parametrize("sql, problem", [
    (f"select player, match_date, minutes * 2 as minutes from player_matches_ai where {LEAGUE} and player = 'Star'", "impossible"),
    (f"select player, shots_on_target_pct * 4 as shots_on_target_pct from player_seasons_ai where {LEAGUE} and player = 'Star'", "impossible"),
    (f"select a.player, sum(a.minutes) as minutes from player_matches_ai a cross join player_matches_ai b where a.season = 2026 and b.season = 2026 and a.player = 'Star' group by a.player_id, a.player", "impossible"),
])
def test_impossible_values_are_caught(ask, sql, problem):
    rejected(ask, "Star's minutes", sql, problem)


def test_real_minutes_pass(ask):
    accepted(ask, "Most minutes", f"select player, minutes, apps from player_seasons_ai where {LEAGUE} order by minutes desc")
    accepted(ask, "Most minutes", f"select player, sum(minutes) as minutes, count(*) as games from player_matches_ai where {LEAGUE} group by player_id, player order by minutes desc")


PASSING = ("select rank() over (order by pass_completion_pct desc) as rank, player, accurate_passes, passes, pass_completion_pct from player_seasons_ai "
           f"where {LEAGUE} and qualified_minutes order by pass_completion_pct desc fetch first 10 rows with ties")
GOALS_OF_STAR = f"select player, goals from player_seasons_ai where {LEAGUE} and player = 'Star'"


def test_best_finisher_is_answered_as_goals_per_shot_and_says_so(ask):
    body = ask("Who is the best finisher in the Premier League?", TOTALS, PER_SHOT, headline="{1.player}: {1.goals_per_shot}")
    assert "goals_per_shot" in ask.problems()[0]
    assert body["headline"] == "Star: 0.3"
    assert body["assumptions"] == ["Season: 2026/27", "Best finisher = goals per shot", "Qualified: 6 to 7+ shots (0.395 per squad game)"]


@pytest.mark.parametrize("question, sql, label", [
    ("Best finishers", BY_HAND.format(f"{LEAGUE} and {QUALIFIED_IN}"), "Best finishers = goals per shot"),
    ("How clinical is Star?", f"select player, goals, shots, goals_per_shot from player_seasons_ai where {LEAGUE} and player = 'Star'", "Clinical = goals per shot"),
    ("Who is the best passer?", PASSING, "Best passer = pass completion %"),
    ("Which team is the most clinical?", f"select team, sum(goals) / sum(shots) as rate from player_matches_ai where {LEAGUE} group by team order by rate desc", "Most clinical = goals per shot"),
])
def test_an_everyday_word_is_labelled_with_the_stat_that_ran(ask, question, sql, label):
    assert label in accepted(ask, question, sql)["assumptions"]


def test_a_word_the_question_defines_itself_gets_no_label(ask):
    assert accepted(ask, "Best finishers by goals per 90", PER90)["assumptions"] == ["Season: 2026/27", "Qualified: 450 to 480+ min (30 per squad game)"]


def test_a_follow_up_keeps_the_everyday_word_only_while_its_stat_runs(ask):
    previous = {"previous_question": "Who is the best finisher?"}
    assert "Best finisher = goals per shot" in accepted(ask, "And the top 10?", PER_SHOT, **previous)["assumptions"]
    assert accepted(ask, "And most goals?", TOTALS, **previous)["assumptions"] == ["Season: 2026/27"]


@pytest.mark.parametrize("pick", [
    {**NONE, "rephrasings": ["Top 10 scorers", "Top 10 assists"]},
    {**NONE, "query": "top_players", "stat": "goals", "competition": "eng.1", "limit": 10},
])
def test_an_everyday_word_is_never_declined_or_given_another_stat(ask, pick):
    body = accepted(ask, "Who is the best finisher in the Premier League?", PER_SHOT, pick=pick)
    assert body["answer_type"] == "computed"


def test_a_past_season_never_gets_this_seasons_verified_answer(ask):
    pick = {**NONE, "query": "player_season_stat", "player": "Star", "stat": "goals"}
    assert accepted(ask, "Star's goals last season", GOALS_OF_STAR.replace("2026", "2025"), pick=pick)["proof"][0]["goals"] == 4


def test_defaults_are_labelled_only_when_the_question_leaves_them_out(ask):
    assert accepted(ask, "Star's Premier League goals", GOALS_OF_STAR)["assumptions"] == ["Season: 2026/27"]
    assert accepted(ask, "Star's Premier League goals this season", GOALS_OF_STAR)["assumptions"] == []
    assert accepted(ask, "Star's goals this season", GOALS.format("season = 2026"))["assumptions"] == ["All competitions"]


NOTE = "The data has goals per 90 from 2026/27 on, so this uses 2026/27 only."


@pytest.mark.parametrize("question", ["Best goals per 90 last season", "Best goals per 90 in 2025/26", "Best goals per 90 in 2025", "Best goals per 90 ever"])
def test_a_per_90_question_before_coverage_gets_the_first_covered_season_and_a_note(ask, question):
    body = accepted(ask, question, PER90, headline="{1.player}: {1.goals_per90}")
    assert (body["headline"], body["coverage_note"]) == ("Star: 0.9", NOTE)


def test_a_stat_read_before_its_first_season_is_retried(ask):
    body = ask("Best goals per 90 last season", PER90.replace("2026", "2025"), PER90)
    assert "season 2026" in ask.problems()[0]
    assert body["coverage_note"] == NOTE


def test_a_fallback_headline_cannot_name_the_season_it_left(ask):
    question = "Best goals per 90 last season (2025/26)"
    headline_rejected(ask, question, PER90, headline="Best in 2025/26: {1.player}")
    assert accepted(ask, question, PER90, headline="Best last season: {1.player}")["headline"] == "Best in 2026/27: Star"


def test_a_per_90_question_answered_without_per_90_says_so(ask):
    body = accepted(ask, "Star's goals per 90 last season", GOALS_OF_STAR.replace("2026", "2025"))
    assert body["coverage_note"] == "The data has goals per 90 from 2026/27 on, so this has none for earlier seasons."


def test_covered_questions_have_no_coverage_note(ask):
    assert "coverage_note" not in accepted(ask, "Best goals per 90 this season", PER90)
    assert "coverage_note" not in accepted(ask, "Star's goals last season", GOALS.format("season = 2025"))


def test_per_90_and_a_league_name_are_not_typed_numbers(ask):
    assert accepted(ask, "Best goals per 90", PER90, headline="{1.player} leads Ligue 1 per 90")["headline"] == "Star leads Ligue 1 per 90"
    headline_rejected(ask, "Best goals per 90", PER90, headline="{1.player} has 9 goals per 90")


TWINS = f"select {{}}player, goals from player_seasons_ai where {LEAGUE} and goals = 5 order by goals desc fetch first 10 rows with ties"


@pytest.mark.parametrize("rank", ["", "rank() over (order by goals desc) as rank, "])
def test_a_headline_naming_one_of_several_tied_for_first_is_caught(ask, rank):
    headline_rejected(ask, "Most goals in the Premier League", TWINS.format(rank), headline="{1.player} leads with {1.goals}")
    headline_rejected(ask, "Most goals in the Premier League", TWINS.format(rank), headline="{1.player} is tied for the lead with {1.goals}")
    accepted(ask, "Most goals in the Premier League", TWINS.format(rank), headline="{1.player} and {2.player} lead with {1.goals}")


def test_a_question_about_one_opponent_covers_every_season_and_says_so(ask):
    sql = "select player, sum(goals) as goals from player_matches_ai where player = 'Star' and opponent = 'Blues' group by player_id, player"
    body = accepted(ask, "How many goals has Star scored against Blues?", sql)
    assert body["proof"] == [{"player": "Star", "goals": 13}]
    assert "Seasons: 2022/23 to 2026/27" in body["assumptions"]
    rejected(ask, "How many goals has Star scored against Blues this season?", sql, "season 2026")


def test_competitions_are_shown_by_name(ask):
    sql = "select player, competition, goals from player_seasons_ai where player = 'Star' and season = 2026 order by goals desc"
    body = accepted(ask, "Star's goals by competition", sql, headline="{1.player} in the {1.competition}: {1.goals}")
    assert body["headline"] == "Star in the Premier League: 9"
    assert [r["competition"] for r in body["proof"]] == ["Premier League", "Champions League"]


def test_a_headline_that_counts_rows_from_zero_is_read_as_such(ask):
    body = accepted(ask, "Most goals in the Premier League", TWINS.format(""), headline="{0.player} and {1.player} lead with {0.goals}")
    assert sorted(body["headline"].removesuffix(" lead with 5").split(" and ")) == ["Twin One", "Twin Two"]


STAR = "select player, sum({}) as {} from player_matches_ai where player = 'Star'{} group by player_id, player"


def test_a_short_season_name_is_read_as_that_season(ask):
    accepted(ask, "How many goals did Star score in 25/26?", STAR.format("goals", "goals", " and season = 2025"), headline="{1.goals} in 25/26")
    rejected(ask, "How many goals did Star score in 25/26?", STAR.format("goals", "goals", " and season = 2026"), "season 2025")


def test_the_seasons_label_matches_what_ran(ask):
    body = accepted(ask, "Star's shots against Blues", STAR.format("shots", "shots", " and opponent = 'Blues'"))
    assert "Season: 2026/27" in body["assumptions"] and "from 2026/27 on" in body["coverage_note"]
    body = accepted(ask, "Star's goals against Blues", STAR.format("goals", "goals", " and opponent = 'Blues' and season >= 2026"))
    assert not [a for a in body["assumptions"] if a.startswith("Seasons")]


@pytest.mark.parametrize("question", ["Star's career goals", "Star's goals since 2015"])
def test_a_question_reaching_past_the_data_says_what_is_covered(ask, question):
    assert accepted(ask, question, STAR.format("goals", "goals", ""))["coverage_note"] == "The data covers 2022/23 to 2026/27 only."


def test_an_extra_column_never_moves_a_total_to_another_season(ask):
    sql = "select player, goals, minutes from player_seasons_ai where competition = 'eng.1' and season = 2026 order by goals desc fetch first 1 rows with ties"
    rejected(ask, "Most goals in the Premier League last season", sql, "season 2025")


def test_a_tie_is_caught_whatever_the_headline_quotes(ask):
    sql = TWINS.format("").replace("player, goals", "player, goals, apps")
    headline_rejected(ask, "Most goals in the Premier League", sql, headline="{1.player} has the most goals")
    headline_rejected(ask, "Most goals in the Premier League", sql, headline="{1.player} and {2.player} are the only leaders")


def test_first_in_each_group_is_not_a_tie(ask):
    sql = (f"select * from (select rank() over (partition by team order by goals desc) as rank, player, team, goals from player_seasons_ai where {LEAGUE}) r "
           "where rank = 1 and player in (select player from player_seasons_ai where player = 'Star' or player = 'Filler 01') order by team desc")
    accepted(ask, "Most goals in each team", sql, headline="{1.player} leads {1.team}")


def test_sound_answers_are_not_rejected(ask):
    accepted(ask, "Star's minutes by month this season", "select player, date_trunc('month', match_date) as month, sum(minutes) as minutes from player_matches_ai "
             f"where player = 'Star' and {LEAGUE} group by player, date_trunc('month', match_date)")
    accepted(ask, "How many times has Star scored two or more goals this season?",
             f"select count(*) as games from player_matches_ai where player = 'Star' and {LEAGUE} and goals >= 2", headline="Two or more goals {1.games} times")
    accepted(ask, "Star's goals since 1 October 2026", STAR.format("goals", "goals", " and match_date >= '2026-08-01'"), headline="{1.goals} since 1 October 2026")
    accepted(ask, "Who has the fewest goals in the Premier League?",
             f"select player, goals from player_seasons_ai where {LEAGUE} and goals = (select min(goals) from player_seasons_ai where {LEAGUE})", headline="{1.player} is tied")


def test_a_season_total_is_not_split_by_competition_unasked(ask):
    split = "select player, competition, goals from player_seasons_ai where player = 'Star' and season = 2026 order by goals desc"
    rejected(ask, "Star's goals this season", split, "add up every competition")
    rejected(ask, "Star's goals by season", "select season, competition, sum(goals) as goals from player_seasons_ai where player = 'Star' group by season, competition", "add up every competition")
    accepted(ask, "Star's goals this season in each competition", split)
    accepted(ask, "And goals?", split, previous_question="Star's assists by competition")


@pytest.mark.parametrize("pick", [
    {**NONE, "query": "top_players", "stat": "shots_on_target", "competition": "eng.1"},
    {**NONE, "query": "player_comparison", "player": "Star", "opponent": "Cameo", "stat": "shots_on_target"},
    {**NONE, "rephrasings": ["Top scorers in the Premier League", "Top assist providers in the Premier League"]},
])
def test_a_ranking_by_a_recorded_stat_is_never_a_dead_end(ask, pick):
    sql = f"select player, shots_on_target from player_seasons_ai where {LEAGUE} order by shots_on_target desc fetch first 1 rows with ties"
    assert accepted(ask, "Most shots on target in the Premier League", sql, pick=pick)["proof"] == [{"player": "Star", "shots_on_target": 9}]


def test_the_proof_leaves_out_the_player_id(ask):
    body = accepted(ask, "Star's goals this season", "select player_id, player, sum(goals) as goals from player_seasons_ai where player = 'Star' and season = 2026 group by player_id, player")
    assert body["proof"] == [{"player": "Star", "goals": 11}]


@pytest.mark.parametrize("question,headline", [
    ("Which players hit 20+ league goals in at least two separate seasons in the top 5 leagues?", "Players with 20+ goals in at least two seasons in the top five leagues"),
    ("How many games have Reds won by exactly one goal?", "Reds won {1.goals} games by exactly one goal"),
    ("Which team had the most red cards?", "{1.team} led the top-five leagues in games where one of their players was sent off"),
    ("How many 0-0 draws were there?", "{1.goals} 0-0 draws"),
    ("Who has the most goals since 2022/23?", "Most goals since the 2022 season"),
    ("Who has the most own goals since the 2022/23 season began?", "Most own goals since 2022/23"),
    ("Teams in all four seasons from 2022/23 to 2025/26", "Across the four seasons from 2022/23 to 2025/26"),
])
def test_a_number_that_sets_the_terms_of_the_question_can_be_repeated(question, headline):
    assert answer.typed_numbers(headline, question, range(2022, 2027)) == set()


@pytest.mark.parametrize("question,headline", [
    ("Did Star score at least 20 goals?", "Yes, Star scored 20 goals"),
    ("Did Star score 20 goals?", "Yes, Star scored more than 20 goals"),
    ("Who has 20+ goals?", "Star has 30+ goals"),
])
def test_a_number_that_claims_a_result_is_still_typed(question, headline):
    assert answer.typed_numbers(headline, question, range(2022, 2027))


@pytest.mark.parametrize("question", ["Star's goals since 2025/26", "Star's goals from 2024/25 to 2026/27", "Star's goals since the start of the 2025/26 season"])
def test_a_range_of_seasons_is_not_read_as_its_first_season(ask, question):
    accepted(ask, question, "select sum(goals) as goals from player_matches_ai where player = 'Star' and season >= 2025")


def test_goals_from_a_team_in_one_season_still_needs_that_season(ask):
    rejected(ask, "Goals from Star in 2025/26", GOALS_OF_STAR, "season 2025")


def test_an_all_time_question_is_not_narrowed_to_this_season(ask):
    rejected(ask, "Most goals in Premier League history", GOALS.format("season = 2026"), "every season")
    headline_rejected(ask, "Most goals in Premier League history", GOALS.format("season >= 2022"), headline="Most goals in history")


@pytest.mark.parametrize("headline, shown", [
    ("{1.goals} this season", "4 in 2025/26"),
    ("In this season, {1.goals}", "In 2025/26, 4"),
    ("This season's goals: {1.goals}", "2025/26's goals: 4"),
    ("{1.goals} last season", "4 last season"),
])
def test_code_names_the_season_the_query_read(ask, headline, shown):
    assert accepted(ask, "Star's goals in 2025/26", GOALS_OF_STAR.replace("2026", "2025"), headline=headline)["headline"] == shown


def test_a_team_total_is_not_read_from_a_players_latest_team(ask):
    sql = "select player, sum(goals) as goals from {} where season = 2026 and team = 'Reds' group by player_id, player order by goals desc, player"
    rejected(ask, "Most goals for Reds this season", sql.format("player_seasons_ai"), "latest team")
    accepted(ask, "Most goals for Reds this season", sql.format("player_matches_ai"))


def test_players_with_no_value_do_not_lead_a_ranking(ask):
    goals = "select player, case when player = 'Star' then null else goals end as goals from player_seasons_ai where competition = 'eng.1' and season = 2026"
    sql = f"select player, goals from ({goals}) t order by goals desc"
    rejected(ask, "Most goals in the Premier League", sql, "no value", headline="{1.player}")
    assert "tie" not in ask.problems()[0]
    accepted(ask, "Most goals in the Premier League", f"select player, goals from ({goals}) t where goals is not null order by goals desc", headline="Twins are tied")


def test_a_tied_team_run_is_not_given_to_one_team(ask):
    sql = ("with t as (select team, count(*) as run from (select distinct match_id, team from player_matches_ai where season = 2026) m group by team), "
           "l as (select team, 1 as run, sum(run) over (partition by team) as s from t) select rank() over (order by run desc) as rank, team, run from l order by run desc")
    question = "Which team has the longest unbeaten run this season?"
    headline_rejected(ask, question, sql, headline="{1.team}: {1.run}", repair="{1.team} lead with {1.run}")
    body = ask(question, sql, headline="{1.team}: {1.run}", repair="{1.team} and {2.team} lead with {1.run}")
    assert sorted(body["headline"].removesuffix(" lead with 1").split(" and ")) == sorted(r["team"] for r in body["proof"][:2])


def test_a_headline_fault_keeps_the_query_and_shows_the_ai_the_rows(ask):
    body = ask("Most goals in the Premier League", TWINS.format(""), headline="{1.player} leads", repair="{1.player} and {2.player} lead with {1.goals}")
    assert sorted(body["headline"].removesuffix(" lead with 5").split(" and ")) == ["Twin One", "Twin Two"]
    [sent] = ask.repairs()
    assert sent["question"] == "Most goals in the Premier League"
    assert sent["seasons"] == ["2026/27"]
    assert sorted(sent["rows"], key=lambda r: r["player"]) == [{"player": "Twin One", "goals": 5}, {"player": "Twin Two", "goals": 5}]
    trace = ask.conn.execute("select trace from questions where id = %s", (body["question_id"],)).fetchone()["trace"]
    assert [c["step"] for c in trace["calls"]] == ["find", "pick", "compute", "repair"]
    assert {"ms", "input_tokens", "output_tokens", "cost_usd"} <= set(trace["calls"][-1])
    assert trace["sql"] == TWINS.format("")


def test_a_repair_sees_at_most_twelve_rows(ask):
    ask("Most goals in the Premier League", TOTALS, headline="{1.player} has 9", repair="{1.player} has {1.goals}")
    assert len(ask.repairs()[0]["rows"]) == 12


def test_a_query_fault_comes_before_a_headline_fault(ask):
    body = ask("Star's goals last season", GOALS.format("season = 2026"), GOALS.format("season = 2025"), headline="{1.goals} goals")
    assert (body["headline"], ask.repairs()) == ("4 goals", [])
    ask("Star's goals last season", GOALS.format("season = 2026"), GOALS.format("season = 2025"), headline="9 goals", repair="{1.goals} goals")
    assert (len(ask.problems()), len(ask.repairs())) == (1, 1)


@pytest.mark.parametrize("repair", ["", "Star has 9", "{1.player} has {1.nothing}", "Star has {goals}", "{1.player} has {{1.goals}}"])
def test_a_failed_repair_never_shows_the_rows(ask, repair):
    headline_rejected(ask, "Most goals in the Premier League", TOTALS, headline="Star has 9", repair=repair)


def test_a_badly_written_placeholder_is_fixed_without_the_ai(ask):
    assert accepted(ask, "Star's goals this season", GOALS_OF_STAR, headline="{row.player} has {row.goals}")["headline"] == "Star has 9"


def test_no_curly_bracket_from_the_rows_reaches_the_headline(ask):
    headline_rejected(ask, "Star's goals this season", f"select '{{Star}}' as player, goals from player_seasons_ai where {LEAGUE} and player = 'Star'", headline="{1.player}: {1.goals}")


def test_two_of_three_tied_players_are_not_enough(ask):
    sql = f"select player, goals from player_seasons_ai where {LEAGUE} and player in ('Filler 01', 'Filler 02', 'Filler 03') order by goals desc"
    headline_rejected(ask, "Most goals", sql, headline="{1.player} and {2.player} lead")
    accepted(ask, "Most goals", sql, headline="{1.player}, {2.player} and {3.player} lead")
    many = TOTALS.replace(" order", " and goals = 1 order")
    headline_rejected(ask, "Most goals", many, headline="{1.player} leads")
    accepted(ask, "Most goals", many, headline="{1.player} is one of many tied on {1.goals}")


@pytest.mark.parametrize("question, headline", [("Goals against the top 6", "Against the top six"), ("Goals in the last five games", "In the last 5 games")])
def test_a_phrase_can_be_repeated_in_words_or_digits(question, headline):
    assert answer.typed_numbers(headline, question, range(2022, 2027)) == set()
