import json
import time
import urllib.error
import urllib.request

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
STANDINGS = "https://site.api.espn.com/apis/v2/sports/soccer"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues"
DETAILED = (
    "minutes", "expectedGoals", "expectedAssists", "shotAssists", "totalShots", "shotsOnTarget",
    "bigChanceCreated", "touches", "totalPasses", "accuratePasses", "effectiveTackles",
    "interceptions", "foulsCommitted", "foulsSuffered",
)


def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def finished_match_ids(competition, start, today):
    ids = []
    year, month = start.year, start.month
    while (year, month) <= (today.year, today.month):
        time.sleep(1)
        events = get(f"{BASE}/{competition}/scoreboard?dates={year}{month:02d}&limit=1000")["events"]
        assert len(events) < 1000, "ESPN capped the month: matches would be missing"
        ids += [e["id"] for e in events if e["status"]["type"]["completed"]]
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return ids


def summary(competition, match_id):
    return get(f"{BASE}/{competition}/summary?event={match_id}")


def player_detailed(competition, match_id, team_id, player_id):
    url = (
        f"{CORE}/{competition}/events/{match_id}/competitions/{match_id}"
        f"/competitors/{team_id}/roster/{player_id}/statistics/0"
    )
    try:
        return parse_detailed(get(url))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise


def parse_detailed(s):
    return {
        st["name"]: st["value"]
        for c in s["splits"]["categories"]
        for st in c["stats"]
        if st["name"] in DETAILED
    }


def shootout(competitor):
    score = competitor.get("shootoutScore")
    return None if score is None else int(score)


def standings(competition):
    return get(f"{STANDINGS}/{competition}/standings")


def scorers(competition):
    return get(f"{BASE}/{competition}/statistics")


def parse_scorers(s):
    leaders = next(x["leaders"] for x in s["stats"] if x["name"] == "goalsLeaders")
    return {
        "season": s["season"]["year"],
        "goals": {l["athlete"]["id"]: (l["athlete"]["displayName"], int(l["value"])) for l in leaders},
    }


def parse_standings(s):
    groups = [
        {
            "name": child["standings"]["name"],
            "rows": [
                {
                    "team_id": e["team"]["id"],
                    "team": e["team"]["displayName"],
                    "stats": {st["name"]: st["displayValue"] for st in e["stats"]},
                }
                for e in child["standings"]["entries"]
            ],
        }
        for child in s["children"]
    ]
    return {"season": s["season"]["year"], "groups": groups}



def parse_match(s):
    header = s["header"]
    comp = header["competitions"][0]
    side = {c["homeAway"]: c for c in comp["competitors"]}
    match = {
        "id": header["id"],
        "competition": header["league"]["slug"],
        "season": header["season"]["year"],
        "kickoff": comp["date"],
        "home_team_id": side["home"]["team"]["id"],
        "away_team_id": side["away"]["team"]["id"],
        "home_score": int(side["home"]["score"]),
        "away_score": int(side["away"]["score"]),
        "home_shootout": shootout(side["home"]),
        "away_shootout": shootout(side["away"]),
    }
    teams = [(c["team"]["id"], c["team"]["displayName"]) for c in comp["competitors"]]
    appearances = [
        {
            "player_id": p["athlete"]["id"],
            "player_name": p["athlete"]["displayName"],
            "team_id": r["team"]["id"],
            "started": p["starter"],
            "stats": {st["name"]: st["value"] for st in p.get("stats", [])},
        }
        for r in s["rosters"]
        for p in r["roster"]
        if p["starter"] or p["subbedIn"]
    ]
    return match, teams, appearances
