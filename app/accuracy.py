import argparse
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import anthropic
import psycopg

from app import ai_db, answer, db, names, rules
from app.accuracy_set import questions
from app.main import QUESTION_SECONDS, Ask, respond_picking
from app.rules import season_name
from app.verified import library

PASSES = 3
WORKERS = 4
EFFORTS = ("low", "medium", "high")
WAITS = (2, 10, 30)
CALLS = {"verified": 1, "computed": 2.3}
OUTPUT_TOKENS = 400
BLANKS = dict.fromkeys(set(answer.Request.model_fields) - {"query"})
BAR = {"verified": (0.95, 0), "computed": (0.85, 0.03)}


class Stopped(Exception):
    pass


class CappedAI:
    def __init__(self, client, model, effort, prices, cap):
        self.client, self.model, self.effort, self.prices, self.cap = client, model, effort, prices, cap
        self.messages = self
        self.lock = threading.Lock()
        self.spent = 0
        self.calls = 0

    def left(self):
        return QUESTION_SECONDS

    def cost(self, **tokens):
        return sum(n * self.prices[k] for k, n in tokens.items()) / 1e6

    def add(self, cost):
        with self.lock:
            if cost > 0 and self.spent + cost > self.cap:
                raise Stopped(f"The next AI call could pass the ${self.cap:.2f} cap")
            self.spent += cost

    def create(self, **kwargs):
        config = kwargs["output_config"]
        kwargs = {**kwargs, "model": self.model, "output_config": {**config, "effort": max(config["effort"], self.effort, key=EFFORTS.index)}}
        size = len(str((kwargs["system"], kwargs["messages"], config)).encode())
        worst = size * max(self.prices[k] for k in ("input", "cached", "cache_write")) / 1e6 + self.cost(output=kwargs["max_tokens"])
        for wait in (*WAITS, None):
            self.add(worst)
            try:
                response = self.client.messages.create(**kwargs)
            except anthropic.APIError as e:
                refused = isinstance(e, anthropic.APIStatusError)
                if refused:
                    self.add(-worst)
                if wait is None or refused and e.status_code < 500 and e.status_code not in (408, 409, 429):
                    raise Stopped(f"The AI provider failed: {e}") from e
                time.sleep(wait)
            else:
                usage = response.usage
                actual = self.cost(input=usage.input_tokens, output=usage.output_tokens,
                                   cached=getattr(usage, "cache_read_input_tokens", 0) or 0,
                                   cache_write=getattr(usage, "cache_creation_input_tokens", 0) or 0)
                with self.lock:
                    self.spent += actual - worst
                    self.calls += 1
                return response


def filled_request(case):
    """The request that gives a case its expected answer."""
    return {k: v.format(**case["names"]) if isinstance(v, str) else v for k, v in case["reference"].items()}


def expected(conn, case):
    named = case["names"]
    if isinstance(case["reference"], dict):
        fields = filled_request(case)
        request = answer.with_names(conn, answer.Request(**{**BLANKS, **fields}))
        result = request and answer.build_answer(conn, request, case["question"])
        return {"request": fields, "proof": result["proof"]} if result and "headline" in result else None
    params = {"season": db.current_season(conn), "competition": named.get("competition")}
    for slot, name in named.items():
        if slot == "competition":
            continue
        found = names.of(conn, "teams" if slot in ("team", "opponent") else "players", name)
        if not found:
            return None
        params[slot] = found["name" if slot == "opponent" else "id"]
    rows = conn.execute(case["reference"], params).fetchall()
    return {"rows": rows, "ranked": "fetch first" in case["reference"]} if rows and all(v is not None for r in rows for v in r.values()) else None


def without_links(rows):
    return [{k: v for k, v in r.items() if k != "url"} for r in rows]


