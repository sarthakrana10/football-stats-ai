import hashlib
import json
import logging
import math
import os
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

import anthropic
import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, Field

from app import ai_db, db, names as name_finder, rules
from app.db import DETAILED_FROM_SEASON
from app.sync import COMPETITIONS
from app.answer import (
    COMPUTE, COULDNT_VERIFY, FIX, MODEL, NOBODY, NO_PENALTIES, OUTSIDE_DATA, OUT_OF_TIME, PROMPT_VERSION, REWRITE, USD_PER_MILLION_TOKENS, Request as AnswerRequest, ai_client, another_way,
    as_table, build_answer, computed_answer, fill_left_out, in_full, interpret, left_out, names_shown, nobody, not_held, read_since, settle, unpicked_in_sql, who_was_meant,
)

MAX_QUESTION = 300
MAX_EARLIER = 3
MAX_NAMES = 1000
QUESTION_SECONDS = 20
GRACE_SECONDS = 2  # to log the question when the time is up
CALL_SECONDS = 15
SQL_SECONDS = 10
RETRY_WAIT = 0.5
SYNC_MAX_AGE = timedelta(hours=3)
DATABASE_LIMIT_BYTES = 500 * 1024 * 1024

app = FastAPI()


def cleaned(text):
    """The page counts letters in this form of each accent. The database can't hold a null character."""
    return unicodedata.normalize("NFC", text.replace("\0", " "))


Text = Annotated[str, AfterValidator(cleaned)]


class Turn(BaseModel):
    question: Text
    headline: Text


class Ask(BaseModel):
    question: Text = Field(min_length=1)
    earlier: list[Turn] = []
    rewritten: Text | None = None
    # The id of each full name the visitor picked, or null for words they said are "None of these".
    chosen: dict[str, str | None] = Field({}, max_length=MAX_NAMES)
    # The same for the earlier turns. They settle only a name the rewrite brings in, never one typed now.
    known: dict[str, str | None] = Field({}, max_length=MAX_NAMES)
    follow_up_of: int | None = None


class Feedback(BaseModel):
    question_id: int


def connect():
    return db.connect(connect_timeout=5)  # for each of the host's 3 addresses


def get_conn():
    with connect() as conn:
        yield conn


def get_connect():
    return connect


def get_client():
    return ai_client()


def get_run_sql():
    return ai_db.query


def clock():
    return time.monotonic()


def arrived():
    return clock()


def get_ask_conn(arrived_at=Depends(arrived), conn=Depends(get_conn)):
    with db.cut_off(conn, arrived_at + QUESTION_SECONDS + GRACE_SECONDS - clock()):
        yield conn


class OutOfTime(Exception):
    pass


@app.exception_handler(psycopg.OperationalError)
def no_database(request: Request, error):
    if request.url.path != "/api/ask":
        raise error
    logging.error("A question got no answer: %r", error)
    return JSONResponse({"message": OUT_OF_TIME})


class RecordingAI:
    def __init__(self, client, arrived_at=None, conn=None):
        self.client = client
        self.conn = conn
        self.deadline = (clock() if arrived_at is None else arrived_at) + QUESTION_SECONDS
        self.messages = self
        self.calls = []
        self.step = None

    def left(self):
        seconds = self.deadline - clock()
        if seconds <= 0:
            raise OutOfTime("No time left")
        return seconds

    def call(self, **kwargs):
        seconds = min(CALL_SECONDS, self.left())
        # The library's timeout restarts with every byte it gets, so the wait is limited here too.
        pool = ThreadPoolExecutor(1)
        try:
            return pool.submit(self.client.messages.create, timeout=seconds, **kwargs).result(seconds)
        except (TimeoutError, anthropic.APITimeoutError):
            raise OutOfTime(f"The AI call took over {seconds:.1f} seconds") from None
        finally:
            pool.shutdown(wait=False)

    def create(self, **kwargs):
        self.step = {REWRITE: "rewrite", COMPUTE: "compute", FIX: "repair"}.get(kwargs["system"][0]["text"], "pick")
        started = datetime.now(timezone.utc)
        try:
            response = self.call(**kwargs)
        except anthropic.APIError as e:
            if isinstance(e, anthropic.APIStatusError) and e.status_code < 500 and e.status_code not in (408, 409, 429):
                raise
            time.sleep(RETRY_WAIT)
            response = self.call(**kwargs)
        usage = response.usage
        tokens = {
            "input": usage.input_tokens,
            "output": usage.output_tokens,
            "cached": getattr(usage, "cache_read_input_tokens", 0) or 0,
            "cache_write": getattr(usage, "cache_creation_input_tokens", 0) or 0,
        }
        self.calls.append({
            "step": self.step,
            "model": kwargs["model"],
            "input": kwargs["messages"][0]["content"],
            "output": next((b.text for b in response.content if b.type == "text"), None),
            **{f"{k}_tokens": v for k, v in tokens.items()},
            "cost_usd": round(sum(v * USD_PER_MILLION_TOKENS[k] for k, v in tokens.items()) / 1e6, 6),
            "ms": ms_since(started),
        })
        if self.conn:
            limit_statements(self.conn, max(self.deadline - clock(), 0.001))
        return response


