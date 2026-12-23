"""The short version of an Answer that the page draws: one sentence, one big number, no jargon."""
import re

from app.rules import stat_name

STRIP_GAMES = 10
# What a big number may count, with a competition or a few plain words before it.
UNIT = re.compile(
    r" ((?:[A-Z]\w+ ){0,3}(?:(?:league|home|away|big|key|own|yellow|red) )*"
    r"(?:goal(?: involvement| contribution)?s?|assists?|xG|xA|shots?|chances?|touch(?:es)?|pass(?:es)?|tackles?|interceptions?|fouls?|cards?|minutes?"
    r"|games?|match(?:es)?|appearances?|starts?|wins?|draws?|loss(?:es)?|defeats?|points?|clean sheets?)"
    r"(?: on target| created| won| committed| suffered| conceded| and assists)?(?: per (?:90|game|match|shot on target|shot|goal))?)(?![\w-])")
STAT_WORDS = {"goals_and_assists": "goals and assists", "xg": "xG", "xa": "xA", "chances_created": "chances created", "shots_on_target": "shots on target"}


def the(competition):
    return f"the {competition}" if competition.endswith(("League", "Bundesliga")) else competition


def count(n, word):
    return f"{n or 'no'} {word}{'' if n == 1 else 's'}"


def whose(name):
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def surname(name):
    return name.split(" ", 1)[-1]


def natural(text):
    text = re.sub(r"\b(?<!\.)0 (?=[a-z])", "no ", text)
    text = re.sub(r"\bin the (?=La Liga|Serie A|Ligue 1)", "in ", text)
    text = re.sub(r"\blast 1 (game|match|meeting)\b", r"last \1", text)
    return re.sub(r"^no\b", "No", text) + "."


def split_note(text):
    """Takes the bracketed split or shortfall off the end of a headline and words it as sentences."""
    m = re.search(r" \(([^()]*)\)$", text)
    if not m:
        return text, ""
    if m[1].startswith("only"):
        return text[:m.start()], f"Only {m[1][5:]}."
    parts = ", ".join(re.sub(r"^(\d+ goals? and \d+ assists?|\S+) (.+)$", lambda p: f"{'not available' if p[1] == 'n/a' else re.sub(r'\b0 (?=[a-z])', 'no ', p[1])} in {the(p[2])}", part) for part in m[1].split(", "))
    return text[:m.start()], parts[0].upper() + parts[1:] + "."


def card(request, result, question=""):
    return CARDS[request.query](request, result, question)


def player_strip(proof, stat):
    column = {"xg": "expected goals", "xa": "expected assists"}.get(stat, STAT_WORDS.get(stat, stat))
    values = [r["goals"] + r["assists"] if stat == "goals_and_assists" else r[column] for r in proof]
    return [
        {"value": "–" if v == "n/a" else v, "name": r["opponent"][:-4], "note": r["score"] + (", not available" if v == "n/a" else ""), "hit": v not in (0, "n/a")} for v, r in zip(values, proof)
    ][::-1]


def player_card(request, result, question):
    name, rest = re.match(r"(.*?) \([^()]*\): (.*)", result["headline"]).groups()
    rest, note = split_note(re.sub(r"^1 (shot|minute|chance)s\b", r"1 \1", rest))
    recent = request.query == "player_recent_form"
    proof, stat = result["proof"], request.stat
    stats = ("goals", "assists") if stat == "goals_and_assists" else (stat,)
    made = {
        "tab": f"{surname(name)} {STAT_WORDS.get(stat, stat)}" + (f", last {len(proof)}" if recent else ""),
        "line": " ".join(x for x in ("" if recent else f"In {count(len(proof), 'game')}.", note) if x),
        "chips": [
            "And assists?" if stat == "goals" else "And goals?",
            "And in his last 5 games?" if "this season" in rest else "What about this season?",
            f"Compare him with {'Erling Haaland' if name == 'Kylian Mbappé' else 'Kylian Mbappé'}",
        ],
    }
    if " is n/a " in rest:
        return {**made, "say": natural(f"{name}'s " + rest.replace(" is n/a ", " isn't available "))}
    made["say"] = natural(f"{name} has {rest}")
    if len(stats) == 2:
        made["number"], made["unit"] = sum(r[s] for r in proof for s in stats), STAT_WORDS[stat]
    else:
        number, made["unit"] = re.match(r"([\d.]+) (.+?) (?:from|in|this|at|away|against)\b", rest).groups()
        made["number"] = float(number) if "." in number else int(number)
    if recent and len(proof) <= STRIP_GAMES:
        made["strip"] = player_strip(proof, stat)
    return made


