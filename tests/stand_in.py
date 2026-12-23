import json
from types import SimpleNamespace

from app import answer

NO_USAGE = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0)


def reply(text, usage=NO_USAGE):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=usage)


def asked(kwargs):
    content = kwargs["messages"][0]["content"]
    try:
        sent = json.loads(content)
    except ValueError:
        sent = None
    if isinstance(sent, dict):
        return sent["question"], sent.get("previous_request")
    return content, None


def names(request):
    players = [request.get("player")]
    teams = [request.get("team")]
    (players if request.get("query") == "player_comparison" else teams).append(request.get("opponent"))
    return {"players": [p for p in players if p], "teams": [t for t in teams if t]}


class StandInAI:
    def __init__(self, requests):
        self.requests = requests
        self.messages = self
        self.sent = []
        self.efforts = []

    def create(self, **kwargs):
        system = kwargs["system"][0]["text"]
        self.sent.append((system, kwargs["messages"][0]["content"]))
        self.efforts.append(kwargs["output_config"]["effort"])
        request = self.requests(*asked(kwargs))
        if system == answer.FIND:
            return reply(json.dumps(names(request)))
        if system == answer.COMPUTE:
            tries = request.get("computed") or [{"sql": "select 1 where false", "headline": "Nothing"}]
            return reply(json.dumps(tries[min(len([s for s, _ in self.sent if s == answer.COMPUTE]), len(tries)) - 1]))
        if system == answer.FIX:
            return reply(json.dumps({"headline": request.get("repair", "")}))
        return reply(json.dumps({k: v for k, v in request.items() if k not in ("computed", "repair")}))
