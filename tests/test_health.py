from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app, get_client, get_connect


def no_ai():
    raise AssertionError("health must not call the AI")


@pytest.fixture
def health(conn):
    conn.execute("savepoint test_health")
    app.dependency_overrides[get_connect] = lambda: lambda: nullcontext(conn)
    app.dependency_overrides[get_client] = no_ai
    yield TestClient(app)
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_health")


def asks(conn):
    return conn.execute("select count(*) as n from asks").fetchone()["n"]


def test_healthy_database_and_recent_sync(health, conn):
    db.mark_synced(conn, datetime.now(timezone.utc) - timedelta(hours=2, minutes=59))
    before = asks(conn)
    response = health.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert asks(conn) == before


def test_old_sync_is_unhealthy(health, conn):
    db.mark_synced(conn, datetime.now(timezone.utc) - timedelta(hours=3, minutes=1))
    response = health.get("/api/health")
    assert response.status_code == 503
    assert response.json()["reason"].startswith("Last sync was at ")


def test_never_synced_is_unhealthy(health, conn):
    conn.execute("delete from sync_state")
    response = health.get("/api/health")
    assert response.status_code == 503
    assert response.json()["reason"] == "No sync has run yet"


def test_database_error_is_unhealthy(health):
    def broken():
        raise psycopg.OperationalError("connection refused")

    app.dependency_overrides[get_connect] = lambda: broken
    response = health.get("/api/health")
    assert response.status_code == 503
    assert response.json()["reason"] == "Database error: connection refused"
