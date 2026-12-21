import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app, get_conn, get_password_token, get_user_email, password_token, user_email

OWNER = "owner@example.com"
PASSWORD = "right-password"


def token(email=OWNER):
    return f"signed in as {email}"


def stand_in_user_email(token):
    return token.removeprefix("signed in as ") if token.startswith("signed in as ") else None


@pytest.fixture
def client(conn, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", OWNER)
    conn.execute("savepoint test_admin")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_password_token] = lambda: lambda email, password: token(email) if password == PASSWORD else None
    app.dependency_overrides[get_user_email] = lambda: stand_in_user_email
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_admin")


def get(client, path, auth=None, **params):
    headers = {"authorization": f"Bearer {auth if auth is not None else token()}"}
    return client.get(path, params=params, headers=headers)


def test_the_owner_signs_in_with_the_right_password(client):
    response = client.post("/api/admin/sign-in", json={"email": " Owner@Example.com ", "password": PASSWORD})
    assert response.status_code == 200
    assert get(client, "/api/admin/questions", auth=response.json()["token"]).status_code == 200


@pytest.mark.parametrize("email, password", [(OWNER, "wrong"), (OWNER, ""), ("someone@example.com", PASSWORD), ("", PASSWORD)])
def test_a_wrong_email_or_password_is_refused_the_same_way(client, email, password):
    response = client.post("/api/admin/sign-in", json={"email": email, "password": password})
    assert (response.status_code, response.json()) == (403, {"detail": "Wrong email or password"})


@pytest.mark.parametrize("bad", [
    "",
    "not-a-token",
    token(email="someone@example.com"),
])
def test_admin_routes_refuse_a_missing_or_wrong_token(client, bad):
    for path in ("/api/admin/questions", "/api/admin/questions/1"):
        assert get(client, path, auth=bad).status_code == 401
    assert client.get("/api/admin/questions").status_code == 401


@pytest.fixture
def supabase(monkeypatch):
    seen, reply = [], {}

    class Supabase(BaseHTTPRequestHandler):
        def do_GET(self):
            sent = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            seen.append((self.command, self.path, self.headers["apikey"], self.headers["Authorization"], json.loads(sent or "null")))
            self.send_response(reply["status"])
            self.end_headers()
            self.wfile.write(json.dumps(reply["body"]).encode())

        do_POST = do_GET

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Supabase) as server:
        monkeypatch.setenv("SUPABASE_URL", f"http://127.0.0.1:{server.server_port}/")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "public-key")

        def answers(status, body):
            reply.update(status=status, body=body)
            threading.Thread(target=server.handle_request).start()
            return seen

        yield answers


@pytest.mark.parametrize("status, body, email", [
    (200, {"email": OWNER}, OWNER),
    (200, {"id": "no email"}, None),
    (401, {"msg": "invalid JWT"}, None),
    (403, {"msg": "session not found"}, None),
])
def test_supabase_says_whose_token_it_is(supabase, status, body, email):
    seen = supabase(status, body)
    assert user_email("abc") == email
    assert seen == [("GET", "/auth/v1/user", "public-key", "Bearer abc", None)]


@pytest.mark.parametrize("status, body, token", [
    (200, {"access_token": "abc"}, "abc"),
    (400, {"error_code": "invalid_credentials"}, None),
])
def test_supabase_checks_the_password(supabase, status, body, token):
    seen = supabase(status, body)
    assert password_token(OWNER, PASSWORD) == token
    assert seen == [("POST", "/auth/v1/token?grant_type=password", "public-key", None, {"email": OWNER, "password": PASSWORD})]


def test_admin_routes_refuse_everyone_when_no_owner_is_set(client, monkeypatch):
    monkeypatch.delenv("ADMIN_EMAIL")
    assert get(client, "/api/admin/questions", auth=token(email="")).status_code == 401
    assert client.post("/api/admin/sign-in", json={"email": "", "password": PASSWORD}).status_code == 403


