"""The Verified queries about one team or two."""
import re
from itertools import groupby

from app import db, names
from app.card import STRIP_GAMES, by_season_card, count, names_list, natural, short_date, team_strip, whose
from app.rules import ALL_COMPETITIONS, stat_name
from app.verified.shared import (
    AGAINST, AVERAGES, COMPETITIONS, LEAGUES, LEAST, MOST_NAMED, RATES, WORST, Definition, every_row, match_url, names_or_count, nothing, only_found, plural, results_url, season_lines,
    split, team_match, wants_else,
)

# Points are for one club, two clubs or a ranking, but not season by season.
TEAM_STATS = tuple(stat for stat in db.TEAM_COUNTS if stat != "points")

DEDUCTIONS = ", before any points deductions"
# The AI decides what points the question means. If it misses that they are of another kind, these words only make code step back.
OTHER_POINTS = (
    rf"{RATES}|\b(?:points|pts)[- ]per\b|goal difference|\bdrop|deduct|\blost (?:\w+ )?points|\bpoints lost|\b(?:each other|between them|meetings?|head[- ]to[- ]head)\b"
    r"|\b(?:first|last|past|latest|opening|after) (?:\w+ )?(?:games?|match(?:es)?|matchdays?|rounds?)\b|\bhalf[- ]?time\b|\bfrom behind\b|\blosing positions?\b|\bneed|\brequire|\bto (?:win|reach|qualify|stay|avoid|finish|catch|overtake)\b")
# The same for one club's points and a ranking by them, which are never about an opponent, the best season or the gap to another club.
NOT_A_TOTAL = rf"{WORST}|{AGAINST}|\b(?:each|per|by|a|one|any|single) season\b|\b(?:off|behind|ahead|clear|adrift|short|gap)\b|\baway from\b(?! home)"


def points_blank(whose):
    return f'''"points" only if the question asks for {whose} whole total of league points over whole seasons, for all its matches or only those at home or away. If it sets any further condition on which matches or which points count, asks for a rate, or means points of any other kind, the query is "none".'''


def other_points(request, question, words=OTHER_POINTS):
    """Whether a request for points is about points no Verified query counts. They count League matches only."""
    return request.competition not in ("league", *LEAGUES) or bool(ALL_COMPETITIONS.search(question)) or wants_else(request, question, words)


def points_headline(request, totals):
    return "; ".join(f"{name}: {plural(total['points'], 'point')}" for name, total in totals.items()) + request._scope + DEDUCTIONS


def points_summary(totals):
    return " ".join(f"{name}: {plural(total['points'], 'point')} from {plural(total['played'], 'match')}." for name, total in totals.items())


def record_lines(request, team, rows, current):
    """A team's record in each competition, or in each season. The last line is the total."""
    column, groups = split(request, rows)

    def line(name, rows, **where):
        columns = ("played", "won", "drawn", "lost", "goals_for", "goals_against", "clean_sheets", *(["points"] if request.stat == "points" else []))
        total = {k: sum(r[k] for r in rows) for k in columns}
        return {column: name, **{k.replace("goals_", "goals ").replace("_", " "): v for k, v in total.items()}, "url": results_url(team["id"], current, **where)}

    lines = [line(part, found, season=found[0]["season"], competition=None if column == "season" else found[0]["competition"]) for part, found in groups.items()]
    if len(groups) > 1:
        lines.append(line(f"All {column}s", rows, season=None if column == "season" else request._seasons[0]))
    return lines


def results_text(won, drawn, lost):
    return f"{plural(won, 'win')}, {plural(drawn, 'draw')} and {plural(lost, 'loss')}"


def record_parts(total):
    """A record in words: its results, its goals and its clean sheets."""
    return (
        results_text(total["won"], total["drawn"], total["lost"]),
        f'{plural(total["goals for"], "goal")} for and {total["goals against"]} against',
        plural(total["clean sheets"], "clean sheet"),
    )


def record_text(total):
    return ", ".join(record_parts(total))


