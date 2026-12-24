"""The Verified queries about one player or two."""
import re

from app import db
from app.card import STRIP_GAMES, count, natural, player_column, player_strip, surname, the
from app.rules import COVERAGE, season_name, stat_name, stats_note
from app.verified.shared import COMPETITIONS, STAT_KEYS, UNSUPPORTED, Definition, match_url, nothing, number, only_found, player_label, player_url, plural, split

# What the source calls each stat that it doesn't have for every game.
DETAILED_KEYS = {stat: db.MATCH_STATS[stat][1] for stat in ("xg", "xa", "minutes", "chances_created", "shots", "shots_on_target")}
COUNTS = (*STAT_KEYS, "goals_and_assists")
PLAYER_STATS = (*COUNTS, *DETAILED_KEYS)


def each_stat(stat):
    """Goals and assists are two counts."""
    return stat.split("_and_")


def game_value(r, stat):
    """A player's stat in one game, or None if the data doesn't have it."""
    if stat in DETAILED_KEYS:
        return (r["detailed"] or {}).get(DETAILED_KEYS[stat])
    return sum(int(r["stats"].get(STAT_KEYS[s], 0)) for s in each_stat(stat))


def add_up(rows, stat):
    """A player's total for each stat over the games that have it, or None if none has."""
    known = {s: [v for r in rows if (v := game_value(r, s)) is not None] for s in each_stat(stat)}
    return {s: number(sum(values)) if values or s in STAT_KEYS else None for s, values in known.items()}


def games_proof(request, rows, stat):
    """One row for each game, with its season when every season counts."""
    def shown(value):
        return "n/a" if value is None else number(value)

    return [{
        **({"season": season_name(r["season"])} if len(request._seasons or ()) > 1 else {}),
        "date": r["kickoff"].date().isoformat(),
        "competition": COMPETITIONS.get(r["competition"], r["competition"]),
        "opponent": r["opponent"] + (" (H)" if r["at_home"] else " (A)"),
        "score": f'{r["goals_for"]}-{r["goals_against"]}',
        **{player_column(s): shown(game_value(r, s)) for s in each_stat(stat)},
        "url": match_url(r),
    } for r in rows]


def unit(stat, n):
    return re.sub(r"^(goal|assist|shot|minute|chance)s\b", r"\1", stat_name(stat)) if n == 1 else stat_name(stat)


def totals_text(totals):
    return " and ".join(f"{n} {unit(stat, n)}" for stat, n in totals.items())


def player_facts(player, rows, stat):
    return {
        "player": player["name"], "label": player_label(player), "totals": add_up(rows, stat),
        "games": len(rows), "known": sum(game_value(r, stat) is not None for r in rows),
    }


def recent_games(facts):
    """Which games the total is from."""
    known, games = facts["known"], facts["games"]
    if 0 < known < games:
        return f" from {known} of his last {games} games"
    return f" {'in' if known else 'for'} his last {plural(games, 'game')}"


def season_games(facts):
    known, games = facts["known"], facts["games"]
    return f" from {known} of {games} games" if 0 < known < games else ""


def player_headline(request, facts, games):
    if not facts["known"]:
        return f"{facts['label']}: {stat_name(request.stat)} is n/a{games}{request._scope}"
    # The headline says "1 minutes" and the Card "1 minute".
    total = f"{facts['totals'][request.stat]} {stat_name(request.stat)}" if request.stat in DETAILED_KEYS else totals_text(facts["totals"])
    return f"{facts['label']}: {total}{games}{request._scope}"


def player_summary(request, found):
    column = player_column(each_stat(request.stat)[0])
    known = [r for r in found["proof"] if r[column] != "n/a"]
    if not known:
        return None
    best = max(known, key=lambda r: r[column])
    if not best[column]:
        return f"No {column} in these games."
    return f"Most {column} in a game: {best[column]}, against {best['opponent']} on {best['date']}."


def player_card(request, facts, games, line, last=""):
    name, stat, totals = facts["player"], request.stat, facts["totals"]
    made = {
        "tab": f"{surname(name)} {stat_name(stat)}{last}",
        "line": line,
        "chips": [
            "And assists?" if stat == "goals" else "And goals?",
            "And in his last 5 games?" if "this season" in request._scope else "What about this season?",
            f"Compare him with {'Erling Haaland' if name == 'Kylian Mbappé' else 'Kylian Mbappé'}",
        ],
    }
    if not facts["known"]:
        return {**made, "say": natural(f"{name}'s {stat_name(stat)} isn't available{games}{request._scope}")}
    made["say"] = natural(f"{name} has {totals_text(totals)}{games}{request._scope}")
    if len(totals) > 1:
        return {**made, "number": sum(totals.values()), "unit": stat_name(stat)}
    return {**made, "unit": unit(stat, totals[stat]), "number": totals[stat]}