def answer_status(request, answer, no_data=False):
    if "headline" in answer:
        return "answered"
    if no_data or "candidates" in answer or answer["message"].startswith(NOBODY):
        return "no data"
    if answer["message"] == COULDNT_VERIFY:
        return "couldn't verify"
    return "declined" if request and request.query == "none" else "no data"


def ms_since(started):
    return round((datetime.now(timezone.utc) - started).total_seconds() * 1000)


def log_question(conn, body, ai, started, status, state, step=None, shown=None, error=None):
    calls, request = ai.calls, state["request"]
    shown = shown and {k: v for k, v in shown.items() if k not in ("request", "question_id", "names")}
    if shown and "proof" in shown:
        shown["proof"] = shown["proof"][:20]
    row = {
        "asked_at": started,
        "question": body.question,
        "follow_up_of": body.follow_up_of,
        "answer_status": status,
        "failed_step": step,
        "answer_type": (shown or {}).get("answer_type") or {"declined": "declined"}.get(status),
        "verified_query": request.query if (shown or {}).get("answer_type") == "verified" else None,
        "model": MODEL if calls else None,
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "cached_tokens": sum(c["cached_tokens"] for c in calls),
        "cost_usd": sum(c["cost_usd"] for c in calls),
        "time_taken_ms": ms_since(started),
        "prompt_version": PROMPT_VERSION,
        "from_preview": os.environ.get("VERCEL_ENV") == "preview",
        "trace": {"calls": calls, "request": request and request.model_dump(), "rewritten": state["rewritten"], "sql": ";\n\n".join(state["sql"]) or None, "rejected": state["rejected"], "error": error, "answer": shown},
    }
    question_id = None
    try:
        with conn.transaction():
            question_id = db.save_question(conn, row)
        return question_id
    except psycopg.OperationalError:
        if not conn.broken:
            raise

    def save_again():
        with db.connect(connect_timeout=2) as conn, db.cut_off(conn, GRACE_SECONDS):
            return db.save_question_again(conn, row, question_id) if question_id else db.save_question(conn, row)

    # The visitor waits for this only a little. It goes on without them.
    pool = ThreadPoolExecutor(1)
    try:
        return pool.submit(save_again).result(GRACE_SECONDS)
    except (TimeoutError, psycopg.OperationalError) as e:
        logging.error("A question may be missing from the log: %r", e)
    finally:
        pool.shutdown(wait=False)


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


def health_problem(connect):
    try:
        with connect() as conn:
            synced = db.data_as_of(conn)
    except psycopg.Error:
        return "Database error"
    if synced is None:
        return "No sync has run yet"
    if datetime.now(timezone.utc) - synced >= SYNC_MAX_AGE:
        return f"Last sync was at {synced.astimezone(timezone.utc).isoformat()}, over 3 hours ago"
    return None


@app.get("/api/health")
def health(connect=Depends(get_connect)):
    problem = health_problem(connect)
    return unhealthy(problem) if problem else {"status": "ok"}


@app.get("/api/examples")
def examples(conn=Depends(get_conn)):
    return db.examples(conn)


@app.get("/api/names")
def names(response: Response, conn=Depends(get_conn)):
    response.headers["cache-control"] = "public, s-maxage=3600"
    nicknames = {}
    for nickname, club in db.NICKNAMES.items():
        nicknames.setdefault(club, []).append(nickname)
    return [[r["id"], r["name"], r["club"], *([nicknames[r["name"]]] if not r["club"] and r["name"] in nicknames else [])] for r in db.names(conn)]


