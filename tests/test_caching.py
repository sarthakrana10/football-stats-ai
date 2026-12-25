import psycopg
import pytest
from fastapi.testclient import TestClient

from app import answer, db
from app.main import app, get_conn, get_connect

OPEN_TO_CACHES = {"/api/examples", "/api/names"}


@pytest.fixture
def client(conn):
    conn.execute("savepoint test_caching")
    app.dependency_overrides[get_conn] = lambda: conn
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_caching")


def test_visitors_get_a_kept_copy_while_a_new_one_is_fetched(client, conn):
    db.refresh_ai_views(conn)
    db.mark_synced(conn)
    answer.compute_examples(conn)
    examples, names = client.get("/api/examples"), client.get("/api/names")
    assert examples.json() and names.json()
    assert examples.headers["cache-control"] == "public, max-age=0, s-maxage=300, stale-while-revalidate=6900, stale-if-error=86400"
    assert names.headers["cache-control"] == "public, max-age=0, s-maxage=3600, stale-while-revalidate=86400, stale-if-error=86400"


@pytest.mark.parametrize("path", sorted(OPEN_TO_CACHES))
def test_an_empty_list_is_not_kept(client, conn, monkeypatch, path):
    monkeypatch.setattr(db, "examples", lambda conn: [])
    monkeypatch.setattr(db, "names", lambda conn: [])
    response = client.get(path)
    assert response.json() == []
    assert "cache-control" not in response.headers


@pytest.mark.parametrize("path", sorted(OPEN_TO_CACHES))
def test_an_error_is_not_kept(client, path):
    def down():
        raise psycopg.OperationalError("connection refused")

    app.dependency_overrides[get_conn] = down
    response = client.get(path)
    assert response.status_code == 500
    assert "cache-control" not in response.headers


def test_nothing_else_is_kept(client):
    def down():
        raise psycopg.OperationalError("connection refused")

    app.dependency_overrides[get_connect] = lambda: down
    calls = [(method, path.replace("{question_id}", "1")) for path, methods in app.openapi()["paths"].items() if path not in OPEN_TO_CACHES for method in methods]
    assert ("post", "/api/ask") in calls and ("get", "/api/admin/questions/1") in calls
    for method, path in calls:
        assert "cache-control" not in client.request(method, path).headers, path


def test_examples_are_replaced_all_at_once(conn):
    """The sync commits every statement by itself, and a half-written list must not be read and kept."""
    with db.connect() as own:
        own.autocommit = True
        own.execute("create temp table examples (position int, question text, answer jsonb)")
        db.save_examples(own, [("first", {}), ("second", {})])
        with pytest.raises(TypeError):
            db.save_examples(own, [("third", {}), ("fourth", object())])
        assert [e["question"] for e in db.examples(own)] == ["first", "second"]
