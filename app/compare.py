"""Asks two versions of the app the same unseen questions at the same time and prints them side by side.

Reads the database only and never writes to the live site. Printed results name no question, so the people building
the app can read them. The details go in a file that they should leave closed."""
import argparse
import fcntl
import json
import math
import os
import random
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import psycopg
from pydantic import BaseModel, ConfigDict

# Run as a worker, this file sits beside another version of the app, so it uses only what every version has.
from app import ai_db, answer, db
from app import main as page
from app.main import Ask, RecordingAI

# Older versions make their AI calls with the anthropic library.
ai_calls = getattr(page, "runware", None) or page.anthropic

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / ".scratch/done/quicker-answers/questions/unseen.json"
RESULTS = ROOT / ".scratch/done/quicker-answers/results"
WORKERS = 4
MARKS = ("correct", "partly", "wrong", "not answered")
LABELS = {"correct": "Correct", "partly": "Partly right", "wrong": "Wrong", "not answered": "Not answered"}
STOPPED = 3

JUDGE = """You grade answers of a football stats app. The message has the question (and the earlier questions, if it is a follow-up), the right answer as rows worked out separately, notes on other readings that are also right, and what the app showed: a headline and the first rows of a table. "right_later" is there only if new matches changed the right answer during the test; an answer that fits either is right.
Seasons are stored by start year: 2026 is 2026/27, which is this season. Competitions may be written as codes such as eng.1 for the Premier League.
correct: the headline and table together give the right answer, and the headline states nothing false. Extra rows or columns, other rounding, another spelling of a club or player, and 0.34 for 34% are fine. If several are tied, the app must show them all in the headline or the table.
partly: the main answer is right but a part that was asked for is missing or wrong.
wrong: a wrong name, number, season, club, competition or player, or an answer to a different question.
Decide only from the text given. First the reason in one short sentence, then the verdict."""


class Grade(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str
    verdict: Literal["correct", "partly", "wrong"]


class Stopped(Exception):
    pass


class CappedAI:
    """Counts what every process spends in one file, and stops before the cap could be passed."""
    def __init__(self, client, ledger, cap):
        # The library's own retries would not be counted, so they are made here instead.
        self.tries = 1 + getattr(client, "max_retries", 0)
        self.client, self.ledger, self.cap = client.with_options(max_retries=0) if self.tries > 1 else client, ledger, cap
        self.messages = self

    def add(self, cost):
        with open(self.ledger, "r+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            total = float(f.read() or 0) + cost
            if cost > 0 and total > self.cap:
                raise Stopped
            f.seek(0)
            f.truncate()
            f.write(repr(total))

    def create(self, **kwargs):
        prices = answer.USD_PER_MILLION_TOKENS
        size = len(str((kwargs["system"], kwargs["messages"], kwargs["output_config"])).encode())
        worst = (size * max(prices["input"], prices["cache_write"]) + kwargs["max_tokens"] * prices["output"]) / 1e6
        for left in reversed(range(self.tries)):
            self.add(worst)
            try:
                response = self.client.messages.create(**kwargs)
                break
            except ai_calls.APIError as e:
                refused = isinstance(e, ai_calls.APIStatusError)
                if refused:
                    self.add(-worst)
                if not left or refused and e.status_code < 500 and e.status_code not in (408, 409, 429):
                    raise
                time.sleep(0.5)
        self.add(cost_of(response.usage) - worst)
        return response


def cost_of(usage):
    tokens = {"input": usage.input_tokens, "output": usage.output_tokens, "cached": getattr(usage, "cache_read_input_tokens", 0) or 0,
              "cache_write": getattr(usage, "cache_creation_input_tokens", 0) or 0}
    return sum(n * answer.USD_PER_MILLION_TOKENS[k] for k, n in tokens.items()) / 1e6


class StandInAI:
    """Gives every question the same made-up answer, for a free trial of the whole run."""
    max_retries = 0

    def __init__(self):
        self.messages = self

    def with_options(self, **options):
        return self

    def create(self, **kwargs):
        schema = kwargs["output_config"]["format"]["schema"]
        season = re.search(r'"current_season": (\d+)', kwargs["messages"][0]["content"])
        text = json.dumps({
            "Names": {"players": [], "teams": []},
            "Request": {**dict.fromkeys(schema["properties"]), "query": "none"},
            "Computed": {"sql": f"select 'Made Up' as player, 3 as goals, {season and season[1]} as season", "headline": "{1.player} has {1.goals} goals"},
            "Grade": {"reason": "Trial", "verdict": "correct"},
            "Headline": {"headline": "{1.player} has {1.goals} goals"},
            "Rewritten": {"question": "Trial goals this season?"},
        }[schema["title"]])
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=usage)


def capped_ai(job):
    return CappedAI(StandInAI() if job["trial"] else page.get_client(), job["ledger"], job["cap"])


def read_only():
    conn = db.connect()
    conn.read_only = True
    return conn


def ask_turn(client, question, context):
    ai = RecordingAI(client)
    state = {"step": None, "request": None, "sql": [], "rejected": []}
    started = time.monotonic()
    try:
        with read_only() as conn:
            # A version from before every name had to be picked has no picking.
            given = getattr(page, "respond_picking", page.respond)(Ask(question=question, **context), conn, ai, state, ai_db.query)
    except Stopped:
        raise
    except Exception as e:
        given = {"error": repr(e)}
    return given, state, {"seconds": time.monotonic() - started, "cost": sum(c["cost_usd"] for c in ai.calls)}


def ask_case(client, case):
    # What each version's page sends with a follow-up. A version ignores the fields it doesn't know, and one that wants others needs them added here.
    context, earlier, picked = {}, [], []
    for question in [*case["previous"], case["question"]]:
        given, state, spent = ask_turn(client, question, context)
        picked += state.get("picked", [])
        # The page shows a picked question with the full names in it.
        question = state.get("asked", question)
        if given.get("request"):
            shown = (given.get("card") or {}).get("say") or given.get("headline") or given["message"]
            earlier = [*earlier, {"question": given.get("rewritten") or question, "headline": shown}][-3:]
            context = {"earlier": earlier, "known": {**context.get("known", {}), **given.get("names", {})}, "previous": given["request"], "previous_question": question, "previous_sql": given.get("sql")}
    shown = {k: given.get(k) for k in ("rewritten", "headline", "message", "error", "candidates", "coverage_note", "assumptions", "sql")}
    rows = [{k: v for k, v in r.items() if k != "url"} for r in given.get("proof", [])]
    return {"id": case["id"], **spent, **shown, "picked_first": picked, "rows": rows[:20], "row_count": len(rows)}


def worker(job_file):
    """Runs inside one version of the app, and prints a line for each answer."""
    job = json.loads(Path(job_file).read_text())
    client, stop, lock = capped_ai(job), threading.Event(), threading.Lock()

    def run(case):
        if stop.is_set():
            return
        try:
            line = json.dumps(ask_case(client, case), default=str)
        except Stopped:
            stop.set()
            return
        with lock:
            print(line, flush=True)

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(run, job["cases"]))
    return STOPPED if stop.is_set() else 0


