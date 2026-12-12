from fastapi import FastAPI
from pydantic import BaseModel, Field

from app import db
from app.answer import interpret, recent_form, summarize

app = FastAPI()

UNSUPPORTED = "I can't answer that yet. Try a question like \"Haaland's goals in his last 5 games\"."


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=300)


@app.post("/api/ask")
def ask(body: Ask):
    request = interpret(body.question)
    if request.question_type != "player_recent_form" or not request.player:
        return {"message": UNSUPPORTED}
    games = min(max(request.games or 5, 1), 50)
    stat = request.stat or "goals_and_assists"
    with db.connect() as conn:
        players = db.find_players(conn, request.player)
        if not players:
            return {"message": f'No player called "{request.player}" has played in the Premier League this season.'}
        if len(players) > 1:
            names = ", ".join(p["name"] for p in players[:10])
            return {"message": f"Several players match: {names}. Please use the full name."}
        rows = db.recent_appearances(conn, players[0]["id"], games)
    answer = recent_form(players[0]["name"], rows, stat, games)
    answer["summary"] = summarize(request, answer)
    answer["source"] = "ESPN"
    return answer
