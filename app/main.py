from datetime import timezone
from pathlib import Path

import anthropic
from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from app import db
from app.answer import build_answer, interpret, summarize

app = FastAPI()


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=300)


def get_conn():
    with db.connect() as conn:
        yield conn


def get_client():
    return anthropic.Anthropic()


@app.post("/api/ask")
def ask(body: Ask, conn=Depends(get_conn), client=Depends(get_client)):
    request = interpret(body.question, client)
    answer = build_answer(conn, request)
    if "message" in answer:
        return answer
    answer["summary"] = summarize(request, answer, client)
    answer["source"] = "ESPN"
    synced = db.data_as_of(conn)
    answer["data_as_of"] = synced and synced.astimezone(timezone.utc).isoformat()
    return answer


app.frontend("/", directory=Path(__file__).resolve().parent.parent / "web" / "dist", check_dir=False)