def team_strip(proof):
    words = {"Win": "Won", "Draw": "Drew", "Loss": "Lost"}
    return [
        {"value": words[r["result"].split(" ")[0]], "name": r["opponent"], "hit": r["result"] == "Win",
         "note": r["score"] + "".join(f", {pens}" for pens in re.findall(r"\((.*)\)", r["result"]))}
        for r in proof
    ][::-1]


def team_form_card(request, result, question):
    name, rest = result["headline"].split(": ", 1)
    rest, note = split_note(rest)
    made = {"tab": name, "say": natural(f"{name} have {rest}"), "line": note, "chips": ["What about this season?", "How many clean sheets this season?"]}
    won = sum(r["result"] == "Win" for r in result["proof"])
    made["number"], made["unit"] = won, "win" if won == 1 else "wins"
    if len(result["proof"]) <= STRIP_GAMES:
        made["strip"] = team_strip(result["proof"])
    return made


def team_season_card(request, result, question):
    name, rest = result["headline"].split(": ", 1)
    record, goals, sheets = rest.rsplit(", ", 2)
    sheets, season = re.match(r"(\d+ clean sheets?) (.*)", sheets).groups()
    made = {"tab": f"{name}, season", "chips": ["And in their last 5 games?" if "this season" in season else "What about this season?"]}
    if re.search(r"clean[- ]sheet", question, re.I):
        number, unit = sheets.split(" ", 1)
        return {**made, "number": int(number), "unit": unit, "say": natural(f"{name} have kept {sheets} {season}"), "line": natural(f"{record[0].upper()}{record[1:]}")}
    won = result["proof"][-1]["won"]
    return {**made, "number": won, "unit": "win" if won == 1 else "wins", "say": natural(f"{name} have {record} {season}"), "line": natural(f"{goals}, {sheets}")}