def score_total(stat, rows):
    return [{column.replace(" ", "_"): sum(r[column] for r in rows if r[column] != "n/a") for column in map(player_column, each_stat(stat))}]


def find_recent(conn, request):
    player, stat = request._named["player"], request.stat
    rows = db.appearances(conn, player["id"], request.only(), request.games)
    if not rows:
        return {"message": f"{player['name']} has no appearances{request._scope} in the last five seasons."}
    note = {"coverage_note": stats_note([stat], COVERAGE[stat])} if rows[-1]["season"] < COVERAGE.get(stat, 0) else {}
    return {
        # Goals and assists are both shown, whichever was asked for.
        "proof": games_proof(request, rows, stat if stat in DETAILED_KEYS else "goals_and_assists"), **note, "seasons": sorted({r["season"] for r in rows}),
        "facts": {**player_facts(player, rows, stat), "short": len(rows) < request.games},
    }


def recent_headline(request, found):
    facts = found["facts"]
    return player_headline(request, facts, recent_games(facts)) + (f" ({only_found(facts['games'])})" if facts["short"] else "")


def recent_card(request, found, question):
    facts = found["facts"]
    line = f"{only_found(facts['games']).capitalize()}." if facts["short"] else ""
    made = player_card(request, facts, recent_games(facts), line, last=f", last {facts['games']}")
    if facts["known"] and facts["games"] <= STRIP_GAMES:
        made["strip"] = player_strip(found["proof"], request.stat)
    return made


PLAYER_RECENT_FORM = Definition(
    label="Player recent form",
    blanks=("player", "stat", "games", "competition", "venue", "against"),
    stats=PLAYER_STATS,
    defaults={"stat": "goals_and_assists"},
    every_season=False,
    needed=("player",),
    without=UNSUPPORTED,
    prompt="""one player's goals, assists, or goals and assists over his last N games, such as "Salah's goals in his last 5 away games".
- player: the player's name exactly as written in the question.
- stat: "goals", "assists" or "goals_and_assists". If the question names no stat, use "goals_and_assists". For minutes played use "minutes", for xG or expected goals "xg", for xA or expected assists "xa", for chances created or key passes "chances_created", for shots "shots" and for shots on target "shots_on_target".
- games: N. If the question gives no number, use 5.
- competition, venue and against.""",
    rules_out=lambda request, question: False,
    find=find_recent,
    headline=recent_headline,
    summary=player_summary,
    card=recent_card,
    score=lambda request, rows: score_total(request["stat"] or "goals_and_assists", rows),
    any_columns=False,
    ranked=False,
)


def find_season(conn, request):
    if not request.stat:
        return {"message": "Season totals work for goals or assists, and for minutes, xG, xA, chances created and shots. Try \"How many goals has Haaland scored this season?\"."}
    player = request._named["player"]
    rows = db.appearances(conn, player["id"], request.only())
    if not rows:
        return nothing(request, db.current_season(conn), f"{player['name']} has no appearances")
    return {
        "proof": games_proof(request, rows, request.stat), "seasons": request._seasons,
        "facts": {**player_facts(player, rows, request.stat), "split": {part: add_up(found, request.stat) for part, found in split(request, rows)[1].items()}},
    }


def season_headline(request, found):
    facts = found["facts"]
    text = player_headline(request, facts, season_games(facts))
    if not facts["known"] or len(facts["split"]) < 2:
        return text

    def part_text(totals):
        value, *more = totals.values()
        return totals_text(totals) if more else "n/a" if value is None else value

    return f"{text} ({', '.join(f'{part_text(totals)} {part}' for part, totals in facts['split'].items())})"


def season_card(request, found, question):
    facts = found["facts"]

    def part_text(totals):
        value, *more = totals.values()
        return " and ".join(count(n, stat[:-1]) for stat, n in totals.items()) if more else "not available" if value is None else value

    line = f"In {count(facts['games'], 'game')}."
    if facts["known"] and len(facts["split"]) > 1:
        parts = ", ".join(f"{part_text(totals)} in {the(part)}" for part, totals in facts["split"].items())
        line += f" {parts[0].upper()}{parts[1:]}."
    return player_card(request, facts, season_games(facts), line)