@app.post("/api/ask")
def ask(body: Ask, http: Request, arrived_at=Depends(arrived), conn=Depends(get_ask_conn), client=Depends(get_client), run_sql=Depends(get_run_sql)):
    if too_long(body.question, body.chosen) or too_long(body.rewritten or "", body.chosen):
        return {"message": f"That question is too long. Please keep it to {MAX_QUESTION} characters or fewer."}
    # Reading the names opens a transaction. It has to end here, or the count below stays locked until the AI has replied.
    with conn.transaction():
        held = names_to_pick(conn, body)
    if held:
        return held
    with conn.transaction():
        limited = db.record_question(conn, visitor_id(http))
    if limited:
        return {"message": limit_message(*limited)}
    started = datetime.now(timezone.utc)
    ai = RecordingAI(client, arrived_at, conn)
    state = {"step": None, "request": None, "rewritten": None, "sql": [], "rejected": []}
    try:
        with conn.transaction():
            answer = respond(body, conn, ai, state, run_sql)
    except (OutOfTime, psycopg.OperationalError, ConnectionError) as e:
        answer = {"message": OUT_OF_TIME, **({"answer_type": "computed"} if state["step"] == "compute" else {}), **shown_rewrite(state)}
        step = "answer" if state["step"] == "answer" else ai.step or "pick"
        status = "couldn't verify" if isinstance(e, (OutOfTime, psycopg.errors.QueryCanceled)) else "errored"
        if status == "errored":
            logging.error("A question got no answer: %r", e)
        answer["question_id"] = log_question(conn, body, ai, started, status, state, step, answer, error=repr(e))
        return answer
    except Exception as e:
        log_question(conn, body, ai, started, "errored", state, state["step"] or ai.step, error=repr(e))
        raise
    status = answer_status(state["request"], answer, answer.pop("no_data", False))
    step = ai.step if status == "couldn't verify" else None
    answer["question_id"] = log_question(conn, body, ai, started, status, state, step, answer)
    return answer


@app.post("/api/feedback")
def feedback(body: Feedback, conn=Depends(get_conn)):
    with conn.transaction():
        if not db.flag_question(conn, body.question_id):
            raise HTTPException(404, "Unknown question")
    return {"status": "ok"}


def owner_email():
    return os.environ.get("ADMIN_EMAIL", "").strip().lower()


def supabase_auth(path, body=None, **headers):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/auth/v1/" + path
    headers = {"apikey": os.environ["SUPABASE_ANON_KEY"], "Content-Type": "application/json", **headers}
    data = json.dumps(body).encode() if body else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise
        return {}


def password_token(email, password):
    return supabase_auth("token?grant_type=password", {"email": email, "password": password}).get("access_token")


def get_password_token():
    return password_token


def user_email(token):
    return supabase_auth("user", Authorization=f"Bearer {token}").get("email")


def get_user_email():
    return user_email


def admin(authorization: str = Header(""), email_of=Depends(get_user_email)):
    token = authorization.removeprefix("Bearer ").strip()
    owner = owner_email()
    if not token or not owner or (email_of(token) or "").lower() != owner:
        raise HTTPException(401, "Sign in again")


class SignIn(BaseModel):
    email: str
    password: str


@app.post("/api/admin/sign-in")
def sign_in(body: SignIn, token_for=Depends(get_password_token)):
    email = body.email.strip().lower()
    token = token_for(email, body.password) if email and email == owner_email() else None
    if not token:
        raise HTTPException(403, "Wrong email or password")
    return {"token": token}


admin_api = APIRouter(prefix="/api/admin", dependencies=[Depends(admin)])


@admin_api.get("/questions")
def admin_questions(
    conn=Depends(get_conn),
    status: Literal[("needs review", "all") + db.ANSWER_STATUSES] = "needs review",
    answer_type: Literal["verified", "computed", "declined"] | None = Query(None, alias="type"),
    verdict: Literal["correct", "wrong", "none"] | None = None,
    since: date | None = None,
    until: date | None = None,
):
    return db.admin_questions(conn, status, answer_type, verdict, since, until)