def save(conn, question, status="answered", days_ago=0, **extra):
    return db.save_question(conn, {
        "asked_at": datetime.now(timezone.utc) - timedelta(days=days_ago),
        "question": question,
        "answer_status": status,
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_tokens": 0,
        "cost_usd": 0.001,
        "time_taken_ms": 5,
        "prompt_version": "v1",
        "from_preview": False,
        "trace": {"calls": [], "request": None, "error": None, "answer": None},
        **extra,
    })


@pytest.fixture
def questions(conn):
    save(conn, "old flagged", days_ago=3, flagged=True, answer_type="verified")
    save(conn, "fine", days_ago=2, answer_type="verified", verdict="correct")
    save(conn, "unsure", "couldn't verify", days_ago=1, answer_type="computed")
    save(conn, "opinion", "declined", answer_type="declined", verdict="wrong")
    save(conn, "crash", "errored")


def listed(client, **params):
    response = get(client, "/api/admin/questions", **params)
    assert response.status_code == 200
    return [q["question"] for q in response.json()]


def test_the_list_defaults_to_needs_review_newest_first(client, questions):
    assert listed(client) == ["crash", "unsure", "old flagged"]


def test_the_list_rows_show_status_type_verdict_flag_and_cost(client, questions):
    [row] = [q for q in get(client, "/api/admin/questions", status="all").json() if q["question"] == "fine"]
    assert row["answer_status"] == "answered"
    assert row["answer_type"] == "verified"
    assert row["verdict"] == "correct"
    assert row["flagged"] is False
    assert row["cost_usd"] == 0.001
    assert row["asked_at"]
    assert "trace" not in row


def test_each_filter_works(client, questions):
    assert listed(client, status="all") == ["crash", "opinion", "unsure", "fine", "old flagged"]
    assert listed(client, status="declined") == ["opinion"]
    assert listed(client, status="all", type="verified") == ["fine", "old flagged"]
    assert listed(client, status="all", verdict="wrong") == ["opinion"]
    assert listed(client, status="all", verdict="none") == ["crash", "unsure", "old flagged"]
    today = datetime.now(timezone.utc).date()
    assert listed(client, status="all", since=str(today - timedelta(days=2)), until=str(today - timedelta(days=1))) == ["unsure", "fine"]


def test_the_detail_view_shows_the_whole_trace(client, conn):
    trace = {
        "calls": [{"step": "interpret", "model": "m", "input_tokens": 10, "output_tokens": 2, "cost_usd": 0.0001}],
        "request": {"query": "player_recent_form", "player": "Haaland"},
        "error": "RuntimeError('AI is down')",
        "answer": {"headline": "Haaland scored 4", "read_as": "Haaland's goals in his last 5 games"},
        "sql": "select 1",
    }
    asked = save(conn, "Haaland goals last 5", "errored", trace=trace)
    response = get(client, f"/api/admin/questions/{asked}")
    assert response.status_code == 200
    body = response.json()
    assert body["question"] == "Haaland goals last 5"
    assert body["trace"] == trace


def test_the_detail_view_of_an_unknown_question_is_not_found(client):
    assert get(client, "/api/admin/questions/999999").status_code == 404


def test_the_overview_shows_the_tiles_and_chart_without_preview_rows(client, conn):
    save(conn, "today ok")
    save(conn, "today flagged", flagged=True, cost_usd=0.01)
    save(conn, "crash", "errored", days_ago=2)
    save(conn, "opinion", "declined", days_ago=6)
    save(conn, "last week", days_ago=10, cost_usd=0.1)
    save(conn, "preview", "errored", from_preview=True, cost_usd=5)
    db.mark_synced(conn, datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc))
    body = get(client, "/api/admin/overview").json()
    assert body["questions_7d"] == 4
    assert body["answered_pct"] == 50
    assert body["needs_review"] == 2
    assert body["spend"] == {"today": 0.011, "week": 0.013, "total": 0.113}
    assert body["last_sync"].startswith("2026-01-02T03:04")
    days = body["days"]
    assert len(days) == 30
    today = str(datetime.now(timezone.utc).date())
    assert days[-1] == {"day": today, "answered": 2, "declined": 0, "couldn't verify": 0, "no data": 0, "errored": 0}
    assert days[-3]["errored"] == 1
    assert days[-11]["answered"] == 1
    assert sum(sum(v for k, v in d.items() if k != "day") for d in days) == 5