def totals(request, proof):
    query, rows = request["query"], without_links(proof)
    if query in library.DEFINITIONS:
        return library.score(request, rows)
    if query in ("player_recent_form", "player_season_stat"):
        stat = request["stat"] or answer.DEFAULT_STAT.get(query, "goals")
        columns = [answer.DETAILED_STATS[stat][2]] if stat in answer.DETAILED_STATS else stat.split("_and_")
        return [{c.replace(" ", "_"): sum(r[c] for r in rows if r[c] != "n/a") for c in columns}]
    if query == "player_comparison":
        return [{k: v for k, v in r.items() if k not in ("competition", "season")} for r in {r["player"]: r for r in rows}.values()]
    if query == "team_season_record":
        return [{k.replace(" ", "_"): v for k, v in rows[-1].items() if k not in ("competition", "season")}]
    if query == "top_players":
        return [{"player": r["player"], "total": r["total"]} for r in rows]
    if query == "player_by_season":
        return [r for r in rows if r["games"] != "n/a"]
    if query == "big_games":
        return [{"games": len(rows)}]
    if query == "rate_ranking":
        return [{"player": r["player"], request["stat"]: r[rules.stat_name(request["stat"])]} for r in rows]
    return rows


def as_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def same(column, want, got):
    if column == "season":
        return str(got) in (str(want), season_name(int(want)))
    wanted, given = as_number(want), as_number(got)
    if wanted is None or given is None:
        return str(want).casefold() == str(got).casefold()
    if column.endswith("_pct"):
        return min(abs(wanted - given), abs(wanted - 100 * given)) <= 0.51
    return abs(wanted - given) <= 0.0051


# What a Team season record calls the numbers that the test set's SQL returns.
IN_RECORD = {"away_wins": "won", "away_goals": "goals_for"}


def candidates(column, got):
    for name in (column, IN_RECORD.get(column)):
        if name in got:
            return [got[name]]
    stat = column.removeprefix("away_")
    named = [v for k, v in got.items() if stat in db.MATCH_STATS and stat in k]
    return named or [v for k, v in got.items() if k != "rank"]


def row_matches(want, got):
    return all(any(same(c, v, g) for g in candidates(c, got)) for c, v in want.items())


def stats_asked(request):
    return set((request["stat"] or answer.DEFAULT_STAT.get(request["query"], "goals")).split("_and_"))


def names_another(rows, got, headline):
    lead = [v for k, v in rows[0].items() if k != "player"]
    leaders = {r["player"] for r in rows if [v for k, v in r.items() if k != "player"] == lead}
    named = {r["player"] for r in got if r.get("player") and r["player"].casefold() in headline.casefold()}
    return bool(named) and not named & leaders


def in_headline(row, headline):
    return all(any(same(c, v, n) for n in re.findall(r"\d+(?:\.\d+)?", headline)) if as_number(v) is not None
               else str(v).casefold() in headline.casefold() for c, v in row.items())


def is_correct(want, given):
    request = given["request"] if given["answer_type"] == "verified" else None
    ranked = want.get("ranked")
    if "request" in want:
        ranked = want["request"]["query"] == "top_players"
        if request and not ranked:
            same_stat = "stat" not in want["request"] or stats_asked(want["request"]) <= stats_asked(request)
            return same_stat and without_links(want["proof"]) == without_links(given["proof"])
    got = totals(request, given["proof"]) if request else given["proof"]
    rows = want["rows"] if "rows" in want else totals(want["request"], want["proof"])
    if "request" in want and want["request"]["query"] == "team_season_record" and got:
        rows = [{k: v for k, v in rows[0].items() if k in got[0]} or rows[0]]
    if request and "season" in rows[0] and all("season" in r for r in given["proof"]):
        got = [{**total, "season": season} for season in sorted({r["season"] for r in given["proof"]} - {"All seasons"})
               for total in totals(request, [r for r in given["proof"] if r["season"] == season])]
    if ranked:
        if names_another(rows, got, given["headline"]):
            return False
        got = got[:len(rows)]
    elif len(rows) == 1 and len(got) > 1:
        return in_headline(rows[0], given["headline"]) and any(row_matches(rows[0], g) for g in got)
    return len(got) == len(rows) and all(any(row_matches(r, g) for g in got) for r in rows)