@admin_api.get("/questions/{question_id}")
def admin_question(question_id: int, conn=Depends(get_conn)):
    row = db.admin_question(conn, question_id)
    if not row:
        raise HTTPException(404, "Unknown question")
    return row


@admin_api.get("/data-health")
def admin_data_health(connect=Depends(get_connect)):
    problem = health_problem(connect)
    health = {"status": "error", "reason": problem} if problem else {"status": "ok"}
    if problem == "Database error":
        return {"health": health}
    with connect() as conn:
        return {**data_health_figures(conn), "health": health}


def data_health_figures(conn):
    runs = db.last_sync_runs(conn)
    return {
        "competitions": db.competition_health(conn, COMPETITIONS, DETAILED_FROM_SEASON),
        "last_sync": runs.get("sync"),
        "last_correction": runs.get("correct"),
        "last_export": runs.get("export"),
        "database_bytes": db.database_bytes(conn),
        "database_limit_bytes": DATABASE_LIMIT_BYTES,
    }


@admin_api.get("/overview")
def admin_overview(conn=Depends(get_conn)):
    return db.admin_overview(conn)


@admin_api.get("/accuracy")
def admin_accuracy(conn=Depends(get_conn)):
    return db.admin_accuracy(conn)


class VerdictBody(BaseModel):
    verdict: Literal["correct", "wrong"]
    note: str | None = None


@admin_api.post("/questions/{question_id}/verdict")
def set_verdict(question_id: int, body: VerdictBody, conn=Depends(get_conn)):
    with conn.transaction():
        if not db.set_verdict(conn, question_id, body.verdict, (body.note or "").strip() or None):
            raise HTTPException(404, "Unknown question")
    return {"status": "ok"}


@admin_api.post("/questions/{question_id}/clear-flag")
def clear_flag(question_id: int, conn=Depends(get_conn)):
    with conn.transaction():
        if not db.clear_flag(conn, question_id):
            raise HTTPException(404, "Unknown question")
    return {"status": "ok"}


app.include_router(admin_api)


def limit_statements(conn, seconds):
    conn.execute("select set_config('statement_timeout', %s, true)", (str(math.ceil(1000 * seconds)),))


def too_long(text, chosen):
    """A name that was picked may be longer than what was typed, so picks can take a question a little over the limit."""
    return len(text) > MAX_QUESTION + min(sum(len(name) for name in chosen if name in text), MAX_QUESTION)


def names_to_pick(conn, body):
    """The names typed but not picked, for the visitor to choose from. It needs no AI, so a question held here isn't counted or logged."""
    if rules.asks_penalties(body.question) or not_held(conn, body.question):
        return None
    asked = name_finder.read(conn, body.question, body.chosen).asked
    return who_was_meant(asked) if asked else None


def pick_first(body, given):
    """The question with the first choice picked for every name that was asked about, for test runs, where no visitor can pick."""
    text = given.get("rewritten") or body.question
    places = sorted(((at, group["options"][0]) for group in given["candidates"] for at in group["at"]), key=lambda p: p[0], reverse=True)
    for (start, end), option in places:
        text = text[:start] + option["name"] + text[end:]
    chosen = {**body.chosen, **{option["name"]: option["id"] for _, option in places}}
    return body.model_copy(update={"rewritten" if given.get("rewritten") else "question": text, "chosen": chosen})


def turns_before(body):
    """The last turns of the conversation, which come from the visitor's browser."""
    earlier = [{"question": t.question, "headline": t.headline[:MAX_QUESTION]} for t in body.earlier if t.question.strip() and not too_long(t.question, body.known)]
    return earlier[-MAX_EARLIER:]


def full_question(body, ai):
    """The question every later step answers: a Follow-up is rewritten with the turns before it."""
    if body.rewritten:
        return body.rewritten
    earlier = turns_before(body)
    return in_full(ai, body.question, earlier) if earlier else body.question


def shown_rewrite(state):
    return {"rewritten": state["rewritten"]} if state.get("rewritten") else {}


def respond(body, conn, ai, state, run_sql):
    answer = answer_question(body, conn, ai, state, run_sql)
    if "candidates" in answer and not state.get("rewritten"):
        # The places of the names asked about are in the question with its nicknames written out.
        state["rewritten"] = state.get("written_out")
    return {**answer, **shown_rewrite(state)}