def find_form(conn, request):
    team = request._named["team"]
    rows = db.recent_team_matches(conn, team["id"], request.games, request.only())
    if not rows:
        return {"message": f"{team['name']} has no matches{request._scope} in the last five seasons."}
    proof = [team_match(r) for r in rows]
    won, drawn, lost = (sum(r["result"].startswith(k) for r in proof) for k in ("Win", "Draw", "Loss"))
    return {
        "proof": proof, "seasons": sorted({r["season"] for r in rows}),
        "facts": {"team": team["name"], "won": won, "drawn": drawn, "lost": lost, "matches": len(rows), "short": len(rows) < request.games},
    }


def form_text(request, facts):
    return f"{results_text(facts['won'], facts['drawn'], facts['lost'])} in their last {plural(facts['matches'], 'match')}{request._scope}"


def form_headline(request, found):
    facts = found["facts"]
    return f"{facts['team']}: {form_text(request, facts)}" + (f" ({only_found(facts['matches'])})" if facts["short"] else "")


def form_summary(request, found):
    latest = found["proof"][0]
    return f"Latest: {latest['result']} against {latest['opponent']} ({latest['venue']}), {latest['score']}, on {latest['date']}."


def form_card(request, found, question):
    facts = found["facts"]
    made = {
        "tab": facts["team"], "say": natural(f"{facts['team']} have {form_text(request, facts)}"),
        "line": f"{only_found(facts['matches']).capitalize()}." if facts["short"] else "",
        "chips": ["What about this season?", "How many clean sheets this season?"],
        "number": facts["won"], "unit": "win" if facts["won"] == 1 else "wins",
    }
    if facts["matches"] <= STRIP_GAMES:
        made["strip"] = team_strip(found["proof"])
    return made


TEAM_RECENT_FORM = Definition(
    label="Team recent form",
    blanks=("team", "games", "competition", "venue"),
    stats=(),
    defaults={},
    every_season=False,
    needed=("team",),
    without=None,
    prompt="""one team's results over its last N matches, such as "How has Arsenal performed in their last 5 games?" or "Barcelona's last 5 Champions League games".
- team: the team's name exactly as written in the question.
- games: N. If the question gives no number, use 5.
- competition and venue.""",
    rules_out=lambda request, question: False,
    find=find_form,
    headline=form_headline,
    summary=form_summary,
    card=form_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)


def find_record(conn, request):
    team, current = request._named["team"], db.current_season(conn)
    rows = db.team_season_record(conn, team["id"], request.only())
    if not rows:
        return nothing(request, current, f"{team['name']} has no matches")
    proof = record_lines(request, team, rows, current)
    column, groups = split(request, rows)
    return {"proof": proof, "seasons": request._seasons, "facts": {"team": team["name"], "total": proof[-1], "by": column, "played_in": list(groups)}}


def record_headline(request, found):
    name, total = found["facts"]["team"], found["facts"]["total"]
    return points_headline(request, {name: total}) if request.stat == "points" else f"{name}: {record_text(total)}{request._scope}"


def record_summary(request, found):
    facts = found["facts"]
    if request.stat == "points":
        return points_summary({facts["team"]: facts["total"]})
    return f"Played in {'the ' if facts['by'] == 'competition' else ''}{names_list(facts['played_in'])}."


def record_card(request, found, question):
    name, total = found["facts"]["team"], found["facts"]["total"]
    results, goals, sheets = record_parts(total)
    made = {"tab": f"{name}, season", "chips": ["And in their last 5 games?" if "this season" in request._scope else "What about this season?"]}
    if request.stat == "points":
        points = plural(total["points"], "point")
        return {**made, "number": total["points"], "unit": points.split()[1], "say": natural(f"{name} have {points}{request._scope}{DEDUCTIONS}"), "line": natural(results)}
    if re.search(r"clean[- ]sheet", question, re.I):
        n = total["clean sheets"]
        return {**made, "number": n, "unit": "clean sheet" if n == 1 else "clean sheets", "say": natural(f"{name} have kept {sheets}{request._scope}"), "line": natural(results)}
    won = total["won"]
    return {**made, "number": won, "unit": "win" if won == 1 else "wins", "say": natural(f"{name} have {results}{request._scope}"), "line": natural(f"{goals}, {sheets}")}