def names_list(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def top_card(request, result, question):
    title, scope = re.match(r"(.*?), most \w+( .*?): top \d+", result["headline"]).groups()
    rows, named = result["proof"], request.team or request.competition
    leaders = [r["player"] for r in rows if r["rank"] == 1]
    best = rows[0]["total"]
    who = names_list(leaders) if len(leaders) < 4 else f"{len(leaders)} players"
    return {
        "tab": f"{title if named else 'Top'} {'scorers' if request.stat == 'goals' else 'assists'}",
        "number": best, "unit": request.stat[:-1] if best == 1 else request.stat,
        "say": f"{who} {'leads' if len(leaders) == 1 else 'lead'} {f"{the(title)} " if named else ""}with {count(best, request.stat[:-1])}{scope}{"" if named else " in all competitions"}.",
        "bars": [{"name": r["player"], "value": r["total"]} for r in rows],
        "chips": ["And assists?" if request.stat == "goals" else "And goals?", f"{leaders[0]} last 5 games", *([f"{title} last 5 games" if request.team else f"{title} table"] if named else [])],
    }


def table_card(request, result, question):
    competition = result["headline"].removesuffix(" table")
    rows = result["proof"]
    made = {"tab": result["headline"], "chips": [f"{rows[0]['team']} last 5 games", f"Top scorers in {the(competition)}"]}
    points = [str(r["points"]) for r in rows]
    if len(rows) < 2 or "group" in rows[0] or not all(p.isdigit() for p in points):
        return {**made, "say": f"Here's {the(competition)} table."}
    first, gap = rows[0]["team"], int(points[0]) - int(points[1])
    lead = f"{count(gap, 'point')} clear" if gap > 0 else f"level on points with {rows[1]['team']}"
    return {
        **made, "number": int(points[0]), "unit": "points", "say": f"{first} are top of {the(competition)}, {lead}.",
        "bars": [{"name": r["team"], "value": int(p)} for r, p in zip(rows, points)],
    }


def meetings_card(request, result, question):
    text, note = split_note(result["headline"])
    one, won, two, lost, draws, last = re.match(r"(.*) (\d+) wins?, (.*) (\d+) wins? and (\d+) draws? in their (.*)", text).groups()
    won, lost = int(won), int(lost)
    if len(result["proof"]) == 1:
        last = re.sub(r"^(last )?1 meeting", lambda m: "last meeting" if m[1] else "only meeting", last)
    ahead = f"{one} and {two} are level" if won == lost else f"{one if won > lost else two} have the edge over {two if won > lost else one}"
    made = {
        "tab": f"{one} v {two}", "versus": [{"name": one, "value": won}, {"name": two, "value": lost}],
        "say": natural(f"{ahead} in their {last}") if len(result["proof"]) > 1 else f"{one if won else two} won their {last}." if won != lost else f"They drew their {last}.",
        "line": f"{one} {count(won, 'win')}, {two} {count(lost, 'win')}, {count(int(draws), 'draw')}." + (f" {note}" if note else ""),
        "chips": [f"{one} last 5 games", f"{two} last 5 games"],
    }
    if len(result["proof"]) <= STRIP_GAMES:
        made["strip"] = [{"value": r["score"], "name": f"{r['home']} v {r['away']}", "note": r["date"][:4], "hit": False} for r in result["proof"]][::-1]
    return made


def comparison_card(request, result, question):
    pair = []
    for part in result["headline"].split("; "):
        name, counts, scope = re.match(r"(.*?) \([^()]*\): (\d+ \w+(?: and \d+ \w+)?)(.*)", part).groups()
        pair.append({"name": name, "value": sum(int(n) for n in re.findall(r"\d+", counts)), "counts": counts})
    one, two = pair
    word = STAT_WORDS.get(request.stat, request.stat)
    if one["value"] == two["value"]:
        say = f"{one['name']} and {two['name']} are level on {word}{scope}"
    else:
        say = f"{max(pair, key=lambda p: p['value'])['name']} has more {word}{scope}"
    return {
        "tab": f"{surname(one['name'])} v {surname(two['name'])}", "say": natural(say),
        "versus": [{"name": p["name"], "value": p["value"]} for p in pair],
        "line": " ".join(natural(f"{p['name']}: {p['counts']}") for p in pair) if request.stat == "goals_and_assists" else "",
        "chips": [{"goals": "And assists?", "assists": "And goals?"}.get(request.stat, "Just goals?"), f"{one['name']} last 5 games", f"{two['name']} last 5 games"],
    }


TEAMS_HAVE = {
    "goals": "scored the most goals", "goals_conceded": "conceded the fewest goals", "clean_sheets": "kept the most clean sheets",
    "wins": "won the most games", "draws": "drawn the most games", "losses": "lost the most games",
}


def team_ranking_card(request, result, question):
    rows, word = result["proof"], stat_name(request.stat)
    leaders, best = [r["team"] for r in rows if r["rank"] == 1], rows[0][word]
    who = names_list(leaders) if len(leaders) < 4 else f"{len(leaders)} clubs"
    everywhere = "" if request.competition else " in all competitions"
    return {
        "tab": f"Clubs, {word}", "number": best, "unit": {"losses": "loss", "goals conceded": "goal conceded"}.get(word, word[:-1]) if best == 1 else word,
        "say": f"{who} have {TEAMS_HAVE[request.stat]}{request._scope}{everywhere}, with {best}{' each' if len(leaders) > 1 else ''}.",
        "line": result.get("cutoff_note", ""),
        "bars": [{"name": r["team"], "value": r[word]} for r in rows],
        "chips": ["And clean sheets?" if request.stat != "clean_sheets" else "And goals scored?", f"{leaders[0]} last 5 games"],
    }


def by_season_card(request, result, question):
    rows, word = result["proof"], stat_name(request.stat)
    player, name = request.query == "player_by_season", request._named["player" if request.query == "player_by_season" else "team"]["name"]
    value = lambda r: r[word] if word in r else "n/a" if r["goals"] == "n/a" else r["goals"] + r["assists"]
    best = max(v for v in map(value, rows) if v != "n/a")
    top = names_list([r["season"] for r in rows if value(r) == best])
    where = request._scope.replace(" in the last five seasons", "")

    def note(r):
        if value(r) == "n/a":
            return "not available"
        counted = r.get("games counted", r["games"])
        return count(r["games"], "game") if counted == r["games"] else f"{counted} of {r['games']} games"

    return {
        "tab": f"{surname(name) if player else name}, by season",
        "say": f"{whose(name)} most {word} in a season{where}: {best}, in {top}." if best else f"{name} {'has' if player else 'have'} no {word}{request._scope}.",
        "strip": [{"value": "–" if value(r) == "n/a" else value(r), "name": r["season"], "note": note(r), "hit": value(r) == best > 0} for r in rows],
        "chips": [("And assists?" if request.stat == "goals" else "And goals?") if player else "And clean sheets?" if request.stat != "clean_sheets" else "And goals?", f"{name} last 5 games"],
    }


def rate_card(request, result, question):
    rows, word = result["proof"], stat_name(request.stat)
    percent, unit = "%" if word.endswith(" %") else "", word.removesuffix(" %")
    leaders, best = [r["player"] for r in rows if r["rank"] == 1], rows[0][word]
    who = names_list(leaders) if len(leaders) < 4 else f"{len(leaders)} players"
    return {
        "tab": f"Best {unit}", "number": best, "unit": f"{percent} {unit}".strip(),
        "say": f"{who} {'has' if len(leaders) == 1 else 'have'} the best {unit}{request._scope}, with {best}{percent}.",
        "line": result["cutoff_note"],
        "bars": [{"name": r["player"], "value": r[word]} for r in rows],
        "chips": [f"{leaders[0]} last 5 games"],
    }


def big_games_card(request, result, question):
    name, rest = re.match(r"(.*?) \([^()]*\): (.*)", result["headline"]).groups()
    n, unit = rest.split(" ")[:2]
    made = {
        "tab": f"{surname(name)} {'hat-tricks' if unit.startswith('hat') else 'big games'}", "number": int(n), "unit": unit,
        "say": natural(f"{name} has {rest}"), "chips": [f"{name} goals this season", f"{name} last 5 games"],
    }
    if len(result["proof"]) <= STRIP_GAMES:
        made["strip"] = player_strip(result["proof"], request.stat)
    return made


def opponents_card(request, result, question):
    rows, name, word = result["proof"], request._named["player"]["name"], stat_name(request.stat)
    value = lambda r: r[word] if word in r else r["goals"] + r["assists"]
    first, best = [r["opponent"] for r in rows if r["rank"] == 1], value(rows[0])
    who = names_list(first) if len(first) < 4 else f"{len(first)} clubs"
    return {
        "tab": f"{surname(name)}, favourite opponents", "number": best, "unit": word[:-1] if best == 1 and word in ("goals", "assists", "shots", "minutes") else word,
        "say": f"{name} has the most {word} against {who}{request._scope}, with {best}{' each' if len(first) > 1 else ''}.",
        "bars": [{"name": r["opponent"], "value": value(r)} for r in rows],
        "chips": [f"{name} goals against {first[0]}", f"{name} last 5 games"],
    }


def biggest_card(request, result, question):
    rows, team = result["proof"], request._named.get("team")
    made = {
        "tab": f"{team['name'] if team else 'All clubs'}, {'most goals' if request.stat == 'goals' else 'biggest ' + ('wins' if request.stat == 'wins' else 'defeats')}",
        "say": result["headline"] + ".",
        "chips": [f"{team['name']} biggest {'defeat' if request.stat == 'wins' else 'win'}", f"{team['name']} last 5 games"] if team else [],
    }
    if len(rows) <= STRIP_GAMES:
        made["strip"] = [{"value": r["score"], "name": f"{r['home']} v {r['away']}", "note": r["date"], "hit": r["rank"] == 1} for r in rows]
    return made


def streak_card(request, result, question):
    say, when, note = re.match(r"(.*: \d+ match(?:es)?), ([^(]*?)(?: \((.*)\))?$", result["headline"]).groups()
    n, name = len(result["proof"]), request._named["team"]["name"]
    one, more = {"wins": ("win", "wins in a row"), "unbeaten": ("game unbeaten", "games unbeaten"), "losses": ("defeat", "defeats in a row"), "clean_sheets": ("clean sheet", "clean sheets in a row")}[request.stat]
    made = {
        "tab": f"{name}, longest run", "number": n, "unit": one if n == 1 else more, "say": say + ".",
        "line": f"{when[0].upper()}{when[1:]}." + (f" It is {note}." if note else ""),
        "chips": [f"{name} longest {'unbeaten' if request.stat != 'unbeaten' else 'winning'} run", f"{name} last 5 games"],
    }
    if n <= STRIP_GAMES:
        made["strip"] = team_strip(result["proof"])
    return made


def team_comparison_card(request, result, question):
    totals = {r["team"]: r for r in result["proof"]}
    column, word, have = next(
        (column, word, have) for pattern, column, word, have in (
            (r"clean[- ]sheet", "clean sheets", "clean sheets", "kept more clean sheets"), (r"conced|defen[cs]", "goals against", "goals conceded", "conceded more goals"),
            (r"goal|scor|attack", "goals for", "goals", "scored more goals"), ("", "won", "wins", "won more games"),
        ) if re.search(pattern, question, re.I))
    one, two = totals
    ahead = max(totals, key=lambda name: totals[name][column])
    level = totals[one][column] == totals[two][column]
    return {
        "tab": f"{one} v {two}, season", "say": f"{one} and {two} are level on {word}{request._scope}." if level else f"{ahead} have {have}{request._scope}.",
        "versus": [{"name": name, "value": r[column]} for name, r in totals.items()],
        "line": " ".join(natural(part) for part in result["headline"].removesuffix(request._scope).split("; ")),
        "chips": [f"{one} v {two} last 5 meetings", f"{one} last 5 games", f"{two} last 5 games"],
    }


CARDS = {
    "player_recent_form": player_card, "player_season_stat": player_card, "team_recent_form": team_form_card,
    "team_season_record": team_season_card, "top_players": top_card, "competition_table": table_card,
    "head_to_head": meetings_card, "player_comparison": comparison_card, "team_ranking": team_ranking_card, "team_by_season": by_season_card,
    "biggest_results": biggest_card, "team_streak": streak_card, "team_comparison": team_comparison_card,
    "player_by_season": by_season_card, "rate_ranking": rate_card, "big_games": big_games_card, "favourite_opponents": opponents_card,
}


def computed_card(template, headline, rows):
    """A big number only when the sentence is about one number and says what it counts."""
    say = headline.replace("n/a", "unavailable")
    made = {"say": say if say.endswith((".", "!", "?")) else f"{say}."}
    numbers = [(m, rows[int(m[1]) - 1][m[2]]) for m in re.finditer(r"\{(\d+)\.(\w+)\}", template)]
    numbers = [(m, v) for m, v in numbers if isinstance(v, (int, float)) or v == "n/a"]
    if len(numbers) == 1 and numbers[0][1] != "n/a":
        m, value = numbers[0]
        unit = UNIT.match(template[m.end():])
        if unit and len(unit[1]) <= 24:
            made.update(number=value, unit=unit[1])
    return made
