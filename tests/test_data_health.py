from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from app import db
from app.main import app, get_conn, get_connect
from tests.test_admin import client, get, token

NOW = datetime.now(timezone.utc)


@pytest.fixture
def health(client, conn):
    app.dependency_overrides[get_connect] = lambda: lambda: nullcontext(conn)
    conn.execute("delete from sync_runs")
    db.save_detailed(conn, "401879233", {"1": {}})
    return client


def run(conn, kind, hours_ago, message=None):
    db.record_sync_run(conn, kind, NOW - timedelta(hours=hours_ago, minutes=5), NOW - timedelta(hours=hours_ago), message)


def page(client):
    response = get(client, "/api/admin/data-health")
    assert response.status_code == 200
    return response.json()


def test_data_health_shows_each_figure(health, conn):
    run(conn, "sync", 3)
    run(conn, "sync", 1, "Sync failed for esp.1, uefa.champions")
    run(conn, "correct", 20, "Reconciliation found differences:\neng.1 Arsenal won: ESPN 5, ours 4")
    run(conn, "correct", 44)
    run(conn, "export", 100)
    db.mark_synced(conn, NOW - timedelta(minutes=10))
    body = page(health)
    competitions = {c["competition"]: c for c in body["competitions"]}
    assert set(competitions) == {"eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions"}
    synced = {c: datetime.fromisoformat(v["last_synced"]) for c, v in competitions.items()}
    assert synced["eng.1"] == synced["ger.1"] == NOW - timedelta(hours=1)
    assert synced["esp.1"] == synced["uefa.champions"] == NOW - timedelta(hours=3)
    assert competitions["eng.1"]["backlog"] == 4
    assert competitions["esp.1"]["backlog"] == 0
    assert body["last_sync"]["passed"] is False
    assert body["last_sync"]["message"] == "Sync failed for esp.1, uefa.champions"
    assert body["last_correction"]["passed"] is False
    assert "eng.1 Arsenal won: ESPN 5, ours 4" in body["last_correction"]["message"]
    assert body["last_export"]["passed"] is True
    assert datetime.fromisoformat(body["last_export"]["finished"]) == NOW - timedelta(hours=100)
    assert 0 < body["database_bytes"] < body["database_limit_bytes"] == 500 * 1024 * 1024
    assert body["health"] == {"status": "ok"}


def test_no_runs_yet(health, conn):
    body = page(health)
    assert body["last_sync"] is None and body["last_correction"] is None and body["last_export"] is None
    assert all(c["last_synced"] is None for c in body["competitions"])


@pytest.mark.parametrize("synced", [None, NOW - timedelta(hours=4)])
def test_live_checks_match_the_health_endpoint(health, conn, synced):
    conn.execute("delete from sync_state")
    if synced:
        db.mark_synced(conn, synced)
    expected = health.get("/api/health").json()
    assert expected["status"] == "error"
    assert page(health)["health"] == expected


def test_database_error_shows_in_the_live_checks(health):
    def broken():
        raise psycopg.OperationalError("connection refused")

    app.dependency_overrides[get_connect] = lambda: broken
    app.dependency_overrides[get_conn] = broken
    assert page(health)["health"] == {"status": "error", "reason": "Database error"}


def test_data_health_needs_sign_in(health):
    assert get(health, "/api/admin/data-health", auth=token(email="someone@example.com")).status_code == 401