def record_rules_out(request, question):
    if request.stat == "points":
        return other_points(request, question, rf"{OTHER_POINTS}|{NOT_A_TOTAL}|\b(?:most|best|highest)\b")
    return bool(re.search(r"\b(?:points?|pts)\b", question, re.I))


TEAM_SEASON_RECORD = Definition(
    label="Team season record",
    blanks=("team", "stat", "competition", "season", "venue"),
    stats=(*TEAM_STATS, "points"),
    defaults={},
    every_season=False,
    needed=("team",),
    without=None,
    prompt=f"""one team's wins, draws, losses, goals, clean sheets and points in a season, or added up over every season, such as "What's Barcelona's win/loss record this season?", "Arsenal's home record", "How many clean sheets has Liverpool kept?" or "How many points did Villarreal get last season?".
- team: the team's name exactly as written in the question.
- stat: {points_blank("the club's")} Null for anything but points, also for goals, wins or clean sheets.
- competition, season and venue. For points, competition is "league" unless the question names one of the five leagues.""",
    rules_out=record_rules_out,
    find=find_record,
    headline=record_headline,
    summary=record_summary,
    card=record_card,
    # The last row is the total.
    score=lambda request, rows: [{k.replace(" ", "_"): v for k, v in rows[-1].items() if k not in ("competition", "season")}],
    any_columns=True,
    ranked=False,
)


def fixture(r):
    return {
        "date": r["kickoff"].date().isoformat(),
        "competition": COMPETITIONS.get(r["competition"], r["competition"]),
        "home": r["home"],
        "score": f'{r["home_score"]}-{r["away_score"]}',
        "away": r["away"],
    }


def meeting(r):
    result = "Draw"
    if r["home_score"] != r["away_score"]:
        result = f"{r['home'] if r['home_score'] > r['away_score'] else r['away']} win"
    elif r["home_shootout"] is not None and r["away_shootout"] is not None:
        high, low = sorted((r["home_shootout"], r["away_shootout"]), reverse=True)
        result = f"Draw ({r['home'] if r['home_shootout'] == high else r['away']} won {high}-{low} on penalties)"
    return {**fixture(r), "result": result, "url": match_url(r)}


def find_meetings(conn, request):
    first, second = request._named["team"], request._named["opponent"]
    if first["id"] == second["id"]:
        return {"message": "Please name two different teams."}
    if request.venue:
        # Home and away depend on which of the two teams is meant.
        plain, place = {"home": (" at home", "at home"), "away": (" away from home", "away")}[request.venue]
        request._scope = f" with {first['name']} {place}{request._scope.removeprefix(plain)}"
    rows = db.head_to_head(conn, first["id"], second["id"], request.games, request.only())
    if not rows and request._scope not in ("", " in the last five seasons"):
        return nothing(request, db.current_season(conn), f"{first['name']} and {second['name']} have not met")
    if not rows:
        return {"message": f"{first['name']} and {second['name']} have not met in the covered competitions over the last five seasons."}
    decided = [r["home_score"] > r["away_score"] if r["home_team_id"] == first["id"] else r["away_score"] > r["home_score"] for r in rows if r["home_score"] != r["away_score"]]
    return {
        "proof": [meeting(r) for r in rows], "seasons": request._seasons or sorted({r["season"] for r in rows}),
        "facts": {
            "teams": (first["name"], second["name"]), "wins": (sum(decided), len(decided) - sum(decided)), "draws": len(rows) - len(decided),
            "meetings": len(rows), "short": bool(request.games and len(rows) < request.games and not request._seasons),
        },
    }