def ask_once(connect, run_sql, ai, case):
    with connect() as conn:
        want = expected(conn, case)
        state = {"step": None, "request": None, "sql": []}
        try:
            given = respond_picking(Ask(question=case["question"]), conn, ai, state, run_sql)
        except (Stopped, ConnectionError, psycopg.OperationalError):
            raise
        except Exception as e:
            given = {"message": repr(e)}
        done = {"case": case, "given": given, "picked": state.get("picked", [])}
        if "headline" not in given:
            return {**done, "verdict": "neither", "want": want}
        for attempt in range(2):
            if want and is_correct(want, given):
                return {**done, "verdict": "correct", "want": want}
            want = expected(conn, case)
        return {**done, "verdict": "wrong" if want else "neither", "want": want}


def ask(connect, run_sql, ai, case):
    try:
        return ask_once(connect, run_sql, ai, case)
    except (ConnectionError, psycopg.OperationalError):
        time.sleep(WAITS[0])
        return ask_once(connect, run_sql, ai, case)


def run(connect, run_sql, ai, cases, passes):
    results = []
    with ThreadPoolExecutor(WORKERS) as pool:
        futures = [pool.submit(ask, connect, run_sql, ai, case) for _ in range(passes) for case in cases]
        try:
            for done in as_completed(futures):
                results.append(done.result())
                if len(results) % 50 == 0:
                    print(f"{len(results)} of {len(futures)} asked, ${ai.spent:.4f} spent", flush=True)
        except (Exception, KeyboardInterrupt) as e:
            pool.shutdown(cancel_futures=True)
            return results, str(e) or type(e).__name__
    return results, None


def summarise(results, answer_type):
    asked = [r for r in results if r["case"]["answer_type"] == answer_type]
    if not asked:
        return None
    correct, wrong = (sum(r["verdict"] == o for r in asked) / len(asked) for o in ("correct", "wrong"))
    least, most = BAR[answer_type]
    return {
        "questions": len({r["case"]["question"] for r in asked}),
        "correct_pct": round(100 * correct, 2),
        "wrong_pct": round(100 * wrong, 2),
        "bar_met": correct >= least and wrong <= most,
    }


def expected_cost(ai, cases, passes):
    def call(prompt):
        return ai.cost(input=(len(prompt) + 400) / 4, output=OUTPUT_TOKENS)

    base = call(answer.PICK)
    each = {"verified": base, "computed": base + (CALLS["computed"] - 1) * call(answer.COMPUTE)}
    return passes * sum(each[c["answer_type"]] for c in cases), round(passes * sum(CALLS[c["answer_type"]] for c in cases))


def report(results):
    for r in sorted(results, key=lambda r: (r["verdict"], r["case"]["question"])):
        if r["verdict"] == "correct":
            continue
        want = r["want"] and (r["want"].get("rows") or totals(r["want"]["request"], r["want"]["proof"]))
        print(f"\n{r['verdict'].upper()} ({r['case']['answer_type']}): {r['case']['question']}")
        print(f"  got:      {r['given'].get('headline') or r['given'].get('message')}")
        print(f"  expected: {[{k: str(v) for k, v in row.items()} for row in want[:5]] if want else 'no longer in the data'}")
        if r["picked"]:
            print(f"  picked:   {'; '.join(r['picked'])} (the first choice)")
        if r["given"].get("sql"):
            print(f"  sql:      {r['given']['sql']}")
    held = [r for r in results if r["picked"]]
    print(f"\n{len(held)} of {len(results)} answers followed a first choice, {sum(r['verdict'] == 'wrong' for r in held)} of them wrong")
    for expected_type, other in (("verified", "computed"), ("computed", "verified")):
        switched = sorted({r["case"]["question"] for r in results
                           if r["case"]["answer_type"] == expected_type and "headline" in r["given"] and r["given"]["answer_type"] == other})
        print("\n  ".join([f"{expected_type.title()} cases that got a {other.title()} Answer: {len(switched)}", *switched]))
    for answer_type in BAR:
        if s := summarise(results, answer_type):
            print(f"{answer_type}: {s['correct_pct']}% correct, {s['wrong_pct']}% wrong, {s['questions']} questions, bar {'met' if s['bar_met'] else 'missed'}")