PLAYER_SEASON_STAT = Definition(
    label="Player season stat",
    blanks=("player", "stat", "competition", "season", "venue", "against"),
    stats=PLAYER_STATS,
    defaults={},
    every_season=False,
    needed=("player",),
    without=UNSUPPORTED,
    prompt="""one player's goals, assists, or goals and assists in a season, or added up over every season, such as "How many goals has Haaland scored this season?", "Salah's away goals last season" or "How many goals does Haaland have against Chelsea?".
- player: the player's name exactly as written in the question.
- stat: "goals", "assists" or, if the question asks for both, "goals_and_assists". If the question names no stat, use "goals". For minutes played use "minutes", for xG or expected goals "xg", for xA or expected assists "xa", for chances created or key passes "chances_created", for shots "shots" and for shots on target "shots_on_target".
- competition, season, venue and against.""",
    rules_out=lambda request, question: False,
    find=find_season,
    headline=season_headline,
    summary=player_summary,
    card=season_card,
    score=lambda request, rows: score_total(request["stat"] or "goals", rows),
    any_columns=False,
    ranked=False,
)


def find_comparison(conn, request):
    pair = [request._named["player"], request._named["opponent"]]
    if pair[0]["id"] == pair[1]["id"]:
        return {"message": "Please name two different players."}
    current = db.current_season(conn)
    played = [db.appearances(conn, player["id"], request.only()) for player in pair]
    if not any(played):
        return nothing(request, current, f"{pair[0]['name']} and {pair[1]['name']} have no appearances")
    proof = []
    for player, rows in zip(pair, played):
        column, groups = split(request, rows)
        lines = {part: add_up(found, request.stat) for part, found in groups.items()}
        if len(groups) > 1:
            lines[f"All {column}s"] = add_up(rows, request.stat)
        proof += [{"player": player["name"], column: part, **totals, "url": player_url(player["id"])} for part, totals in lines.items()]
    found = {"proof": proof, "seasons": request._seasons, "facts": {"players": [player_facts(player, rows, request.stat) for player, rows in zip(pair, played)]}}
    if absent := [player["name"] for player, rows in zip(pair, played) if not rows]:
        found["coverage_note"] = nothing(request, current, f"{absent[0]} has no appearances")["message"]
    return found


def comparison_headline(request, found):
    return "; ".join(f"{facts['label']}: {totals_text(facts['totals'])}" for facts in found["facts"]["players"]) + request._scope


def comparison_summary(request, found):
    one, two = found["facts"]["players"]
    if not one["games"] or not two["games"] or one["player"] == two["player"]:
        return None
    parts = [
        f"level on {stat}" if n == two["totals"][stat] else f"{one['player'] if n > two['totals'][stat] else two['player']} has more {stat}"
        for stat, n in one["totals"].items()
    ]
    text = "; ".join(parts) + "."
    return text[0].upper() + text[1:]


def comparison_card(request, found, question):
    pair = [(facts["player"], sum(facts["totals"].values()), totals_text(facts["totals"])) for facts in found["facts"]["players"]]
    (one, first, _), (two, second, _) = pair
    word = stat_name(request.stat)
    say = f"{one} and {two} are level on {word}" if first == second else f"{one if first > second else two} has more {word}"
    return {
        "tab": f"{surname(one)} v {surname(two)}", "say": natural(f"{say}{request._scope}"),
        "versus": [{"name": name, "value": value} for name, value, _ in pair],
        "line": " ".join(natural(f"{name}: {counts}") for name, _, counts in pair) if request.stat == "goals_and_assists" else "",
        "chips": [{"goals": "And assists?", "assists": "And goals?"}.get(request.stat, "Just goals?"), f"{one} last 5 games", f"{two} last 5 games"],
    }


def score_comparison(request, rows):
    # Each player's last row is his total.
    return [{k: v for k, v in r.items() if k not in ("competition", "season")} for r in {r["player"]: r for r in rows}.values()]


PLAYER_COMPARISON = Definition(
    label="Player comparison",
    blanks=("player", "opponent", "stat", "competition", "season", "venue", "against"),
    stats=COUNTS,
    defaults={"stat": "goals_and_assists"},
    every_season=False,
    needed=("player", "opponent"),
    without='Please name two players, for example "Compare Saka and Foden in goals and assists".',
    prompt="""two players' goals, assists, or goals and assists side by side, such as "Compare Saka and Foden in goals and assists".
- player: the first player's name exactly as written in the question.
- opponent: the second player's name exactly as written in the question.
- stat: "goals", "assists" or "goals_and_assists". If the question names no stat, use "goals_and_assists".
- competition, season, venue and against. The team both played against goes in "against", never in "opponent".""",
    rules_out=lambda request, question: False,
    find=find_comparison,
    headline=comparison_headline,
    summary=comparison_summary,
    card=comparison_card,
    score=score_comparison,
    any_columns=False,
    ranked=False,
)