def test_the_overview_needs_sign_in(client):
    assert get(client, "/api/admin/overview", auth="").status_code == 401


def post(client, path, json=None, auth=None):
    return client.post(path, json=json, headers={"authorization": f"Bearer {auth if auth is not None else token()}"})


@pytest.mark.parametrize("verdict", ["correct", "wrong"])
def test_the_owner_sets_a_verdict_with_a_note(client, conn, verdict):
    asked = save(conn, "Haaland goals last 5")
    assert post(client, f"/api/admin/questions/{asked}/verdict", {"verdict": verdict, "note": "checked ESPN"}).status_code == 200
    body = get(client, f"/api/admin/questions/{asked}").json()
    assert (body["verdict"], body["verdict_note"]) == (verdict, "checked ESPN")
    assert listed(client, status="all", verdict=verdict) == ["Haaland goals last 5"]


def test_a_verdict_note_is_optional(client, conn):
    asked = save(conn, "Haaland goals last 5")
    assert post(client, f"/api/admin/questions/{asked}/verdict", {"verdict": "wrong"}).status_code == 200
    body = get(client, f"/api/admin/questions/{asked}").json()
    assert (body["verdict"], body["verdict_note"]) == ("wrong", None)


def test_clear_flag_removes_it_from_needs_review(client, conn):
    asked = save(conn, "flagged one", flagged=True)
    assert listed(client) == ["flagged one"]
    assert post(client, f"/api/admin/questions/{asked}/clear-flag").status_code == 200
    assert listed(client) == []
    assert get(client, f"/api/admin/questions/{asked}").json()["flagged"] is False


def test_actions_on_an_unknown_question_are_not_found(client):
    assert post(client, "/api/admin/questions/999999/verdict", {"verdict": "correct"}).status_code == 404
    assert post(client, "/api/admin/questions/999999/clear-flag").status_code == 404


def test_only_the_owner_can_act(client, conn):
    asked = save(conn, "flagged one", flagged=True)
    for path, body in ((f"/api/admin/questions/{asked}/verdict", {"verdict": "correct"}), (f"/api/admin/questions/{asked}/clear-flag", None)):
        assert post(client, path, body, auth=token(email="someone@example.com")).status_code == 401
    row = get(client, f"/api/admin/questions/{asked}").json()
    assert (row["verdict"], row["flagged"]) == (None, True)


def test_a_verdict_must_be_correct_or_wrong(client, conn):
    asked = save(conn, "q")
    assert post(client, f"/api/admin/questions/{asked}/verdict", {"verdict": "maybe"}).status_code == 422


def test_a_question_with_a_verdict_no_longer_needs_review(client, conn):
    flagged = save(conn, "flagged one", flagged=True)
    unsure = save(conn, "unsure", "couldn't verify")
    crash = save(conn, "crash", "errored")
    assert get(client, "/api/admin/overview").json()["needs_review"] == 3
    post(client, f"/api/admin/questions/{flagged}/verdict", {"verdict": "correct"})
    post(client, f"/api/admin/questions/{unsure}/clear-flag")
    post(client, f"/api/admin/questions/{unsure}/verdict", {"verdict": "wrong"})
    assert listed(client) == ["crash"]
    assert get(client, "/api/admin/overview").json()["needs_review"] == 1
    post(client, f"/api/admin/questions/{crash}/verdict", {"verdict": "wrong"})
    assert listed(client) == []


def test_a_flag_raised_after_a_verdict_needs_review_again(client, conn):
    asked = save(conn, "checked", flagged=True)
    post(client, f"/api/admin/questions/{asked}/verdict", {"verdict": "correct"})
    assert listed(client) == []
    conn.execute("update questions set flagged = true where id = %s", (asked,))
    assert listed(client) == ["checked"]