def unpack(version, folder):
    """A folder with the app as it was at a commit, or the folder itself if that is what was named."""
    if Path(version).is_dir():
        return Path(version).resolve()
    folder.mkdir()
    code = subprocess.run(["git", "archive", version, "app"], cwd=ROOT, capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(folder)], input=code, check=True)
    return folder


def right_rows(cases, tries=3):
    def rows(sql):
        for left in reversed(range(tries)):
            try:
                return ai_db.query(sql, timeout_ms=60_000)  # a slow right answer is still right
            except (ConnectionError, psycopg.OperationalError):
                if not left:
                    raise
                time.sleep(1)

    with ThreadPoolExecutor(2) as pool:
        return dict(pool.map(lambda c: (c["id"], rows(c["sql"]) if c["sql"] else None), cases))


def judge(client, case, given, right, right_later):
    if not given["headline"]:
        declined = case["sql"] is None and given["message"] and not given["candidates"]
        return ("correct" if declined else "not answered"), ""
    if case["sql"] is None:
        return "wrong", "It answered something the data cannot show"
    sent = {"question": case["question"], "earlier_questions": case["previous"], "right": right, "also_right": case["accept"],
            **({"right_later": right_later} if right_later != right else {}),
            "app_headline": given["headline"], "app_notes": [given["coverage_note"], *(given["assumptions"] or [])],
            "app_rows": given["rows"], "app_row_count": given["row_count"]}
    for last in (False, True):
        try:
            got = answer.ask_ai(client, JUDGE, json.dumps(sent, default=str, ensure_ascii=False), Grade, "medium")
            return got.verdict, got.reason
        except (ai_calls.APIError, ValueError):
            if last:
                raise


def figures(results):
    """The numbers the owner compares. Shares are of every answer asked for."""
    n, waits = len(results), sorted(r["seconds"] for r in results)
    share = {m: 100 * sum(r["verdict"] == m for r in results) / n for m in MARKS}
    held = [r for r in results if r.get("picked_first")]
    return {**share, "held": len(held), "wrong_after_pick": sum(r["verdict"] == "wrong" for r in held), "typical": statistics.median(waits), "slow": waits[math.ceil(0.9 * n) - 1], "slowest": waits[-1], "cost": statistics.mean(r["cost"] for r in results)}


