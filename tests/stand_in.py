import json
from types import SimpleNamespace

from app import answer
from app.main import Ask, pick_first

NO_USAGE = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0)


def reply(text, usage=NO_USAGE):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=usage)


def asked(kwargs):
    content = kwargs["messages"][0]["content"]
    try:
        sent = json.loads(content)
    except ValueError:
        return content
    return TYPED.get(sent["question"], sent["question"]) if isinstance(sent, dict) else content


# What a test typed, for each question that picking its names turned into a longer one.
TYPED = {}


def post_picking(client, body, **options):
    """Asks like a fan who picks the first choice each time the page asks who they meant."""
    typed = body["question"]
    TYPED.pop(typed, None)
    for _ in range(4):
        response = client.post("/api/ask", json=body, **options)
        given = response.json() if response.status_code == 200 else {}
        if not given.get("candidates"):
            return response
        body = pick_first(Ask(**body), given).model_dump()
        TYPED[body["rewritten"] or body["question"]] = given.get("rewritten") or typed
    raise AssertionError(f"Still asked about {given['candidates']} after picking")


class StandInAI:
    def __init__(self, requests, rewrites=None):
        self.requests = requests
        self.rewrites = rewrites or {}
        self.messages = self
        self.sent = []
        self.efforts = []

    def create(self, **kwargs):
        system = kwargs["system"][0]["text"]
        self.sent.append((system, kwargs["messages"][0]["content"]))
        self.efforts.append(kwargs["output_config"]["effort"])
        if system == answer.REWRITE:
            latest = json.loads(kwargs["messages"][0]["content"])["latest"]
            return reply(json.dumps({"question": self.rewrites.get(latest, latest)}))
        request = self.requests(asked(kwargs))
        if system == answer.COMPUTE:
            tries = request.get("computed") or [{"sql": "select 1 where false", "headline": "Nothing"}]
            return reply(json.dumps(tries[min(len([s for s, _ in self.sent if s == answer.COMPUTE]), len(tries)) - 1]))
        if system == answer.FIX:
            return reply(json.dumps({"headline": request.get("repair", "")}))
        return reply(json.dumps({k: v for k, v in request.items() if k not in ("computed", "repair")}))