def meetings_headline(request, found):
    facts = found["facts"]
    (one, two), (won, lost), n = facts["teams"], facts["wins"], facts["meetings"]
    return (
        f"{one} {plural(won, 'win')}, {two} {plural(lost, 'win')} and {plural(facts['draws'], 'draw')}"
        f" in their {'last ' if request.games else ''}{'meeting' if request.games and n == 1 else plural(n, 'meeting')}{request._scope}" + (f" ({only_found(n)})" if facts["short"] else "")
    )


def meetings_summary(request, found):
    latest = found["proof"][0]
    return f"Latest meeting: {latest['home']} {latest['score']} {latest['away']} on {latest['date']}."


def meetings_card(request, found, question):
    facts = found["facts"]
    (one, two), (won, lost), n = facts["teams"], facts["wins"], facts["meetings"]
    if n == 1:
        which = f"{'last' if request.games else 'only'} meeting{request._scope}"
        say = f"They drew their {which}." if won == lost else f"{one if won else two} won their {which}."
    else:
        ahead = f"{one} and {two} are level" if won == lost else f"{one if won > lost else two} have the edge over {two if won > lost else one}"
        say = natural(f"{ahead} in their {'last ' if request.games else ''}{n} meetings{request._scope}")
    made = {
        "tab": f"{one} v {two}", "versus": [{"name": one, "value": won}, {"name": two, "value": lost}], "say": say,
        "line": f"{one} {count(won, 'win')}, {two} {count(lost, 'win')}, {count(facts['draws'], 'draw')}." + (f" {only_found(n).capitalize()}." if facts["short"] else ""),
        "chips": [f"{one} last 5 games", f"{two} last 5 games"],
    }
    if n <= STRIP_GAMES:
        made["strip"] = [{"value": r["score"], "name": f"{r['home']} v {r['away']}", "note": r["date"][:4], "hit": False} for r in found["proof"]][::-1]
    return made


HEAD_TO_HEAD = Definition(
    label="Head-to-head",
    blanks=("team", "opponent", "games", "competition", "season", "venue"),
    stats=(),
    defaults={"games": None},  # Every meeting.
    every_season=False,
    needed=("team", "opponent"),
    without='Please name two teams, for example "Show the last 5 Liverpool vs Manchester City results".',
    prompt="""the matches between two teams, such as "Show the last 5 Liverpool vs Manchester City results", "Arsenal's home record against Chelsea" or "How many times have Everton beaten Fulham?".
- team: the first team's name exactly as written in the question. If venue is not null, the team that was at home or away.
- opponent: the second team's name exactly as written in the question.
- games: N if the question asks for the last N, also with the number in words. "The last match" or "their latest meeting" means 1. Null if it asks for a record or a count, such as wins, draws or how often they met: every meeting counts then. If it asks for neither, as in "Arsenal vs Chelsea", use 5.
- competition, season and venue.""",
    rules_out=lambda request, question: False,
    find=find_meetings,
    headline=meetings_headline,
    summary=meetings_summary,
    card=meetings_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)


TEAMS_HAVE = {
    "goals": "scored the most goals", "goals_conceded": "conceded the fewest goals", "clean_sheets": "kept the most clean sheets",
    "wins": "won the most games", "draws": "drawn the most games", "losses": "lost the most games",
    "points": "won the most points",
}


def find_ranking(conn, request):
    word, current = stat_name(request.stat), db.current_season(conn)
    # Over several competitions or seasons, or in a cup, some clubs play far fewer matches, and would concede the fewest goals just by that.
    uneven = request.stat == "goals_conceded" and (request.competition in (None, "league", "uefa.champions") or len(request._seasons) > 1)
    rows = db.team_ranking(conn, request.stat, request.limit, uneven, request.only())
    if not rows:
        return nothing(request, current, f"No {word} recorded")
    season = request._seasons[0] if len(request._seasons) == 1 else None
    found = {
        "proof": [{"rank": r["pos"], "team": r["name"], "played": r["played"], word: r["total"], "url": results_url(r["team_id"], current, season, request.competition)} for r in rows],
        "seasons": request._seasons,
        "facts": {"leaders": [r["name"] for r in names.leaders(conn, "teams", [r for r in rows if r["pos"] == 1])], "best": rows[0]["total"]},
    }
    if uneven:
        found["cutoff_note"] = f"Only clubs with at least {plural(rows[0]['cutoff'], 'match')}, half as many as the club with the most."
    return found