def respond_picking(body, conn, ai, state, run_sql):
    """Answers for a test run, picking the first choice whenever it is asked who was meant. "state" gets those picks and the question they gave."""
    given = respond(body, conn, ai, state, run_sql)
    for _ in range(3):
        if "candidates" not in given:
            break
        state["picked"] = state.get("picked", []) + [f"{group['written']} = {group['options'][0]['name']}" for group in given["candidates"]]
        body = pick_first(body, given)
        state["asked"] = body.question
        given = respond(body, conn, ai, state, run_sql)
    return given


def answer_question(body, conn, ai, state, run_sql):
    def timed(sql):
        try:
            return run_sql(sql, math.ceil(1000 * min(SQL_SECONDS, ai.left())))
        except (psycopg.errors.QueryCanceled, ConnectionError):
            ai.left()
            raise

    limit_statements(conn, ai.left())
    question = body.question
    if not rules.asks_penalties(question):
        if missing := not_held(conn, question):
            return missing
        # A name typed in full counts as picked from here on.
        typed = name_finder.read(conn, body.question, body.chosen)
        if typed.asked:
            return who_was_meant(typed.asked)
        settled = {row["name"]: row["id"] for rows in typed.named.values() for row in rows.values()}
        body = body.model_copy(update={"question": typed.question, "chosen": {**body.chosen, **settled}})
        state["written_out"] = typed.question if typed.question != question else None
        question = full_question(body, ai)
        if not question.strip() or question != body.question and too_long(question.strip(), body.chosen):
            return {"message": COULDNT_VERIFY}
        if question != body.question:
            state["rewritten"] = question
    if rules.asks_penalties(question):
        state["request"] = AnswerRequest(query="none", **dict.fromkeys(("player", "team", "opponent", "stat", "games", "competition", "limit")))
        return {"message": NO_PENALTIES}
    if question != body.question and (missing := not_held(conn, question)):
        return missing
    if question == body.question:
        read = name_finder.read(conn, question, body.chosen)
    else:
        shown = " ; ".join(text for turn in turns_before(body) for text in turn.values())
        read = name_finder.read(conn, question, {**body.known, **body.chosen}, shown)
        if not read.asked:
            question = state["rewritten"] = read.question
    if read.asked:
        return who_was_meant(read.asked)
    request = state["request"] = interpret(conn, question, ai, read)
    state["step"] = "answer"
    if missing := not_held(conn, question, [request.season] if isinstance(request.season, int) else (), bare=request.query != "none"):
        return missing
    request, without_since = read_since(conn, fill_left_out(request, read, question), question)
    state["request"] = request
    given = None
    if another_way(conn, request, without_since):
        request = state["request"] = request.model_copy(update={"query": "none", "rephrasings": None})
    elif request.query != "none":
        request = state["request"] = as_table(conn, request, without_since)
        given = settle(conn, request, read, question)
        if not given:
            given = build_answer(conn, request, question, read)
            if unused := left_out(request, read, question, given.get("proof", [])):
                state["rejected"].append({"check": "everything used", "reason": f"Not used: {', '.join(unused)}", "query": request.query})
                request = state["request"] = request.model_copy(update={"query": "none", "rephrasings": None})
    if request.query == "none" and len(request.rephrasings or []) < 2:
        state["step"] = "compute"
        answer = computed_answer(conn, question, ai, lambda sql: state["sql"].append(sql) or timed(sql), timed, read, state["rejected"])
        if (missing := [n for n, i in {**body.known, **body.chosen}.items() if i is None and n in read.unknown]) and answer.get("message") == OUTSIDE_DATA:
            answer = {"message": nobody(missing[0])}
        elif state["sql"]:
            answer = unpicked_in_sql(conn, state["sql"][-1], read, question) or answer
    else:
        answer = given or build_answer(conn, request, question)
    if "message" not in answer or "card" in answer:  # A message with buttons can be followed up.
        answer["request"] = request.model_dump()
    if "message" not in answer or "rephrasings" in answer or "card" in answer:
        answer["names"] = names_shown(conn, answer, read)
    if "message" in answer:
        return answer
    answer["source"] = "ESPN"
    synced = db.data_as_of(conn)
    answer["data_as_of"] = synced and synced.astimezone(timezone.utc).isoformat()
    return answer


app.frontend("/", directory=Path(__file__).resolve().parent.parent / "web" / "dist", check_dir=False)
