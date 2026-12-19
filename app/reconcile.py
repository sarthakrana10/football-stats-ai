from app import db, espn

LEAGUE_PHASE_ONLY = {"uefa.champions"}
FIELDS = {"played": "gamesPlayed", "won": "wins", "drawn": "ties", "lost": "losses",
          "goals for": "pointsFor", "goals against": "pointsAgainst"}


def ours(results, limit):
    games = [(r["goals_for"], r["goals_against"]) for r in results][:limit]
    return {
        "played": len(games),
        "won": sum(f > a for f, a in games),
        "drawn": sum(f == a for f, a in games),
        "lost": sum(f < a for f, a in games),
        "goals for": sum(f for f, _ in games),
        "goals against": sum(a for _, a in games),
    }


def table_mismatches(conn, competition):
    stored = db.standings(conn, competition)
    if not stored:
        return []
    by_team = {}
    for r in db.team_results(conn, competition, stored["season"]):
        by_team.setdefault(r["team_id"], []).append(r)
    found = []
    for group in stored["groups"]:
        for row in group["rows"]:
            theirs = {k: int(row["stats"][v]) for k, v in FIELDS.items()}
            limit = theirs["played"] if competition in LEAGUE_PHASE_ONLY else None
            mine = ours(by_team.get(row["team_id"], []), limit)
            found += [
                f"{competition} {row['team']} {k}: ESPN {theirs[k]}, ours {mine[k]}"
                for k in FIELDS
                if theirs[k] != mine[k]
            ]
    return found


def scorer_mismatches(conn, competition):
    listed = espn.parse_scorers(espn.scorers(competition))
    stored = db.season_goals(conn, competition, listed["season"])
    moved = {pid for pid, (_, _, clubs, _) in stored.items() if clubs > 1}
    mine = {pid: (name, goals, recent) for pid, (name, goals, _, recent) in stored.items() if pid not in moved}
    lowest = min((g for _, g in listed["goals"].values()), default=0)
    found = []
    for player_id, (name, goals) in listed["goals"].items():
        if player_id in moved:
            continue
        _, have, recent = mine.get(player_id, (name, 0, 0))
        if goals in (have, have - recent) or (competition in LEAGUE_PHASE_ONLY and have > goals):
            continue
        found.append(f"{competition} {name} goals: ESPN {goals}, ours {have}")
    if listed["goals"] and competition not in LEAGUE_PHASE_ONLY:
        found += [
            f"{competition} {name} goals: not in ESPN's list, ours {goals}"
            for player_id, (name, goals, recent) in mine.items()
            if player_id not in listed["goals"] and goals - recent > lowest
        ]
    return found


def mismatches(conn, competition):
    return table_mismatches(conn, competition) + scorer_mismatches(conn, competition)
