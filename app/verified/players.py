"""The Verified queries about one player or two."""
import re

from app import db, names
from app.card import STRIP_GAMES, by_season_card, count, names_list, natural, surname, the, whose
from app.rules import COVERAGE, season_name, stat_name, stat_unit, stat_words, stats_note
from app.verified.shared import (
    AGAINST, AVERAGES, COMPETITIONS, STAT_KEYS, WORST, Definition, every_row, match_url, names_or_count, nothing, number, only_found, player_label, player_url, plural, results_url,
    season_lines, split, wants_else,
)

# What the source calls each stat that it doesn't have for every game.
DETAILED_KEYS = {stat: db.MATCH_STATS[stat][1] for stat in ("xg", "xa", "minutes", "chances_created", "shots", "shots_on_target")}
# The button that asks for the other of goals and assists, or for goals alone after both. After any other stat it is "And goals?".
JUST_ONE = {"goals": "And assists?", "goals_and_assists": "Just goals?"}
PLAYER_STATS = (*STAT_KEYS, "goals_and_assists", *DETAILED_KEYS)


def each_stat(stat):
    """Goals and assists are two counts."""
    return stat.split("_and_")


def game_value(r, stat):
    """A player's stat in one game, or None if the data doesn't have it."""
    if stat in DETAILED_KEYS:
        return (r["detailed"] or {}).get(DETAILED_KEYS[stat])
    return sum(int(r["stats"].get(STAT_KEYS[s], 0)) for s in each_stat(stat))


def add_up(stat, *parts):
    """A player's total for each stat over the games that have it, or None if none has. Each part is added up first, which can change how xG is rounded."""
    known = {s: [[v for r in rows if (v := game_value(r, s)) is not None] for rows in parts] for s in each_stat(stat)}
    return {s: number(sum(map(sum, values))) if any(values) or s in STAT_KEYS else None for s, values in known.items()}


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
        **{stat_name(s): shown(game_value(r, s)) for s in each_stat(stat)},
        "url": match_url(r),
    } for r in rows]


def player_strip(proof, stat):
    values = [r["goals"] + r["assists"] if stat == "goals_and_assists" else r[stat_name(stat)] for r in proof]
    return [
        {"value": "–" if v == "n/a" else v, "name": r["opponent"][:-4], "note": r["score"] + (", not available" if v == "n/a" else ""), "hit": v not in (0, "n/a")} for v, r in zip(values, proof)
    ][::-1]


def totals_text(totals):
    return " and ".join(f"{n} {stat_unit(stat, n)}" for stat, n in totals.items())


