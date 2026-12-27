"""The short version of an Answer that the page draws: one sentence, one big number, no jargon."""
import re

from app import rules
from app.rules import season_name, stat_name

STRIP_GAMES = 10
FIVE_SEASONS = "In the last five seasons"
ALL_FIVE, THIS_SEASON = "What about all five seasons?", "What about this season?"
# What a big number may count, with a competition or a few plain words before it.
UNIT = re.compile(
    r" ((?:[A-Z]\w+ ){0,3}(?:(?:league|home|away|big|key|own|yellow|red) )*"
    r"(?:goal(?: involvement| contribution)?s?|assists?|xG|xA|shots?|chances?|touch(?:es)?|pass(?:es)?|tackles?|interceptions?|fouls?|cards?|minutes?"
    r"|games?|match(?:es)?|appearances?|starts?|wins?|draws?|loss(?:es)?|defeats?|points?|clean sheets?)"
    r"(?: on target| created| won| committed| suffered| conceded| and assists)?(?: per (?:90|game|match|shot on target|shot|goal))?)(?![\w-])")
# "1 goals", as the AI writes the word before it knows the number. "Ligue 1 goals" stays.
ONE_OF_MANY = re.compile(r"(?<![\d.,/–-])(?<!Ligue )\b1 ((?:own |league |yellow |red )?(?:goal|assist|win|draw|game|club|title|point|card|season|defeat|match(?=es)|loss(?=es)))e?s\b")

# First words that lose their capital when something is put before them. Any other may be a name.
OPENS = re.compile(r"(?:The|An?(?= [a-z])|In|On|At|By|For|From|Of|With|Without|Across|Over|Among|Both|All|Only|No|None|Nobody|Neither|Each|Every|There|He|She|They|It|His|Her|Their|Its|"
                   r"That|This|Those|These|Most|More|Fewest|Players|Clubs|Teams|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten)\b(?!-[A-Z])")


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


def team_strip(proof):
    words = {"Win": "Won", "Draw": "Drew", "Loss": "Lost"}
    return [
        {"value": words[r["result"].split(" ")[0]], "name": r["opponent"], "hit": r["result"] == "Win",
         "note": r["score"] + "".join(f", {pens}" for pens in re.findall(r"\((.*)\)", r["result"]))}
        for r in proof
    ][::-1]


def short_date(day):
    return f"{day.day} {day:%b %Y}"


def names_list(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def by_season_card(request, rows, name, tab, have, chip):
    """The Card of a player's or a team's stat in each season."""
    word = stat_name(request.stat)
    value = lambda r: r[word] if word in r else "n/a" if r["goals"] == "n/a" else r["goals"] + r["assists"]
    best = max(v for v in map(value, rows) if v != "n/a")
    top = [r["season"] for r in rows if value(r) == best]
    top = names_list(top) if len(top) < 4 else f"{len(top)} seasons, most recently {names_list(top[:-4:-1])}"
    where = request._scope.replace(" in the last five seasons", "")

    def note(r):
        if value(r) == "n/a":
            return "not available"
        counted = r.get("games counted", r["games"])
        return count(r["games"], "game") if counted == r["games"] else f"{counted} of {r['games']} games"

    return {
        "tab": f"{tab}, by season",
        **({"line": f"{FIVE_SEASONS}."} if best else {}),
        "say": f"{whose(name)} most {word} in a season{where}: {best}, in {top}." if best else f"{name} {have} no {word}{request._scope}.",
        "strip": [{"value": "–" if value(r) == "n/a" else value(r), "name": r["season"], "note": note(r), "hit": value(r) == best > 0} for r in rows],
        "chips": [chip, f"{name} last 5 games"],
    }


def seasons_line(text, seasons, covered):
    """The seasons an Answer covers, as a sentence, unless its text already names them."""
    if len(seasons) == len(covered):
        return None if re.search(r"\b(?:last|past) (?:five|5) seasons\b", text, re.I) else f"{FIVE_SEASONS}."
    named = rules.season_text(text)[1] | rules.bare_years(text) | {rules.meant_season(words, covered[-1]) for words in rules.SEASON_WORDS.findall(text)}
    return None if seasons <= named else f"In {names_list([rules.season_name(s) for s in sorted(seasons)])}."


def without_seasons(text, first, last):
    """A sentence without the words that say it covers every season from the first to the last."""
    seasons = rf"(?:(?:in|over|across|during|for) the (?:last|past) (?:five|5) seasons|(?:since|from) (?:the )?{season_name(first)}(?: season)?(?: (?:to|until) {season_name(last)})?)(?![\w/])"
    text = re.sub(rf"\b{seasons} of\b", "in", text, flags=re.I)  # "The most goals in the last five seasons of the Premier League".
    # The comma after them goes too if they were put between commas, or came first.
    text = re.sub(rf"(?:^((?:yes|no),) |^|, ){seasons},", r"\1", text, flags=re.I)
    return re.sub(rf"(?:^|,? ){seasons}", "", text, flags=re.I).strip()


def since(text, first):
    """A sentence with the first season it covers put before it."""
    start = f"since {season_name(first)}, "
    if answered := re.match(r"(Yes|No)[,.:;] ", text):
        start, text = f"{answered[1]}, {start}", text[answered.end():]
    return start[0].upper() + start[1:] + (text[:1].lower() + text[1:] if OPENS.match(text) else text)


def add_to_line(card, text):
    card["line"] = f"{card.get('line') or ''} {text}".strip()


def add_competitions(card):
    """Says after the rest of the line which competitions an Answer over all of them counts. Not for one match, which was in only one."""
    add_to_line(card, "League and Champions League games only.")


def with_switch(chips, switch):
    """The buttons with the one for the other seasons first, in the place of the same one or else of the first."""
    return [switch, *([c for c in chips if c != switch] if switch in chips else chips[1:])] if chips else chips


def singular(text):
    return ONE_OF_MANY.sub(r"1 \1", text)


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
            made.update(number=value, unit=singular(f"{value} {unit[1]}").split(" ", 1)[1])
    return made
