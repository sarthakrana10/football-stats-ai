"""The Verified queries about one team or two."""
from itertools import groupby

from app import db
from app.card import STRIP_GAMES, team_strip, whose
from app.verified.shared import AGAINST, LEAST, Definition, every_row, nothing, plural, team_match, wants_else

# Each run's name, which matches keep it going, and what one or more of them are called.
RUNS = {
    "wins": ("winning run", lambda r: r["goals_for"] > r["goals_against"], "win", "wins in a row"),
    "unbeaten": ("unbeaten run", lambda r: r["goals_for"] >= r["goals_against"], "game unbeaten", "games unbeaten"),
    "losses": ("losing run", lambda r: r["goals_for"] < r["goals_against"], "defeat", "defeats in a row"),
    "clean_sheets": ("run of clean sheets", lambda r: r["goals_against"] == 0, "clean sheet", "clean sheets in a row"),
}


def find_streak(conn, request):
    team, current = request._named["team"], db.current_season(conn)
    name, counts, *_ = RUNS[request.stat]
    rows = db.recent_team_matches(conn, team["id"], None, request.only())
    runs = [list(run) for kept, run in groupby(rows, key=counts) if kept]
    if not runs:
        return nothing(request, current, f"{team['name']} has no {name}" if rows else f"{team['name']} has no matches")
    # The newest matches come first, so of runs as long as each other this is the latest.
    run = max(runs, key=len)
    return {
        "proof": [team_match(r) for r in run], "seasons": request._seasons,
        "facts": {
            "team": team["name"], "length": len(run), "first": run[-1]["kickoff"].date(), "last": run[0]["kickoff"].date(),
            "going": run[0] is rows[0] and rows[0]["season"] == current, "tied": sum(len(r) == len(run) for r in runs),
        },
    }


def streak_length(request, facts):
    return f"{whose(facts['team'])} longest {RUNS[request.stat][0]}{request._scope}: {plural(facts['length'], 'match')}"


def streak_dates(facts):
    first, last = (f"{day.day} {day:%b %Y}" for day in (facts["first"], facts["last"]))
    return (f"from {first} to {last}" if facts["length"] > 1 else f"on {last}") + (", and it is still going" if facts["going"] else "")


def streak_headline(request, found):
    facts = found["facts"]
    return f"{streak_length(request, facts)}, {streak_dates(facts)}" + (f" (the latest of {facts['tied']} runs this long)" if facts["tied"] > 1 else "")


def streak_summary(request, found):
    return f"From {found['facts']['first']} to {found['facts']['last']}."


def streak_card(request, found, question):
    facts = found["facts"]
    n, name, dates = facts["length"], facts["team"], streak_dates(facts)
    *_, one, more = RUNS[request.stat]
    made = {
        "tab": f"{name}, longest run", "number": n, "unit": one if n == 1 else more, "say": f"{streak_length(request, facts)}.",
        "line": f"{dates[0].upper()}{dates[1:]}." + (f" It is the latest of {facts['tied']} runs this long." if facts["tied"] > 1 else ""),
        "chips": [f"{name} longest {'unbeaten' if request.stat != 'unbeaten' else 'winning'} run", f"{name} last 5 games"],
    }
    if n <= STRIP_GAMES:
        made["strip"] = team_strip(found["proof"])
    return made


STREAK_WANTS_ELSE = rf"{LEAST}|{AGAINST}|\b(?:current(?! season)|currently|right now|now|at the moment|still|ongoing|winless|without (?:a )?win(?:ning)?)\b"

TEAM_STREAK = Definition(
    label="Team streak",
    blanks=("team", "stat", "competition", "season"),
    stats=tuple(RUNS),
    defaults={},
    needed=("team", "stat"),
    without=None,
    prompt="""one team's longest run of matches, such as "Leverkusen's longest unbeaten run in 2023/24". For the run a team is on now, or a run of another kind (such as games without a win), the query is "none".
- team: the team's name exactly as written in the question.
- stat: "wins" for a winning run, "unbeaten", "losses" for a losing run, "clean_sheets" for a run of clean sheets.
- competition and season.""",
    rules_out=lambda request, question: wants_else(request, question, STREAK_WANTS_ELSE),
    find=find_streak,
    headline=streak_headline,
    summary=streak_summary,
    card=streak_card,
    score=every_row,
)
