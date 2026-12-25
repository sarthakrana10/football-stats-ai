"""Reads the plainest questions without the AI, such as "Haaland goals this season" and "Bundesliga table" (ADR 0013).
Its word lists may only turn a question away: one word that isn't on them sends the question to the AI."""
import re

from app import rules
from app.names import words

STATS = {word: stat for stat in ("yellow_cards", "xg", "xa", "minutes", "chances_created", "shots", "shots_on_target") for word in rules.stat_words(stat).lower().split(" or ")}
STATS |= {"goals": "goals", "assists": "assists", "goals and assists": "goals_and_assists"}
STAT = "|".join(sorted(STATS, key=len, reverse=True))
FILLER = (r"(?:by |of )?<player>(?: ?['’]s)?|(?:in |during |for )?(?:the )?<season>(?: ?['’]s| season)?|(?:in )?(?:the )?(?:<competition>|league)"
          r"|how many|how much|what(?: is| are|['’]?s)|show(?: me)?|tell me|give me|please|number of|the|has|have|had|did|does|got|get")
# Not for every stat: "in how many minutes has he scored" isn't about his minutes.
VERBS = {"goals": "scored?", "minutes": "play(?:ed)?", "shots": "taken?"}
SEASON = re.compile(f"{rules.SEASON_WORDS.pattern}|{rules.WRITTEN_SEASON.pattern}", re.I)


def read_plain(question, read, current):
    """The blanks of a question about one settled player and one stat, or about one competition's table. None if it is anything else, for the AI to read."""
    players, codes, asked = list(read.named["players"].values()), list(read.competitions.items()), rules.asked_seasons(question, current)
    if "<" in question or read.named["teams"] or read.unknown or len(players) > 1 or len(codes) + read.league > 1 or asked is None or len(asked) > 1:
        return None
    text = question
    if players:
        spelled, name = words(text), players[0]["words"]
        places = [i for i in range(len(spelled)) if tuple(word for word, _, _ in spelled[i:i + len(name)]) == name]
        if len(places) != 1:
            return None
        text = f"{text[:spelled[places[0]][1]]}<player>{text[spelled[places[0] + len(name) - 1][2]:]}"
    for typed, _ in codes:
        text = text.replace(typed, "<competition>", 1)
    said = [m[0].lower() for m in SEASON.finditer(text)]
    if len(said) != len(asked):
        return None
    text = " ".join(SEASON.sub("<season>", text).lower().split())
    subject = STAT if players else "table|standings"
    left = re.sub(rf"(?<!\w)(?:(?P<subject>{subject})|{FILLER})(?!\w)", lambda m: "#" if m["subject"] else " ", text)
    found = re.findall(rf"(?<!\w)(?:{subject})(?!\w)", text)
    if left.count("#") != 1 or len(found) != 1:
        return None
    competition = codes[0][1] if codes else "league" if read.league else None
    if not players:
        return {"query": "competition_table", "competition": competition} if codes and not said and not left.strip(" #?!.,") else None
    stat = STATS[found[0]]
    # "How many goals did he score" without a season may mean all of them.
    if not said and re.search(r"\b(?:did|had)\b", text):
        return None
    if re.sub(rf"\b(?:{VERBS.get(stat, '#')})\b", " ", left).strip(" #?!.,"):
        return None
    return {"query": "player_season_stat", "player": players[0]["name"], "stat": stat, "competition": competition, "season": season_blank(said, asked, current)}


def season_blank(said, asked, current):
    """The season as the AI writes it: a word for a word, and the year it starts for one written out."""
    if not said:
        return None
    season = next(iter(asked))
    return season if re.search(r"\d\d", said[0]) else {current: "this", current - 1: "last", current - 2: "before last"}[season]