def ranking_headline(request, found):
    facts = found["facts"]
    return f"{'Fewest' if request.stat == 'goals_conceded' else 'Most'} {stat_name(request.stat)}{request._scope}: {names_or_count(facts['leaders'], 'clubs')} with {facts['best']}{DEDUCTIONS if request.stat == 'points' else ''}"


def ranking_summary(request, found):
    return f"{names_or_count(found['facts']['leaders'], 'clubs')} lead with {found['facts']['best']}."


def ranking_card(request, found, question):
    word, leaders, best = stat_name(request.stat), found["facts"]["leaders"], found["facts"]["best"]
    everywhere = "" if request.competition else " in all competitions"
    return {
        "tab": f"Clubs, {word}", "number": best, "unit": {"losses": "loss", "goals conceded": "goal conceded"}.get(word, word[:-1]) if best == 1 else word,
        "say": f"{names_or_count(leaders, 'clubs')} have {TEAMS_HAVE[request.stat]}{request._scope}{everywhere}, with {best}{' each' if len(leaders) > 1 else ''}{DEDUCTIONS if request.stat == 'points' else ''}.",
        "line": found.get("cutoff_note", ""),
        "bars": [{"name": r["team"], "value": r[word]} for r in found["proof"]],
        "chips": ["And clean sheets?" if request.stat != "clean_sheets" else "And goals scored?", f"{leaders[0]} last 5 games"],
    }


def ranking_rules_out(request, question):
    if request.stat == "points":
        return other_points(request, question, rf"{OTHER_POINTS}|{NOT_A_TOTAL}")
    # Goals conceded are ranked from the fewest.
    other_end = r"\b(?:most|highest|worst|weakest|leakiest)\b" if request.stat == "goals_conceded" else WORST
    return wants_else(request, question, rf"{other_end}|{AVERAGES}|goal difference")


TEAM_RANKING = Definition(
    label="Team ranking",
    blanks=("stat", "competition", "limit", "season", "venue"),
    stats=(*TEAM_STATS, "points"),
    defaults={},
    every_season=False,
    needed=("stat",),
    without=None,
    prompt=f"""the teams ranked by one stat, such as "Which Premier League team has the most clean sheets?", "Best defence in Serie A" or "Which team won the most points on the road last season?". It can't rank from the other end, such as most goals conceded, fewest wins or fewest points: for those the query is "none".
- stat: "goals" for goals scored, "goals_conceded" for the fewest goals conceded or the best defence, "clean_sheets", "wins", "draws", "losses" or "points". {points_blank("each club's")} All the points in one of the five leagues this season, home and away together, are the competition_table.
- limit: how many teams. If the question gives no number, use 10.
- competition, season and venue. For points, competition is "league" unless the question names one of the five leagues.""",
    rules_out=ranking_rules_out,
    find=find_ranking,
    headline=ranking_headline,
    summary=ranking_summary,
    card=ranking_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)


def find_by_season(conn, request):
    team, column = request._named["team"], db.TEAM_COUNTS[request.stat][0]
    current = db.current_season(conn)
    rows = db.team_season_record(conn, team["id"], request.only())
    if not rows:
        return nothing(request, current, f"{team['name']} has no matches")
    word = stat_name(request.stat)
    played = {season: {"games": sum(r["played"] for r in found), word: sum(r[column] for r in found)} for season, found in split(request, rows)[1].items()}
    proof = season_lines(request, played, ("games", word), lambda season: results_url(team["id"], current, season, request.competition))
    return {"proof": proof, "seasons": request._seasons, "facts": {"team": team["name"], "totals": {r["season"]: r[word] for r in proof}, "played_in": list(played)}}


