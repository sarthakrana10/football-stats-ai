import hashlib
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import anthropic
import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import db
from app.answer import Request as AnswerRequest, build_answer, interpret, summarize

MAX_QUESTION = 300
SYNC_MAX_AGE = timedelta(hours=3)

app = FastAPI()


class Ask(BaseModel):
    question: str = Field(min_length=1)
    request: AnswerRequest | None = None
    picks: dict[str, str] | None = None
    previous: AnswerRequest | None = None


def get_conn():
    with db.connect() as conn:
        yield conn


def get_connect():
    return db.connect


def get_client():
    return anthropic.Anthropic()


def visitor_id(http):
    forwarded = http.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() or (http.client.host if http.client else "")
    return hashlib.sha256(ip.encode()).hexdigest()


def wait_text(seconds):
    if seconds <= 3600:
        minutes = max(math.ceil(seconds / 60), 1)
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = math.ceil(seconds / 3600)
    return f"{hours} hours"


def limit_message(which, seconds):
    if which == "hour":
        return f"You've reached the limit of 30 questions an hour. You can ask again in {wait_text(seconds)}."
    return f"The app has reached its limit of 500 questions for today. You can ask again in {wait_text(seconds)}."


def unhealthy(reason):
    return JSONResponse({"status": "error", "reason": reason}, status_code=503)


@app.get("/api/health")
def health(connect=Depends(get_connect)):
    try:
        with connect() as conn:
            conn.execute("select 1")
            synced = db.data_as_of(conn)
    except psycopg.Error as e:
        return unhealthy(f"Database error: {e}")
    if synced is None:
        return unhealthy("No sync has run yet")
    if datetime.now(timezone.utc) - synced > SYNC_MAX_AGE:
        return unhealthy(f"Last sync was at {synced.astimezone(timezone.utc).isoformat()}, over 3 hours ago")
    return {"status": "ok"}


@app.get("/api/examples")
def examples(conn=Depends(get_conn)):
    return db.examples(conn)


@app.post("/api/ask")
def ask(body: Ask, http: Request, conn=Depends(get_conn), client=Depends(get_client)):
    if len(body.question) > MAX_QUESTION:
        return {"message": f"That question is too long. Please keep it to {MAX_QUESTION} characters or fewer."}
    with conn.transaction():
        limited = db.record_question(conn, visitor_id(http))
    if limited:
        return {"message": limit_message(*limited)}
    previous = body.previous
    if previous and len(previous.model_dump_json()) > MAX_QUESTION:
        previous = None
    request = body.request or interpret(body.question, client, previous)
    answer = build_answer(conn, request, body.picks)
    if "message" not in answer or "candidates" in answer:
        answer["request"] = request.model_dump()
    if "candidates" in answer:
        answer["picks"] = body.picks or {}
    if "message" in answer:
        return answer
    answer["summary"] = summarize(request, answer, client)
    answer["source"] = "ESPN"
    synced = db.data_as_of(conn)
    answer["data_as_of"] = synced and synced.astimezone(timezone.utc).isoformat()
    return answer


app.frontend("/", directory=Path(__file__).resolve().parent.parent / "web" / "dist", check_dir=False)
