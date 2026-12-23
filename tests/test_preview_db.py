import json
import os
import pathlib
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app import db, espn, names, preview_db
from app.main import app, get_client, get_conn, get_connect
from tests.stand_in import post_picking
from test_question_log import PricedAI

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def schema():
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    if conninfo_to_dict(os.environ["DATABASE_URL"]).get("host") not in ("localhost", "127.0.0.1"):
        pytest.skip("Preview role tests change a cluster-wide role, so they run only against a local database")
    name = f"test_preview_{uuid.uuid4().hex[:8]}"
    with db.connect() as conn:
        conn.execute(f"create schema {name}")
        conn.execute(f"set search_path to {name}")
        db.create_tables(conn)
        for f in FIXTURES.glob("*.json"):
            db.save_match(conn, *espn.parse_match(json.loads(f.read_text())))
        db.refresh_ai_views(conn)
        db.mark_synced(conn)
        db.save_examples(conn, [("Haaland goals last 5", {"headline": "5"})])
        conn.commit()
        db.create_login_role(conn, preview_db.ROLE, "test")
        preview_db.grant(conn, name)
        conn.commit()
    yield name
    with db.connect() as conn:
        conn.execute(f"drop schema {name} cascade")
        conn.commit()


def preview_connect(schema):
    url = make_conninfo(os.environ["DATABASE_URL"], user=preview_db.ROLE, password="test",
                        options=f"-c search_path={schema}")
    return lambda: psycopg.connect(url, prepare_threshold=None, row_factory=dict_row)


@pytest.fixture
def client(schema, monkeypatch):
    monkeypatch.setenv("VERCEL_ENV", "preview")
    connect = preview_connect(schema)

    def conn():
        with connect() as c:
            yield c

    app.dependency_overrides[get_conn] = conn
    app.dependency_overrides[get_connect] = lambda: connect
    app.dependency_overrides[get_client] = PricedAI
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def preview(schema):
    with preview_connect(schema)() as conn:
        yield conn


def test_preview_can_ask_and_its_question_is_marked(client, schema):
    body = post_picking(client, {"question": "Haaland goals last 5"}, headers={"x-forwarded-for": "203.0.113.7"}).json()
    assert body["headline"]
    with db.connect() as conn:
        row = conn.execute(f"select * from {schema}.questions where id = %s", (body["question_id"],)).fetchone()
    assert row["from_preview"] is True


def test_preview_can_flag_its_answer(client):
    body = post_picking(client, {"question": "Haaland goals last 5"}, headers={"x-forwarded-for": "203.0.113.8"}).json()
    assert client.post("/api/feedback", json={"question_id": body["question_id"]}).status_code == 200


def test_preview_can_read_examples_and_health(client):
    assert client.get("/api/examples").json()[0]["question"] == "Haaland goals last 5"
    assert client.get("/api/health").json() == {"status": "ok"}


def test_preview_can_read_the_names_to_suggest(client):
    names = client.get("/api/names").json()
    assert "Erling Haaland" in [name for _, name, *_ in names]


@pytest.mark.parametrize("statement", [
    "insert into teams values ('x', 'X')",
    "update matches set home_score = 9",
    "delete from matches",
    "update questions set verdict = 'wrong'",
    "delete from questions",
    "truncate asks",
    "insert into examples values (99, 'q', '{}')",
    "create table nope (id int)",
    "select trace from questions",
    "select * from sync_runs",
])
def test_preview_cannot_change_anything_else(preview, statement):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        preview.execute(statement)


def test_a_question_is_counted_and_lets_others_in_before_the_ai_is_called(schema, client):
    """The names are read first, on the same connection. That must not leave the count waiting, and locked, until the AI replies."""
    seen = []

    class WatchingAI(PricedAI):
        def create(self, **kwargs):
            with db.connect() as other:
                seen.append((other.execute("select pg_try_advisory_xact_lock(17) as free").fetchone()["free"], other.execute(f"select count(*) as n from {schema}.asks").fetchone()["n"]))
            raise RuntimeError("AI is down")

    app.dependency_overrides[get_client] = WatchingAI
    names.index = None
    with db.connect() as other:
        before = other.execute(f"select count(*) as n from {schema}.asks").fetchone()["n"]
    with pytest.raises(RuntimeError):
        client.post("/api/ask", json={"question": "Most underrated player?"})
    assert seen == [(True, before + 1)]