def player_facts(player, rows, stat):
    return {
        "player": player["name"], "label": player_label(player), "totals": add_up(stat, rows),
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
    column = stat_name(each_stat(request.stat)[0])
    club = f" for {request._named['team']['name']}" if request.team else ""
    known = [r for r in found["proof"] if r[column] != "n/a"]
    if not known:
        return None
    best = max(known, key=lambda r: r[column])
    if not best[column]:
        return f"No {column} in these games{club}."
    return f"Most {column} in a game{club}: {best[column]}, against {best['opponent']} on {best['date']}."


def player_card(request, facts, games, line, last=""):
    name, stat, totals = facts["player"], request.stat, facts["totals"]
    made = {
        "tab": f"{surname(name)} {stat_name(stat)}{last}",
        "line": line,
        "chips": [
            JUST_ONE.get(stat, "And goals?"),
            "And in his last 5 games?" if "this season" in request._scope else "What about this season?",
            f"Compare him with {'Erling Haaland' if name == 'Kylian Mbappé' else 'Kylian Mbappé'}",
        ],
    }
    if not facts["known"]:
        return {**made, "say": natural(f"{name}'s {stat_name(stat)} isn't available{games}{request._scope}")}
    made["say"] = natural(f"{name} has {totals_text(totals)}{games}{request._scope}")
    if len(totals) > 1:
        return {**made, "number": sum(totals.values()), "unit": stat_unit(stat, sum(totals.values()))}
    return {**made, "unit": stat_unit(stat, totals[stat]), "number": totals[stat]}


def score_total(stat, rows):
    return [{s: sum(r[stat_name(s)] for r in rows if r[stat_name(s)] != "n/a") for s in each_stat(stat)}]


def find_recent(conn, request):
    player, stat = request._named["player"], request.stat
    rows = db.appearances(conn, player["id"], request.only(), request.games)
    if not rows:
        return {"message": f"{player['name']} has no appearances{request._scope} in the last five seasons."}
    note = {"coverage_note": stats_note([stat], COVERAGE[stat])} if rows[-1]["season"] < COVERAGE.get(stat, 0) else {}
    return {
        # Goals and assists are both shown, whichever was asked for.
        "proof": games_proof(request, rows, "goals_and_assists" if stat in ("goals", "assists") else stat), **note, "seasons": sorted({r["season"] for r in rows}),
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
    without=None,
    prompt=f"""one player's goals, assists, yellow cards or another stat over his last N games, such as "Salah's goals in his last 5 away games".
- player: the player's name exactly as written in the question.
- stat: "goals", "assists" or "goals_and_assists". If the question names no stat, use "goals_and_assists". For {stat_words("yellow_cards")} use "yellow_cards", for minutes played "minutes", for {stat_words("xg")} "xg", for {stat_words("xa")} "xa", for {stat_words("chances_created")} "chances_created", for shots "shots" and for shots on target "shots_on_target".
- games: N. If the question gives no number, use 5.
- competition, venue and against.""",
    rules_out=lambda request, question: False,
    find=find_recent,
    headline=recent_headline,
    summary=player_summary,
    card=recent_card,
    score=lambda request, rows: score_total(request["stat"], rows),
    any_columns=False,
    ranked=False,
)


def find_season(conn, request):
    player = request._named["player"]
    rows = db.appearances(conn, player["id"], request.only(), team_id=request._named["team"]["id"] if request.team else None)
    if not rows:
        return nothing(request, db.current_season(conn), f"{player['name']} has no appearances")
    groups = split(request, rows)[1]
    return {
        "proof": games_proof(request, rows, request.stat), "seasons": request._seasons,
        "facts": {
            **player_facts(player, rows, request.stat), "totals": add_up(request.stat, *groups.values()),
            "split": {part: add_up(request.stat, found) for part, found in groups.items()},
        },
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
    blanks=("player", "team", "stat", "competition", "season", "venue", "against"),
    stats=PLAYER_STATS,
    defaults={"stat": "goals_and_assists"},
    every_season=False,
    needed=("player",),
    without=None,
    prompt=f"""one player's goals, assists, yellow cards or another stat in a season, or added up over every season, such as "How many goals has Haaland scored this season?", "Salah's away goals last season", "How many goals does Haaland have against Chelsea?" or "Rice's goals for West Ham".
- player: the player's name exactly as written in the question.
- team: the one team he played those games for, such as West Ham in "Rice's goals for West Ham", also if he has left it. Null if the question names no such team. The team he played against goes in "against", never here.
- stat: "goals", "assists" or, if the question asks for both, "goals_and_assists". If the question names no stat, use "goals" for "how many has he scored", "how many has he got" or "his tally", and "goals_and_assists" for anything else, such as "Rice stats". For {stat_words("yellow_cards")} use "yellow_cards", for minutes played "minutes", for {stat_words("xg")} "xg", for {stat_words("xa")} "xa", for {stat_words("chances_created")} "chances_created", for shots "shots" and for shots on target "shots_on_target".
- competition, season, venue and against.""",
    rules_out=lambda request, question: False,
    find=find_season,
    headline=season_headline,
    summary=player_summary,
    card=season_card,
    score=lambda request, rows: score_total(request["stat"], rows),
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
        lines = {part: add_up(request.stat, found) for part, found in groups.items()}
        if len(groups) > 1:
            lines["All leagues" if column == "competition" and request.competition == "league" else f"All {column}s"] = add_up(request.stat, rows)
        proof += [{"player": player["name"], column: part, **stat_columns(totals), "url": player_url(player["id"])} for part, totals in lines.items()]
    found = {"proof": proof, "seasons": request._seasons, "facts": {"players": [player_facts(player, rows, request.stat) for player, rows in zip(pair, played)]}}
    if absent := [player["name"] for player, rows in zip(pair, played) if not rows]:
        found["coverage_note"] = nothing(request, current, f"{absent[0]} has no appearances")["message"]
    return found


def has_stat(facts):
    return None not in facts["totals"].values()


def comparison_headline(request, found):
    def text(facts):
        return totals_text(facts["totals"]) + season_games(facts) if has_stat(facts) else f"{stat_name(request.stat)} n/a"

    return "; ".join(f"{facts['label']}: {text(facts)}" for facts in found["facts"]["players"]) + request._scope


def comparison_summary(request, found):
    one, two = found["facts"]["players"]
    if missing := [facts["player"] for facts in (one, two) if facts["games"] and not has_stat(facts)]:
        return f"{not_available(names_list(missing), request)}."
    if not one["games"] or not two["games"] or one["player"] == two["player"]:
        return None
    parts = [
        f"level on {stat_name(stat)}" if n == two["totals"][stat] else f"{one['player'] if n > two['totals'][stat] else two['player']} has more {stat_name(stat)}"
        for stat, n in one["totals"].items()
    ]
    text = "; ".join(parts) + "."
    return text[0].upper() + text[1:]


def comparison_card(request, found, question):
    players, word = found["facts"]["players"], stat_name(request.stat)
    one, two = (facts["player"] for facts in players)
    known = [facts for facts in players if has_stat(facts)]
    made = {}
    if len(known) < 2:
        say = not_available(names_list([facts["player"] for facts in players if not has_stat(facts)]), request)
    else:
        first, second = (sum(facts["totals"].values()) for facts in players)
        say = f"{one} and {two} are level on {word}" if first == second else f"{one if first > second else two} has more {word}"
        made["versus"] = [{"name": one, "value": first}, {"name": two, "value": second}]
    spelled_out = request.stat == "goals_and_assists" or len(known) < 2 or any(map(season_games, known))
    return {
        "tab": f"{surname(one)} v {surname(two)}", "say": natural(f"{say}{request._scope}"), **made,
        "line": " ".join(natural(f"{facts['player']}: {totals_text(facts['totals'])}{season_games(facts)}") for facts in known) if spelled_out else "",
        "chips": [JUST_ONE.get(request.stat, "And goals?"), f"{one} last 5 games", f"{two} last 5 games"],
    }


def score_comparison(request, rows):
    # Each player's last row is his total.
    return [{k: v for k, v in r.items() if k not in ("competition", "season")} for r in {r["player"]: r for r in rows}.values()]


PLAYER_COMPARISON = Definition(
    label="Player comparison",
    blanks=("player", "opponent", "stat", "competition", "season", "venue", "against"),
    stats=PLAYER_STATS,
    defaults={"stat": "goals_and_assists"},
    every_season=False,
    needed=("player", "opponent"),
    without='Please name two players, for example "Compare Saka and Foden in goals and assists".',
    prompt="""two players' numbers for one stat, or their goals and assists, side by side, such as "Compare Saka and Foden in goals and assists".
- player: the first player's name exactly as written in the question.
- opponent: the second player's name exactly as written in the question.
- stat: as for player_season_stat. If the question names no stat, use "goals_and_assists".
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


def not_available(name, request):
    return f"{whose(name)} {stat_name(request.stat)} {"isn't" if request.stat in ("xg", "xa") else "aren't"} available"


def games_with_stat(conn, request):
    """A player's games, those that have the stat, and a message if there are none of either."""
    player = request._named["player"]
    rows = db.appearances(conn, player["id"], request.only())
    known = [r for r in rows if game_value(r, request.stat) is not None]
    if not rows:
        return rows, known, nothing(request, db.current_season(conn), f"{player['name']} has no appearances")
    if not known:
        return rows, known, {"message": f"{not_available(player['name'], request)}{request._scope}."}
    return rows, known, None


def stat_columns(totals):
    return {stat_name(s): "n/a" if n is None else n for s, n in totals.items()}


def find_by_season(conn, request):
    player = request._named["player"]
    rows, _, message = games_with_stat(conn, request)
    if message:
        return message
    seasons = {season: player_facts(player, found, request.stat) for season, found in split(request, rows)[1].items()}
    played = {
        season: {"games": facts["games"], **stat_columns(facts["totals"]), **({"games counted": facts["known"]} if request.stat in DETAILED_KEYS else {})}
        for season, facts in seasons.items()
    }
    proof = season_lines(request, played, next(iter(played.values())), lambda season: player_url(player["id"]))
    return {"proof": proof, "seasons": request._seasons, "facts": {"player": player["name"], "label": player_label(player), "seasons": seasons}}


def by_season_headline(request, found):
    facts = found["facts"]

    def text(season):
        if season not in facts["seasons"]:
            return f"{season} n/a"
        played = facts["seasons"][season]
        return f"{season} " + " and ".join("n/a" if n is None else str(n) for n in played["totals"].values()) + season_games(played)

    return f"{facts['label']}: {stat_name(request.stat)}{request._scope}: " + ", ".join(text(season_name(season)) for season in request._seasons)


def player_by_season_card(request, found, question):
    name = found["facts"]["player"]
    return by_season_card(request, found["proof"], name, surname(name), "has", "And assists?" if request.stat == "goals" else "And goals?")


PLAYER_BY_SEASON = Definition(
    label="Player season by season",
    blanks=("player", "stat", "competition", "season"),
    stats=PLAYER_STATS,
    defaults={"stat": "goals_and_assists"},
    every_season=True,
    needed=("player",),
    without=None,
    prompt="""one player's stat with a number for each season, such as "Salah's goals each season" or "Is Saka getting more assists every year?".
- player: the player's name exactly as written in the question.
- stat: as for player_season_stat. If the question names no stat, use "goals_and_assists".
- season: "every".
- competition.""",
    rules_out=lambda request, question: wants_else(request, question, rf"{WORST}|{AVERAGES}|{AGAINST}"),
    find=find_by_season,
    headline=by_season_headline,
    summary=lambda request, found: f"Played in {names_list(list(found['facts']['seasons']))}.",
    card=player_by_season_card,
    score=lambda request, rows: [r for r in rows if r["games"] != "n/a"],
    any_columns=False,
    ranked=False,
)


def find_big_games(conn, request):
    player = request._named["player"]
    rows, known, message = games_with_stat(conn, request)
    if message:
        return message
    big = [r for r in known if game_value(r, request.stat) >= request.at_least]
    return {
        "proof": games_proof(request, big, request.stat), "seasons": request._seasons,
        "facts": {**player_facts(player, rows, request.stat), "big": len(big)},
    }


def hat_tricks(request):
    return (request.stat, request.at_least) == ("goals", 3)


def big_games_text(request, facts):
    n = facts["big"]
    what = plural(n, "hat-trick") if hat_tricks(request) else f"{plural(n, 'game')} with {request.at_least} or more {stat_name(request.stat)}"
    return f"{what}{season_games(facts) or f' in {plural(facts['games'], 'game')}'}{request._scope}"


def big_games_card(request, found, question):
    facts = found["facts"]
    name, n = facts["player"], facts["big"]
    made = {
        "tab": f"{surname(name)} {'hat-tricks' if hat_tricks(request) else 'big games'}", "number": n, "unit": ("hat-trick" if hat_tricks(request) else "game") + ("" if n == 1 else "s"),
        "say": natural(f"{name} has {big_games_text(request, facts)}"), "chips": [f"{name} goals this season", f"{name} last 5 games"],
    }
    if n <= STRIP_GAMES:
        made["strip"] = player_strip(found["proof"], request.stat)
    return made


BIG_GAMES = Definition(
    label="Big games",
    blanks=("player", "stat", "at_least", "competition", "season"),
    stats=PLAYER_STATS,
    defaults={"stat": "goals"},
    every_season=False,
    needed=("player", "at_least"),
    without=None,
    prompt="""how many games one player had with at least N of a stat, such as "How many hat-tricks has Kane scored?" or "In how many games has Salah scored?". For games in a row, or with exactly N or fewer than N, the query is "none".
- player: the player's name exactly as written in the question.
- stat: as for player_season_stat.
- at_least: N. A hat-trick is 3 goals, a brace is 2, and a game he scored in is 1.
- competition and season.""",
    rules_out=lambda request, question: wants_else(
        request, question, rf"{AGAINST}|\b(?:exactly|just|only|once|fewer|less|without|not|fail(?:ed|s)?|never|no (?:goals|assists)|in a row|consecutive|straight)\b|n[’']t\b",
    ),
    find=find_big_games,
    headline=lambda request, found: f"{found['facts']['label']}: {big_games_text(request, found['facts'])}",
    summary=lambda request, found: f"Latest: against {found['proof'][0]['opponent']} on {found['proof'][0]['date']}.",
    card=big_games_card,
    score=lambda request, rows: [{"games": len(rows)}],
    any_columns=False,
    ranked=False,
)

OPPONENTS = 10


def find_opponents(conn, request):
    player, stat, current = request._named["player"], request.stat, db.current_season(conn)
    rows, known, message = games_with_stat(conn, request)
    if message:
        return message
    faced = {}
    for r in known:
        faced.setdefault(r["opponent_id"], []).append(r)
    totals = {team: total for team, games in faced.items() if (total := sum(game_value(r, stat) for r in games))}
    if not totals:
        return nothing(request, current, f"{player['name']} has no {stat_name(stat)}")
    ranks = {team: 1 + sum(other > total for other in totals.values()) for team, total in totals.items()}
    name = lambda team: faced[team][0]["opponent"]
    top = sorted((team for team in totals if ranks[team] <= OPPONENTS), key=lambda team: (ranks[team], name(team)))
    return {
        "proof": [
            {"rank": ranks[team], "opponent": name(team), "games": len(faced[team]), **stat_columns(add_up(stat, faced[team])), "url": results_url(team, current)}
            for team in top
        ],
        "seasons": request._seasons,
        "facts": {
            **player_facts(player, rows, stat),
            "opponents": [(name(team), number(totals[team])) for team in top], "first": [r["name"] for r in names.leaders(conn, "teams", [{"team_id": team, "name": name(team)} for team in top if ranks[team] == 1])],
        },
    }


def opponents_headline(request, found):
    facts = found["facts"]
    return f"{facts['label']}: most {stat_name(request.stat)}{request._scope}: {facts['opponents'][0][1]} against {names_or_count(facts['first'], 'clubs', '')}{season_games(facts)}"


def opponents_card(request, found, question):
    facts, word = found["facts"], stat_name(request.stat)
    name, first, best = facts["player"], facts["first"], facts["opponents"][0][1]
    return {
        "tab": f"{surname(name)}, favourite opponents", "number": best, "unit": stat_unit(request.stat, best),
        "say": f"{whose(name)} most {word} against one club{request._scope}: {best}, against {names_or_count(first, 'clubs', '')}.",
        "bars": [{"name": opponent, "value": total} for opponent, total in facts["opponents"]],
        "chips": [f"{name} goals against {first[0]}", f"{name} last 5 games"],
    }


FAVOURITE_OPPONENTS = Definition(
    label="Favourite opponents",
    blanks=("player", "stat", "competition", "season"),
    stats=PLAYER_STATS,
    defaults={"stat": "goals", "season": "every"},
    every_season=False,
    needed=("player",),
    without=None,
    prompt="""the teams one player has the most of a stat against, such as "Who does Haaland score against most?".
- player: the player's name exactly as written in the question.
- stat: as for player_season_stat.
- competition and season.""",
    rules_out=lambda request, question: wants_else(request, question, rf"{WORST}|{AVERAGES}|\b(?:never|not)\b|n[’']t\b"),
    find=find_opponents,
    headline=opponents_headline,
    summary=lambda request, found: f"{plural(found['proof'][0]['games'], 'game')} against {found['proof'][0]['opponent']}.",
    card=opponents_card,
    score=every_row,
    any_columns=False,
    ranked=False,
)
