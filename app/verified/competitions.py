"""The Verified queries about a whole competition: its players and its table."""
from app import db, names
from app.card import count, the
from app.rules import COVERAGE, stat_name, stats_note
from app.verified.shared import ACROSS_LEAGUES, AGAINST, COMPETITIONS, STAT_KEYS, WORST, Definition, every_row, names_or_count, nothing, number, player_url, wants_else


def find_top(conn, request):
    team, competition = request._named["team"] if request.team else None, COMPETITIONS.get(request.competition)
    title = team["name"] if team else competition or ("All five leagues" if request.competition else "All competitions")
    if competition and not team:
        # The title already names it.
        request._scope = request._scope.removesuffix(f" in {the(competition)}")
    rows = db.top_players(conn, STAT_KEYS[request.stat], request.limit, team and team["id"], request.only())
    if not rows:
        where = f" for {title}" if team else f" in {the(title)}" if competition else ""
        return nothing(request, db.current_season(conn), f"No {request.stat} recorded{where}")
    best = rows[0]["total"]
    leaders = names.leaders(conn, "players", [r for r in rows if r["total"] == best])
    return {
        "proof": [{"rank": 1 + sum(o["total"] > r["total"] for o in rows), "player": r["name"], "total": r["total"], "url": player_url(r["player_id"])} for r in rows],
        "seasons": request._seasons,
        "facts": {"title": title, "leaders": [r["name"] for r in leaders], "best": best},
        # A button is about the leader, who may share his name with another player.
        "names": {leaders[0]["name"]: leaders[0]["player_id"]},
    }


def top_headline(request, found):
    shown, limit = len(found["proof"]), request.limit
    ties = f" ({shown} players, as ties at the cut-off are included)" if shown > limit else ""
    # The title already says it is over all five.
    return f"{found['facts']['title']}, most {request.stat}{request._scope.removesuffix(f' {ACROSS_LEAGUES}')}: top {min(limit, shown)}{ties}"


def top_summary(request, found):
    leaders, best = found["facts"]["leaders"], found["facts"]["best"]
    return f"{names_or_count(leaders, 'players')} {'leads' if len(leaders) == 1 else 'lead'} with {best}."


def top_card(request, found, question):
    title, leaders, best = (found["facts"][k] for k in ("title", "leaders", "best"))
    named, one = request.team or request.competition in COMPETITIONS, request.stat[:-1]
    return {
        "tab": f"{title if named else 'Top'} {'scorers' if request.stat == 'goals' else 'assists'}",
        "number": best, "unit": one if best == 1 else request.stat,
        "say": f"{names_or_count(leaders, 'players')} {'leads' if len(leaders) == 1 else 'lead'} {f'{the(title)} ' if named else ''}with {count(best, one)}{request._scope}{'' if named or request.competition else ' in all competitions'}.",
        "bars": [{"name": r["player"], "value": r["total"]} for r in found["proof"]],
        "chips": ["And assists?" if request.stat == "goals" else "And goals?", f"{leaders[0]} last 5 games", *([f"{title} last 5 games" if request.team else f"{title} table"] if named else [])],
    }


TOP_PLAYERS = Definition(
    label="Top players",
    blanks=("stat", "team", "competition", "limit", "season", "venue"),
    stats=("goals", "assists"),
    defaults={},
    every_season=False,
    needed=("stat",),
    without=None,
    prompt="""the players ranked by goals or assists, in one competition or in all of them, for every team or for one team, such as "Top 5 scorers in the Premier League" or "Arsenal's top scorer".
- stat: "goals" for scorers, "assists" for assist providers.
- team: the team's name exactly as written in the question, if it asks about one team's players. Otherwise null.
- limit: how many players. If the question gives no number, use 10.
- competition, season and venue.""",
    rules_out=lambda request, question: False,
    find=find_top,
    headline=top_headline,
    summary=top_summary,
    card=top_card,
    score=lambda request, rows: [{"player": r["player"], "total": r["total"]} for r in rows],
    any_columns=False,
    ranked=True,
)


TABLE_COLUMNS = {
    "gamesPlayed": "played",
    "wins": "won",
    "ties": "drawn",
    "losses": "lost",
    "pointsFor": "for",
    "pointsAgainst": "against",
    "pointDifferential": "difference",
    "points": "points",
}


def find_table(conn, request):
    name, table = COMPETITIONS[request.competition], db.standings(conn, request.competition)
    if not table or not any(g["rows"] for g in table["groups"]):
        return {"message": f"No table for {name} has been loaded yet."}
    groups = table["groups"]
    deductions = any(r["stats"].get("deductions") for g in groups for r in g["rows"])
    proof = []
    for g in groups:
        for r in g["rows"]:
            rank = r["stats"].get("rank", "")
            row = {"rank": int(rank) if rank.isdigit() else rank, "team": r["team"]}
            if len(groups) > 1:
                row["group"] = g["name"]
            row.update({label: r["stats"].get(key, "") for key, label in TABLE_COLUMNS.items()})
            if deductions:
                row["deductions"] = r["stats"].get("deductions", "")
            row["url"] = f'https://www.espn.com/soccer/team/_/id/{r["team_id"]}'
            proof.append(row)
    return {"proof": proof, "seasons": [table["season"]], "facts": {"competition": name}}