def by_season_headline(request, found):
    facts = found["facts"]
    return f"{facts['team']}: {stat_name(request.stat)}{request._scope}: " + ", ".join(f"{season} {total}" for season, total in facts["totals"].items())


def team_by_season_card(request, found, question):
    name = found["facts"]["team"]
    return by_season_card(request, found["proof"], name, name, "have", "And clean sheets?" if request.stat != "clean_sheets" else "And goals?")


def by_season_rules_out(request, question):
    # The Card shows the season with the most, and a best season is the one with the fewest goals conceded.
    return wants_else(request, question, rf"{WORST}|{AVERAGES}|{AGAINST}|goal difference" + (r"|\bbest\b" if request.stat == "goals_conceded" else ""))


TEAM_BY_SEASON = Definition(
    label="Team season by season",
    blanks=("team", "stat", "competition", "season", "venue"),
    stats=TEAM_STATS,
    defaults={"stat": "wins"},
    every_season=True,
    needed=("team",),
    without=None,
    prompt="""one team's stat with a number for each season, such as "Liverpool goals in each season" or "Arsenal's wins season by season".
- team: the team's name exactly as written in the question.
- stat: "goals", "goals_conceded", "clean_sheets", "wins", "draws" or "losses". If the question names no stat, use "wins".
- season: "every".
- competition and venue.""",
    rules_out=by_season_rules_out,
    find=find_by_season,
    headline=by_season_headline,
    summary=lambda request, found: f"Played in {names_list(found['facts']['played_in'])}.",
    card=team_by_season_card,
    score=lambda request, rows: [r for r in rows if r["games"] != "n/a"],
    any_columns=False,
    ranked=False,
)

# What each list of matches is called: its first, any of them, and in the Card's tab.
RESULTS = {
    "wins": ("biggest win", "wins", "biggest wins"),
    "losses": ("biggest defeat", "defeats", "biggest defeats"),
    "goals": ("highest-scoring match", "matches", "most goals"),
}


def find_biggest(conn, request):
    team, current = request._named.get("team"), db.current_season(conn)
    rows = db.biggest_results(conn, request.stat, team and team["id"], request.limit, request.only())
    if not rows:
        what = RESULTS[request.stat][1]
        return nothing(request, current, f"{team['name']} has no {what}" if team else f"No {what} recorded")
    size = "goals" if request.stat == "goals" else "goal difference"
    proof = [{"rank": r["pos"], **fixture(r), size: r["size"], "url": match_url(r)} for r in rows]
    top = [f"{r['home']} {r['score']} {r['away']}" for r in proof if r["rank"] == 1]
    # Two clubs can have the same score in more than one season.
    top = [f"{text} {run_dates(day, day)}" if top.count(text) > 1 else text for text, day in zip(top, (r["kickoff"].date() for r in rows))]
    return {"proof": proof, "seasons": request._seasons, "facts": {"team": team and team["name"], "top": top}}


def biggest_text(request, facts):
    top = facts["top"]
    shown = names_list(top) if len(top) <= MOST_NAMED else f"{len(top)} matches. The three most recent are {names_list(top[:MOST_NAMED])}"
    return f"{whose(facts['team']) if facts['team'] else 'The'} {RESULTS[request.stat][0]}{request._scope}: {shown}"


def biggest_summary(request, found):
    first = found["proof"][0]
    return f"Top of the list: {first['home']} {first['score']} {first['away']} on {first['date']}."


def biggest_card(request, found, question):
    rows, team = found["proof"], found["facts"]["team"]
    made = {
        "tab": f"{team or 'All clubs'}, {RESULTS[request.stat][2]}", "say": f"{biggest_text(request, found['facts'])}.",
        "chips": [f"{team} biggest {'defeat' if request.stat == 'wins' else 'win'}", f"{team} last 5 games"] if team else [],
    }
    if len(rows) <= STRIP_GAMES:
        made["strip"] = [{"value": r["score"], "name": f"{r['home']} v {r['away']}", "note": r["date"], "hit": r["rank"] == 1} for r in rows]
    return made


