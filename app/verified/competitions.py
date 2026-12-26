"""The Verified queries about a whole competition: its players and its table."""
import re
from collections import Counter

from app import db, names
from app.card import count, names_list, the
from app.rules import COVERAGE, NAMES_FIVE_SEASONS, SEASON_WORDS, finished, season_name, season_text, stat_name, stat_unit, stat_words, stats_note
from app.verified.shared import (
    ACROSS_LEAGUES, AGAINST, COMPETITION_BLANK, COMPETITIONS, LEAGUES, LEAST, RATES, WORST, Definition, every_row, names_or_count, nothing, number, player_url, results_url, wants_else,
)
from app.verified.teams import meeting


def find_top(conn, request):
    first = COVERAGE.get(request.stat, 0)
    if max(request._seasons) < first:
        return {"message": stats_note([request.stat], first)}
    team, competition = request._named["team"] if request.team else None, COMPETITIONS.get(request.competition)
    title = team["name"] if team else competition or ("All five leagues" if request.competition else "All competitions")
    if competition and not team:
        # The title already names it.
        request._scope = request._scope.removesuffix(f" in {the(competition)}")
    rows = db.top_players(conn, request.stat, request.limit, team and team["id"], request.only())
    if not rows:
        where = f" for {title}" if team else f" in {the(title)}" if competition else ""
        return nothing(request, db.current_season(conn), f"No {stat_name(request.stat)} recorded{where}")
    best = number(rows[0]["total"])
    note = {"coverage_note": f"Some of these players' games have no {stat_name(request.stat)}, and aren't counted."} if first and any(r["counted"] < r["games"] for r in rows) else {}
    leaders = names.leaders(conn, "players", [r for r in rows if r["total"] == best])
    return {
        "proof": [{
            "rank": r["pos"], "player": r["name"],
            **({"goals": r["goals"], "assists": r["assists"]} if request.stat == "goals_and_assists" else {}),
            "total": number(r["total"]),
            **({"games": r["games"], "games counted": r["counted"]} if first else {}),
            "url": player_url(r["player_id"]),
        } for r in rows],
        "seasons": request._seasons, **note,
        "facts": {"title": title, "leaders": [r["name"] for r in leaders], "best": best},
        # A button is about the leader, who may share his name with another player.
        "names": {leaders[0]["name"]: leaders[0]["player_id"]},
    }


def top_headline(request, found):
    shown, limit = len(found["proof"]), request.limit
    ties = f" ({shown} players, as ties at the cut-off are included)" if shown > limit else ""
    # The title already says it is over all five.
    return f"{found['facts']['title']}, most {stat_name(request.stat)}{request._scope.removesuffix(f' {ACROSS_LEAGUES}')}: top {min(limit, shown)}{ties}"


def top_summary(request, found):
    leaders, best = found["facts"]["leaders"], found["facts"]["best"]
    return f"{names_or_count(leaders, 'players')} {'leads' if len(leaders) == 1 else 'lead'} with {best}."


def top_card(request, found, question):
    title, leaders, best = (found["facts"][k] for k in ("title", "leaders", "best"))
    named, unit = request.team or request.competition in COMPETITIONS, stat_unit(request.stat, best)
    return {
        "tab": f"{title if named else 'Top'} {'scorers' if request.stat == 'goals' else stat_name(request.stat)}",
        "number": best, "unit": unit,
        "say": f"{names_or_count(leaders, 'players')} {'leads' if len(leaders) == 1 else 'lead'} {f'{the(title)} ' if named else ''}with {best} {unit}{request._scope}{'' if named or request.competition else ' in all competitions'}.",
        "bars": [{"name": r["player"], "value": r["total"]} for r in found["proof"]],
        "chips": ["And assists?" if request.stat == "goals" else "And goals?", f"{leaders[0]} last 5 games", *([f"{title} last 5 games" if request.team else f"{title} table"] if named else [])],
    }