def print_table(old, new, groups):
    targets = {
        "correct": ("90% or more", new["correct"] >= 90),
        "wrong": ("no higher than before", new["wrong"] <= old["wrong"]),
        "typical": ("4.5 s or less", new["typical"] <= 4.5),
        "slow": ("10 s or less", new["slow"] <= 10),
        "cost": ("no higher than before", new["cost"] <= old["cost"]),
    }
    labels = {**LABELS, "typical": "Typical wait", "slow": "9 in 10 answers within", "slowest": "Slowest", "cost": "AI cost per question"}
    show = lambda k, v: f"{v:.1f}%" if k in MARKS else f"${v:.5f}" if k == "cost" else f"{v:.1f} s"
    print(f"\n{'':24}{'Before':>10}{'After':>10}  Target")
    for k, label in labels.items():
        target, met = targets.get(k, ("", None))
        print(f"{label:24}{show(k, old[k]):>10}{show(k, new[k]):>10}  {target}{'' if met is None else ': met' if met else ': MISSED'}")
    for label, count in (("Held for a pick", "held"), ("Wrong after a first pick", "wrong_after_pick")):
        print(f"{label:24}{old[count]:>10}{new[count]:>10}")
    for group, (before, after) in groups.items():
        print(f"{'Correct, ' + group:24}{before:>9.1f}%{after:>9.1f}%")


def dollars(text):
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be above zero")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(prog="app.compare", description=__doc__)
    parser.add_argument("before", nargs="?", help="a commit or a folder with the old version")
    parser.add_argument("after", nargs="?", default=str(ROOT), help="a commit or a folder with the new version (this folder if left out)")
    parser.add_argument("--spend", type=dollars, metavar="USD", help="make the paid AI calls, and stop before they cost more than this")
    parser.add_argument("--trial", action="store_true", help="use a stand-in AI. Nothing is paid, and --spend caps pretend money")
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--results", type=Path, default=RESULTS, help="folder for the details of each answer")
    parser.add_argument("--passes", type=int, default=3)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        return worker(args.worker)
    if os.environ.get("CI") and not args.trial:
        sys.exit("The paid test runner never runs in CI.")
    if not args.before or not args.spend or args.passes < 1:
        parser.error("name the old version and add --spend USD, with USD as the most it may cost")

    cases = json.loads(args.questions.read_text())
    by_id = {c["id"]: c for c in cases}
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        ledger = folder / "spent"
        ledger.write_text("0")
        order = [c for n in range(args.passes) for c in random.Random(n).sample(cases, len(cases))]
        job = {"cases": order, "ledger": str(ledger), "cap": args.spend, "trial": args.trial}
        (folder / "job.json").write_text(json.dumps(job))
        versions = {name: unpack(version, folder / name) for name, version in (("before", args.before), ("after", args.after))}
        right = right_rows(cases)
        print(f"{len(cases)} questions x {args.passes}, two versions at once, at most ${args.spend:.2f}{' of pretend money' if args.trial else ''}", flush=True)
        # -P leaves this file's own folder off the path, so each worker imports the version it was given.
        running = {name: subprocess.Popen([sys.executable, "-P", __file__, "--worker", str(folder / "job.json")], stdout=(folder / f"{name}.out").open("w"),
                                          cwd=folder, env={**os.environ, "PYTHONPATH": str(path)}) for name, path in versions.items()}
        codes = {name: p.wait() for name, p in running.items()}
        given = {name: [json.loads(line) for line in (folder / f"{name}.out").read_text().splitlines()] for name in versions}
        try:
            later = right_rows(cases)
        except (ConnectionError, psycopg.OperationalError):
            # The answers are paid for by now, so they are graded against the rows from before.
            later = right
        client, stopped = capped_ai(job), any(codes.values())

        def mark(r):
            try:
                r["verdict"], r["reason"] = judge(client, by_id[r["id"]], r, right[r["id"]], later[r["id"]])
            except (Stopped, ai_calls.APIError, ValueError):
                r["verdict"] = None
            return r

        with ThreadPoolExecutor(WORKERS) as pool:
            marked = {name: list(pool.map(mark, rs)) for name, rs in given.items()}
        spent = float(ledger.read_text())
    args.results.mkdir(parents=True, exist_ok=True)
    details = args.results / f"{datetime.now():%Y-%m-%d-%H%M%S}{'-trial' if args.trial else ''}.json"
    details.write_text(json.dumps({"before": args.before, "after": args.after, "spent": spent, "answers": marked}, default=str, ensure_ascii=False, indent=1))
    print(f"${spent:.4f} spent. Details, with the questions' answers: {details}")
    unmarked = sum(r["verdict"] is None for rs in marked.values() for r in rs)
    if stopped or unmarked or any(len(rs) < len(order) for rs in marked.values()):
        print(f"Not finished, so there is no comparison: {len(marked['before'])} and {len(marked['after'])} of {len(order)} asked, {unmarked} not graded.")
        return 1
    correct = lambda rs, group: figures([r for r in rs if by_id[r["id"]]["group"] == group])["correct"]
    groups = {g: (correct(marked["before"], g), correct(marked["after"], g)) for g in dict.fromkeys(c["group"] for c in cases)}
    print_table(figures(marked["before"]), figures(marked["after"]), groups)
    return 0


if __name__ == "__main__":
    sys.exit(main())