def biggest_rules_out(request, question):
    # A match belongs to both teams, so it is home or away only for one of them.
    both_teams = request.stat == "goals" and request.venue and not request.team
    return bool(both_teams or wants_else(request, question, rf"{LEAST}|{AGAINST}"))


BIGGEST_RESULTS = Definition(
    label="Biggest results",
    blanks=("team", "stat", "competition", "limit", "season", "venue"),
    stats=tuple(RESULTS),
    defaults={"limit": 5, "season": "every"},
    every_season=False,
    needed=("stat",),
    without=None,
    prompt="""the biggest wins or defeats, or the matches with the most goals, for one team or for every team, such as "Barcelona's biggest win this season" or "Highest-scoring matches in La Liga".
- team: the team's name exactly as written in the question, or null if it names none.
- stat: "wins" for the biggest wins, "losses" for the biggest or worst defeats, "goals" for the highest-scoring matches.
- limit: how many matches. If the question gives no number, use 5.
- competition, season and venue.""",
    rules_out=biggest_rules_out,
    find=find_biggest,
    headline=lambda request, found: biggest_text(request, found["facts"]),
    summary=biggest_summary,
    card=biggest_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)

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
    tied = [r for r in runs if len(r) == len(run)]
    return {
        "proof": [team_match(r) for each in tied for r in each], "seasons": request._seasons,
        "facts": {
            "team": team["name"], "length": len(run), "first": run[-1]["kickoff"].date(), "last": run[0]["kickoff"].date(),
            "going": run[0] is rows[0] and rows[0]["season"] == current, "tied": len(tied),
            "earlier": [(r[-1]["kickoff"].date(), r[0]["kickoff"].date()) for r in tied[1:MOST_NAMED]],
        },
    }


def streak_length(request, facts):
    return f"{whose(facts['team'])} longest {RUNS[request.stat][0]}{request._scope}: {plural(facts['length'], 'match')}"


def run_dates(first, last):
    first, last = map(short_date, (first, last))
    return f"on {last}" if first == last else f"from {first} to {last}"


def streak_ties(facts):
    """The other runs as long as this one: both if there are three, or the two before it if there are more."""
    if facts["tied"] == 1:
        return ""
    others = "The two before it were" if facts["tied"] > MOST_NAMED else "The other was" if facts["tied"] == 2 else "The others were"
    return f" It is the latest of {facts['tied']} runs this long. {others} {names_list([run_dates(*run) for run in facts['earlier']])}."


def streak_dates(facts):
    return run_dates(facts["first"], facts["last"]) + (", and it is still going" if facts["going"] else "")


def streak_headline(request, found):
    facts = found["facts"]
    return f"{streak_length(request, facts)}, {streak_dates(facts)}" + (f".{ties}" if (ties := streak_ties(facts)) else "")


def streak_summary(request, found):
    return f"From {found['facts']['first']} to {found['facts']['last']}."


def streak_card(request, found, question):
    facts = found["facts"]
    n, name, dates = facts["length"], facts["team"], streak_dates(facts)
    *_, one, more = RUNS[request.stat]
    made = {
        "tab": f"{name}, longest run", "number": n, "unit": one if n == 1 else more, "say": f"{streak_length(request, facts)}.",
        "line": f"{dates[0].upper()}{dates[1:]}.{streak_ties(facts)}",
        "chips": [f"{name} longest {'unbeaten' if request.stat != 'unbeaten' else 'winning'} run", f"{name} last 5 games"],
    }
    if n <= STRIP_GAMES:
        made["strip"] = team_strip(found["proof"][:n])
    return made


STREAK_WANTS_ELSE = rf"{LEAST}|{AGAINST}|\b(?:current(?! season)|currently|right now|now|at the moment|still|ongoing|winless|without (?:a )?win(?:ning)?)\b"

TEAM_STREAK = Definition(
    label="Team streak",
    blanks=("team", "stat", "competition", "season"),
    stats=tuple(RUNS),
    defaults={"season": "every"},
    every_season=False,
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
    any_columns=False,
    ranked=False,
)