TOP_PLAYERS = Definition(
    label="Top players",
    blanks=("stat", "team", "competition", "limit", "season", "venue"),
    stats=("goals", "assists", "goals_and_assists", "chances_created", "xg", "yellow_cards"),
    defaults={},
    every_season=False,
    needed=("stat",),
    without=None,
    prompt=f"""the players ranked by goals, assists, goals and assists together, chances created, xG or yellow cards, most first, in one competition or in all of them, for every team or for one team, such as "Top 5 scorers in the Premier League", "Arsenal's top scorer" or "Who has been booked the most?". For the fewest, or a stat per game or per 90, it isn't this query.
- stat: "goals" for scorers, "assists" for assist providers, "goals_and_assists" for goals and assists added up, "chances_created" for {stat_words("chances_created")}, "xg" for {stat_words("xg")}, "yellow_cards" for {stat_words("yellow_cards")}. For any other stat the query is "none".
- team: the team's name exactly as written in the question, if it asks about one team's players. Otherwise null.
- limit: how many players. If the question gives no number, use 10.
- competition, season and venue.""",
    rules_out=lambda request, question: bool(re.search(rf"{LEAST}|{RATES}|\bper 90\b", question, re.I)),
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


def find_titles(conn, request):
    current, player, team = db.current_season(conn), request._named.get("player"), request._named.get("team")
    leagues = LEAGUES if request.competition == "league" else [request.competition]
    request._seasons = [s for s in request._seasons if finished(s, current, request._today)]
    # Where the player or club played, as (competition, season, team).
    if player:
        played = {where: games for where, games in db.games_by_club(conn, player["id"], current - 4).items() if not team or where[2] == team["id"]}
    else:
        played = {(competition, season, club) for club, season, competition in db.clubs_played_in(conn, [team["id"]], current - 4)} if team else ()
    if not request._seasons:
        played_in = [c for c in leagues if any(where[:2] == (c, current) for where in played)] or leagues
        text = f"The {season_name(current)} season isn't finished yet."
        return {"message": text, "card": {"say": text, "chips": [f"{COMPETITIONS[c]} table" for c in played_in]}, "no_data": True}
    europe = request.competition == "uefa.champions"
    winners = db.finals(conn, request._seasons) if europe else db.league_winners(conn, request._seasons, leagues)
    only_club_counts = (player or team) and len(request._seasons) > 1
    # A final without a known winner leaves every count open, except for a club that wasn't in it.
    for r in [r for r in winners if not r["team_id"]]:
        in_the_final = any((r["competition"], r["season"], r[side]) in played for side in ("home_team_id", "away_team_id"))
        if in_the_final or not only_club_counts:
            return {"message": f"I don't have the result of the {season_name(r['season'])} Champions League final."}
    winners = [r for r in winners if r["team_id"]]
    if not winners:
        return {"message": f"I don't have a finished season of {the(COMPETITION_BLANK[request.competition])}."}
    club_season = lambda r: (r["competition"], r["season"], r["team_id"])
    won = [r for r in winners if club_season(r) in played]
    # Without a title, the Proof is who did win the Leagues they were in.
    rows = won or [r for r in winners if any(where[0] == r["competition"] and where[1] in request._seasons for where in played)] or winners
    counts = Counter(r["team_id"] for r in rows)
    clubs = sorted({r["team_id"]: {"team_id": r["team_id"], "name": r["team"], "titles": counts[r["team_id"]]} for r in rows}.values(), key=lambda c: (-c["titles"], c["name"]))
    leaders = names.leaders(conn, "teams", [c for c in clubs if c["titles"] == clubs[0]["titles"]])
    return {
        "proof": [{
            "season": season_name(r["season"]), "winner": r["team"], **({"games": played[club_season(r)]} if player and won else {}),
            **(meeting(r) if europe else {
                "competition": COMPETITIONS[r["competition"]], "points": r["points"], "goal difference": r["difference"],
                "url": results_url(r["team_id"], current, r["season"], r["competition"]),
            }),
        } for r in rows],
        "seasons": request._seasons,
        "facts": {"who": (player or team or {}).get("name"), "won": len(won), "leaders": [c["name"] for c in leaders], "clubs": clubs, "competitions": list(dict.fromkeys(COMPETITIONS[r["competition"]] for r in rows))},
    }


def by_club(rows):
    """The seasons each club won, in words, such as ["PSV in 2022/23 and 2024/25", "Ajax in 2023/24"]."""
    return [f"{club} in {names_list([r['season'] for r in rows if r['winner'] == club])}" for club in dict.fromkeys(r["winner"] for r in rows)]


def titles_sentence(request, found):
    """What the headline and the Card both say."""
    rows, facts = found["proof"], found["facts"]
    who, competitions, n = facts["who"], facts["competitions"], facts["won"]
    only, season = the(competitions[0]) if len(competitions) == 1 else None, rows[0]["season"] if len(request._seasons) == 1 else None
    if not who and season:
        won = [f"{r['winner']} won {the(r['competition'])}" for r in rows]
        return f"{won[0]} in {season}" if only else f"In {season}, {names_list(won)}"
    if not who:
        leaders = facts["leaders"]
        return (f"{names_or_count(leaders, 'clubs')} have won the most {competitions[0] if only else 'league'} titles in the last five seasons, "
                f"with {facts['clubs'][0]['titles']}{' each' if len(leaders) > 1 else ''}")
    has = "has" if request.player else "have"
    if not n:
        # They may have won one in a League the app doesn't have.
        what = f"{only if only and (season or request.competition != 'league') else 'any of the five leagues I cover'}{f' with {request.team}' if request.player and request.team else ''}"
        if season:
            return f"{who} didn't win {what} in {season}{f'. {rows[0]["winner"]} did' if only else ''}"
        return f"{who} {has}n't won {what} since {season_name(request._seasons[0])}"
    # When, and for a player with which club: "with PSV in 2025/26".
    when = {c: " and ".join(f"with {text}" if request.player else text.removeprefix(f"{who} ") for text in by_club([r for r in rows if r["competition"] == c])) for c in competitions}
    parts = [f"{the(c)} {text}" for c, text in when.items()]
    titles = parts[0] if only else f"{', '.join(parts[:-1])}, and {parts[-1]}"
    if season:
        return f"{who} won {titles}"
    if only:
        return f"{who} {has} won {only} {({1: 'once', 2: 'twice'}).get(n, f'{n} times')} in the last five seasons, {when[competitions[0]]}"
    return f"{who} {has} won {n} league titles in the last five seasons, {titles}"


def titles_summary(request, found):
    last = found["proof"][-1]
    return f"{last['winner']} won {the(last['competition'])} in {last['season']}."


def titles_card(request, found, question):
    rows, facts, competitions = found["proof"], found["facts"], found["facts"]["competitions"]
    who, n, many, one = facts["who"], facts["won"], len(request._seasons) > 1, competitions[0] if len(competitions) == 1 else None
    asks_whether = who and re.match(r"\W*(?:has|have|had|did|do|does)\b", question, re.I) and words_besides(request, question) <= WINNING
    whether = f"{'Yes' if n else 'No'}, " if asks_whether else ""
    counted = n if who else facts["clubs"][0]["titles"]
    kind = "Champions League " if request.competition == "uefa.champions" else "league "
    made = {
        "tab": f"{who} titles" if who else f"{one or 'League'} winners",
        **({"number": counted, "unit": f"{kind if who else ''}{'title' if counted == 1 else 'titles'}"} if many and counted else {}),
        "say": f"{whether}{titles_sentence(request, found)}.",
        "chips": [*([f"{one} table"] if one else []), f"{who or facts['leaders'][0]} last 5 games"],
    }
    if not many and "score" in rows[0]:
        final = rows[0]
        shootout = re.search(r"\((.+)\)", final["result"])
        made["line"] = f"The final was {final['home']} {final['score']} {final['away']}{f', and {shootout[1]}' if shootout else ''}."
    if who or not many:
        return made
    return {**made, **({"line": f"The winners were {names_list(by_club(rows))}."} if one else {}), "bars": [{"name": c["name"], "value": c["titles"]} for c in facts["clubs"]]}


# Titles answers a question only if all its other words are on these lists, so one with "lost", "cup" or "on penalties" gets a Computed Answer.
# Like the lists of plain.py, they can only turn a question away (ADR 0013). A question with only the first kind can be answered with Yes or No.
WINNING = set("""won win winning winner winners title titles champion champions championship championships crowned been be become has have had did do does a an the it any in of with for at s
league leagues final ever since season seasons year last past this""".split())
COUNTING = set("""who whom which what when how many much number of times time often most all every each and by from to on is are was were me my you tell show list give can could please so far now yet
history career his her their he she they get got finals once twice three four five six club clubs team teams side sides""".split())
A_TITLE = re.compile(r"\b(?:won|win|winning|winners?|titles?|champions?(?! league)|championships?|crowned|leagues)\b", re.I)


def words_besides(request, question):
    """The words of a question about titles, without its seasons and the names and competition the request has."""
    text = season_text(NAMES_FIVE_SEASONS.sub(" ", SEASON_WORDS.sub(" ", question)))[0]
    named = {word for name in (request.player, request.team) if name for word in names.word_list(name.split(" (")[0])}
    competition = {word for run, code in names.COMPETITION_NAMES.items() if code and code == request.competition for word in run}
    if request.competition in LEAGUES:
        named |= names.OWN_PLACES[request.competition]
    misspelled = lambda word: not names.is_ordinary(word) and any(names.distance(word, right) is not None for right in competition)
    return {word for word in names.word_list(text) if word not in named | competition and not misspelled(word)}


def titles_rules_out(request, question):
    left = words_besides(request, question)
    return bool(
        request.games or left - WINNING - COUNTING or not A_TITLE.search(question)
        # Only the Champions League has a final.
        or left & {"final", "finals"} and request.competition != "uefa.champions")


TITLES = Definition(
    label="Titles",
    blanks=("player", "team", "competition", "season"),
    stats=(),
    defaults={"competition": "league", "season": "every"},
    every_season=False,
    needed=(),
    without=None,
    prompt="""who won a competition, also this season, whether one player or club has won it, or how many titles one has, such as "Who won Serie A last season?", "Who won the last Champions League final?", "Serie A winners in the last five seasons", "Has Kane won the Bundesliga?", "How many league titles do Juventus have?" or "Which club has won the most Premier League titles?". About trophies in general it is "not_in_data".
- player and team: the one the question is about, exactly as written. Otherwise null.
- competition: the code of the one it names, or "league" for "league titles".
- season: "last" for the last final. Null for when one last won it.""",
    rules_out=titles_rules_out,
    find=find_titles,
    headline=titles_sentence,
    summary=titles_summary,
    card=titles_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)