def table_headline(request, found):
    return f"{found['facts']['competition']} table"


def table_summary(request, found):
    first = found["proof"][0]
    return f"{first['team']} top {first.get('group', 'the table')} on {first['points']} points."


def table_card(request, found, question):
    name, rows = found["facts"]["competition"], found["proof"]
    competition, first = the(name), rows[0]["team"]
    made = {"tab": f"{name} table", "chips": [f"{first} last 5 games", f"Top scorers in {competition}"]}
    points = [str(r["points"]) for r in rows]
    if len(rows) < 2 or "group" in rows[0] or not all(p.isdigit() for p in points):
        return {**made, "say": f"Here's {competition} table."}
    gap = int(points[0]) - int(points[1])
    lead = f"{count(gap, 'point')} clear" if gap > 0 else f"level on points with {rows[1]['team']}"
    return {
        **made, "number": int(points[0]), "unit": "points", "say": f"{first} are top of {competition}, {lead}.",
        "bars": [{"name": r["team"], "value": int(p)} for r, p in zip(rows, points)],
    }


COMPETITION_TABLE = Definition(
    label="Competition table",
    blanks=("competition",),
    stats=(),
    defaults={},
    every_season=False,
    needed=("competition",),
    without='Please name a competition, for example "Show me the Premier League table".',
    prompt="""a competition's league table or standings this season, such as "Show me the Premier League table" or "Which Bundesliga team has the most points?". Points only at home, only away or in another season are team_ranking.
- competition.""",
    rules_out=lambda request, question: False,
    find=find_table,
    headline=table_headline,
    summary=table_summary,
    card=table_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)


def find_rates(conn, request):
    word, season = stat_name(request.stat), request._seasons[0]
    if season < COVERAGE[request.stat]:
        return {"message": stats_note([request.stat], COVERAGE[request.stat])}
    top, bottom, flag = db.rate_parts(request.stat)
    counted, per_match = db.QUALIFIED[flag]
    rows = db.rate_ranking(conn, request.stat, request.limit, request.competition, season)
    if not rows:
        return nothing(request, db.current_season(conn), f"No player has played enough to be ranked by {word}")
    leaders = names.leaders(conn, "players", [r for r in rows if r["pos"] == 1])
    return {
        "proof": [{
            "rank": r["pos"], "player": r["player"], "club": r["team"], stat_name(top).replace("+", "and"): number(r["top"]), stat_name(bottom): number(r["bottom"]),
            word: number(r["rate"]), "url": player_url(r["player_id"]),
        } for r in rows],
        "seasons": request._seasons,
        "facts": {"leaders": [r["player"] for r in leaders], "best": number(rows[0]["rate"])},
        "cutoff_note": f"Only players with at least {per_match} {stat_name(counted)} for each match their club has played in the competition.",
        "names": {leaders[0]["player"]: leaders[0]["player_id"]},
    }


def rates_headline(request, found):
    return f"Best {stat_name(request.stat)}{request._scope}: {names_or_count(found['facts']['leaders'], 'players')} with {found['facts']['best']}"


def rates_summary(request, found):
    return f"{names_or_count(found['facts']['leaders'], 'players', '')}: {found['facts']['best']} {stat_name(request.stat)}."


def rates_card(request, found, question):
    word, leaders, best = stat_name(request.stat), found["facts"]["leaders"], found["facts"]["best"]
    percent, unit = "%" if word.endswith(" %") else "", word.removesuffix(" %")
    return {
        "tab": f"Best {unit}", "number": best, "unit": f"{percent} {unit}".strip(),
        "say": f"{names_or_count(leaders, 'players')} {'has' if len(leaders) == 1 else 'have'} the best {unit}{request._scope}, with {best}{percent}.",
        "line": found["cutoff_note"],
        "bars": [{"name": r["player"], "value": r[word]} for r in found["proof"]],
        "chips": [f"{leaders[0]} last 5 games"],
    }


def rates_rules_out(request, question):
    # A rate is ranked in one season, as Qualified is counted season by season.
    words = r"\b(?:at least|min|minimum)\b|\b(?:more than|over|under) \d|\b(?:defender|midfielder|striker|forward|winger|full-?back|goalkeeper|teenager)s?\b"
    return request.season == "every" or wants_else(request, question, rf"{WORST}|{AGAINST}|{words}")


RATE_RANKING = Definition(
    label="Rate ranking",
    blanks=("stat", "competition", "limit", "season"),
    stats=(*(f"{c}_per90" for c in db.PER90), *db.RATIOS),
    defaults={},
    every_season=False,
    needed=("stat", "competition"),
    without=None,
    prompt="""the players ranked by a rate in one competition, best first, such as "Best goals per 90 in Serie A" or "Best finisher in the Premier League". If the question names no competition, one team or a minimum of its own, the query is "none".
- stat: the rate, such as "goals_per90" for goals per 90 or per 90 minutes.
- limit: how many players. If the question gives no number, use 10.
- competition and season.""",
    rules_out=rates_rules_out,
    find=find_rates,
    headline=rates_headline,
    summary=rates_summary,
    card=rates_card,
    score=lambda request, rows: [{"player": r["player"], request["stat"]: r[stat_name(request["stat"])]} for r in rows],
    any_columns=False,
    ranked=False,
)