def find_comparison(conn, request):
    pair = [request._named["team"], request._named["opponent"]]
    if pair[0]["id"] == pair[1]["id"]:
        return {"message": "Please name two different teams."}
    current = db.current_season(conn)
    proof, totals = [], {}
    for team in pair:
        rows = db.team_season_record(conn, team["id"], request.only())
        if not rows:
            return nothing(request, current, f"{team['name']} has no matches")
        lines = record_lines(request, team, rows, current)
        proof += [{"team": team["name"], **line} for line in lines]
        totals[team["name"]] = lines[-1]
    return {"proof": proof, "seasons": request._seasons, "facts": {"totals": totals}}


def comparison_records(facts):
    return [f"{name}: {record_text(total)}" for name, total in facts["totals"].items()]


def comparison_headline(request, found):
    if request.stat == "points":
        return points_headline(request, found["facts"]["totals"])
    return "; ".join(comparison_records(found["facts"])) + request._scope


def comparison_summary(request, found):
    if request.stat == "points":
        return points_summary(found["facts"]["totals"])
    return " ".join(f"{name} won {total['won']} of {total['played']}." for name, total in found["facts"]["totals"].items())


# The number the Card compares: the stat's name or the words that ask for it, its column, its name, and what the team with more of it has done.
COMPARED = (
    (r"\bpoints\b", "points", "points", "won more points"), (r"clean[- ]sheet", "clean sheets", "clean sheets", "kept more clean sheets"), (r"conced|defen[cs]", "goals against", "goals conceded", "conceded more goals"),
    (r"\blos[et]|\bloss|defeat", "lost", "losses", "lost more games"), (r"\bdr[ae]w[ns]?\b", "drawn", "draws", "drawn more games"),
    (r"goal|scor|attack", "goals for", "goals", "scored more goals"), ("", "won", "wins", "won more games"),
)


def comparison_card(request, found, question):
    totals = found["facts"]["totals"]
    asked = stat_name(request.stat) if request.stat else question
    column, word, have = next(rest for pattern, *rest in COMPARED if re.search(pattern, asked, re.I))
    scope = request._scope + (DEDUCTIONS if request.stat == "points" else "")
    one, two = totals
    ahead = max(totals, key=lambda name: totals[name][column])
    level = totals[one][column] == totals[two][column]
    return {
        "tab": f"{one} v {two}, season", "say": f"{one} and {two} are level on {word}{scope}." if level else f"{ahead} have {have}{scope}.",
        "versus": [{"name": name, "value": total[column]} for name, total in totals.items()],
        "line": " ".join(map(natural, comparison_records(found["facts"]))),
        "chips": [f"{one} v {two} last 5 meetings", f"{one} last 5 games", f"{two} last 5 games"],
    }


def comparison_rules_out(request, question):
    if request.stat == "points":
        return other_points(request, question)
    return wants_else(request, question, rf"{AVERAGES}|goal difference")


TEAM_COMPARISON = Definition(
    label="Team comparison",
    blanks=("team", "opponent", "stat", "competition", "season", "venue"),
    stats=(*TEAM_STATS, "points"),
    defaults={},
    every_season=False,
    needed=("team", "opponent"),
    without='Please name two teams, for example "Compare Arsenal and Chelsea this season".',
    prompt=f"""two teams' seasons side by side, such as "Compare Arsenal and Chelsea this season", "Who has scored more goals, Arsenal or Chelsea?" or "Milan or Juventus, who got more points last season?". Use it only if the question compares their seasons or a stat. For the matches between them, or if it isn't clear, as in "Arsenal vs Chelsea", use head_to_head.
- team: the first team's name exactly as written in the question.
- opponent: the second team's name exactly as written in the question.
- stat: {points_blank("each club's")} Null for anything but points, also for goals or wins.
- competition, season and venue. For points, competition is "league" unless the question names one of the five leagues.""",
    rules_out=comparison_rules_out,
    find=find_comparison,
    headline=comparison_headline,
    summary=comparison_summary,
    card=comparison_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)
