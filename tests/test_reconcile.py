import pytest

from app import db, espn, reconcile, sync
from tests.test_sync import FIXTURES, MATCH_IDS, TODAY, conn, fake_espn, load, run_sync

RECONCILE = FIXTURES / "reconcile"
SCORERS = f"{espn.BASE}/eng.1/statistics"
STANDINGS = f"{espn.STANDINGS}/eng.1/standings"


@pytest.fixture
def synced(conn, fake_espn):
    fake_espn.responses[STANDINGS] = load(RECONCILE / "standings-eng.1.json")
    fake_espn.responses[SCORERS] = load(RECONCILE / "scorers-eng.1.json")
    run_sync(conn)
    return fake_espn


def test_a_matching_copy_has_no_differences(conn, synced):
    assert reconcile.mismatches(conn, "eng.1") == []


def test_a_deleted_match_is_named(conn, synced):
    conn.execute("delete from detailed_stats where match_id = %s", (MATCH_IDS[0],))
    conn.execute("delete from appearances where match_id = %s", (MATCH_IDS[0],))
    conn.execute("delete from matches where id = %s", (MATCH_IDS[0],))
    found = reconcile.mismatches(conn, "eng.1")
    assert any("played" in f for f in found)
    assert any("goals" in f for f in found)


def test_a_missing_scorer_credit_is_named(conn, synced):
    conn.execute("update appearances set stats = stats || '{\"totalGoals\": 0}' where player_id = '253989'")
    assert any("Erling Haaland goals: ESPN 4, ours 0" in f for f in reconcile.mismatches(conn, "eng.1"))


def test_a_scorer_espn_does_not_list_is_named(conn, synced):
    synced.responses[SCORERS]["stats"][0]["leaders"].pop(0)
    assert reconcile.mismatches(conn, "eng.1") == ["eng.1 Erling Haaland goals: not in ESPN's list, ours 4"]


def scored_last_night(conn, player_id, matches=1):
    conn.execute(
        """update matches set kickoff = now() - interval '8 hours'
           where id in (select match_id from appearances
                        where player_id = %s and (stats->>'totalGoals')::numeric > 0
                        order by match_id desc limit %s)""",
        (player_id, matches),
    )


def test_a_scorer_list_that_has_not_caught_up_with_last_night_is_not_named(conn, synced):
    scored_last_night(conn, "253989")
    synced.responses[SCORERS]["stats"][0]["leaders"][0]["value"] = 3
    assert reconcile.mismatches(conn, "eng.1") == []


def test_a_difference_bigger_than_last_nights_goals_is_named(conn, synced):
    scored_last_night(conn, "253989")
    synced.responses[SCORERS]["stats"][0]["leaders"][0]["value"] = 2
    assert any("Erling Haaland goals: ESPN 2, ours 4" in f for f in reconcile.mismatches(conn, "eng.1"))


def test_a_scorer_list_missing_a_player_only_because_of_last_night_is_not_named(conn, synced):
    scored_last_night(conn, "253989", matches=99)
    synced.responses[SCORERS]["stats"][0]["leaders"].pop(0)
    assert reconcile.mismatches(conn, "eng.1") == []


def moved_club_midseason(conn):
    conn.execute(
        """update appearances set team_id = (select id from teams where id <> appearances.team_id limit 1)
           where player_id = '253989' and match_id = (select min(match_id) from appearances where player_id = '253989')"""
    )


def test_a_scorer_who_changed_club_is_not_named_when_espn_leaves_him_out(conn, synced):
    moved_club_midseason(conn)
    synced.responses[SCORERS]["stats"][0]["leaders"].pop(0)
    assert reconcile.mismatches(conn, "eng.1") == []


def test_a_scorer_who_changed_club_is_not_named_when_espn_counts_fewer(conn, synced):
    moved_club_midseason(conn)
    synced.responses[SCORERS]["stats"][0]["leaders"][0]["value"] = 3
    assert reconcile.mismatches(conn, "eng.1") == []


def test_nightly_run_fails_and_names_the_difference(conn, synced):
    conn.execute("delete from detailed_stats where match_id = %s", (MATCH_IDS[0],))
    conn.execute("delete from appearances where match_id = %s", (MATCH_IDS[0],))
    conn.execute("delete from matches where id = %s", (MATCH_IDS[0],))
    with pytest.raises(RuntimeError, match="eng.1"):
        sync.reconcile_all(conn)


def test_a_competition_espn_cannot_be_asked_about_fails_the_run(conn, synced, monkeypatch):
    def failing(url):
        if "/ger.1/" in url:
            raise OSError("ESPN down")
        return synced(url)

    monkeypatch.setattr(espn, "get", failing)
    with pytest.raises(RuntimeError, match="ger.1: could not be checked"):
        sync.reconcile_all(conn)


def test_champions_league_knockout_matches_do_not_count_against_the_league_phase(conn):
    teams = [("1", "A"), ("2", "B")]
    for i, (kick, score) in enumerate([("2026-10-01T19:00Z", 1), ("2027-03-01T19:00Z", 3)]):
        match = {"id": str(i), "competition": "uefa.champions", "season": 2026, "kickoff": kick,
                 "home_team_id": "1", "away_team_id": "2", "home_score": score, "away_score": 0,
                 "home_shootout": None, "away_shootout": None}
        db.save_match(conn, match, teams, [])
    stats = {"gamesPlayed": "1", "wins": "1", "ties": "0", "losses": "0", "pointsFor": "1", "pointsAgainst": "0"}
    lost = {**stats, "wins": "0", "losses": "1", "pointsFor": "0", "pointsAgainst": "1"}
    db.save_standings(conn, "uefa.champions", {"season": 2026, "groups": [{"name": "overall", "rows": [
        {"team_id": "1", "team": "A", "stats": stats}, {"team_id": "2", "team": "B", "stats": lost}]}]})
    assert reconcile.table_mismatches(conn, "uefa.champions") == []