def read_only():
    conn = db.connect()
    conn.read_only = True
    return conn


def dollars(text):
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be above zero")
    return value


def main(argv=None):
    if os.environ.get("CI"):
        sys.exit("The paid test runner never runs in CI.")
    parser = argparse.ArgumentParser(prog="app.accuracy", description="Asks the test set for real and scores it. Costs money only with --spend.")
    parser.add_argument("--spend", type=dollars, metavar="USD", help="make the paid AI calls, and stop before they cost more than this")
    parser.add_argument("--sample", type=int, metavar="N", help="ask N questions once, without saving the run")
    parser.add_argument("--model", default=answer.MODEL)
    parser.add_argument("--effort", default="low", choices=EFFORTS)
    parser.add_argument("--prices", nargs=4, type=dollars, metavar=("INPUT", "OUTPUT", "CACHED", "CACHE_WRITE"), help="USD per million tokens, needed for another model")
    args = parser.parse_args(argv)
    if args.model != answer.MODEL and not args.prices:
        parser.error("--prices is needed for a model the site does not use")
    if args.sample is not None and args.sample < 1:
        parser.error("--sample must be at least 1")
    prices = dict(zip(("input", "output", "cached", "cache_write"), args.prices)) if args.prices else answer.USD_PER_MILLION_TOKENS

    with read_only() as conn:
        cases, skipped = [], []
        for case in questions(db.current_season(conn)):
            (cases if expected(conn, case) else skipped).append(case)
        saves = conn.execute("select to_regclass('test_runs') as t").fetchone()["t"]
    for case in skipped:
        print(f"Skipped, no single expected answer in the data: {case['question']}")
    if args.sample:
        n = min(args.sample, len(cases))
        cases = [cases[i * len(cases) // n] for i in range(n)]
    passes = 1 if args.sample else PASSES
    ai = CappedAI(None, args.model, args.effort, prices, args.spend or 0)
    cost, calls = expected_cost(ai, cases, passes)
    print(f"{args.model}, {args.effort} effort: {len(cases)} questions x {passes}, about {calls} AI calls and ${cost:.4f} without caching")
    if not args.spend:
        print("Nothing was asked. Add --spend USD to pay for it, with USD as the most it may cost.")
        return 0
    if not args.sample and {c["answer_type"] for c in cases} != set(BAR):
        sys.exit("A full run needs Verified and Computed questions with an expected answer. Nothing was asked.")
    if not args.sample and not saves:
        sys.exit("The test_runs table does not exist yet. Run the sync once, then try again. Nothing was asked.")

    ai.client = answer.ai_client().with_options(max_retries=0, timeout=120)
    results, stopped = run(read_only, ai_db.query, ai, cases, passes)
    report(results)
    print(f"{ai.calls} AI calls, ${ai.spent:.4f}")
    if stopped:
        print(f"Stopped early after {len(results)} of {len(cases) * passes}, so not saved: {stopped}")
        return 1
    if args.sample:
        print("A sample is not saved.")
        return 0
    with db.connect() as conn:
        db.save_test_run(conn, {
            "setup": f"{args.model}, {args.effort} effort",
            "prompt_version": answer.PROMPT_VERSION,
            "passes": passes,
            "cost_usd": round(ai.spent, 6),
            **{f"{t}_{k}": v for t in BAR for k, v in summarise(results, t).items()},
        })
    print("Saved to test_runs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
