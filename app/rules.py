import re

from app import db

GLOSSARY = {
    "finisher": "goals_per_shot",
    "clinical": "goals_per_shot",
    "accurate shooter": "shots_on_target_pct",
    "passer": "pass_completion_pct",
    "playmaker": "chances_created",
    "creative": "chances_created",
}
COVERAGE = dict.fromkeys(
    [*[c for c, (source, _) in db.MATCH_STATS.items() if source == "d"], *[f"{c}_per90" for c in db.PER90], *db.RATIOS, *db.QUALIFIED],
    db.DETAILED_FROM_SEASON,
)
EVERYDAY = re.compile(rf"\b(?:(?:best|worst|most|least) )?({'|'.join(GLOSSARY)})s?\b", re.I)
OWN_STAT = re.compile(r"\b(?:by|using|based on|in terms of)\b(?! (?:season|league|competition|team|club)\b)", re.I)
ALL_TIME = re.compile(r"\b(?:career|ever|history|all[- ]time)\b", re.I)
MANY_SEASONS = re.compile(r"\b(?:seasons|(?:by|each|every|per) season|career|ever|history|all[- ]time)\b", re.I)
SEASON = r"(?:20\d\d[/-](?:20)?\d\d|\d\d/\d\d)\b"
SEASON_RANGE = re.compile(rf"\b(?:since|from|between|before|after|until) (?:the |start of |beginning of |seasons? )*{SEASON}|{SEASON} (?:up )?(?:to|through|until|-|–) ", re.I)

MONTHS = "january|february|april|june|july|august|september|october|november|december"
# What SEASON_RANGE misses: ranges in words or bare years, several seasons but not all five, months and dates.
PART_OF_SEASONS = re.compile(
    rf"\bsince\b|\b(?:{MONTHS}|christmas|boxing day|new year)\b"
    r"|\b(?:in|during|of|from|until|by|before|after|last|early|late|mid|\d+(?:st|nd|rd|th)?)[- ](?:march|may|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b|\b(?:march|may) \d"
    r"|\b(?:(?:this|last|past|previous) (?:\w+ )?|per |each |every )(?:day|week|weekend|fortnight|month)s?\b"
    r"|\b(?:[2-4]|two|three|four|couple of|few|several|both) (?:\w+ )?seasons\b(?! ago)|\bnext season\b|\bhalf of (?:the|this|last) season\b"
    r"|\bthis (?:and|or|vs?|versus|to) (?:the )?last season\b|\b(?:and|or|vs?|versus|than|to|with) (?:the )?last(?: one)?\W*$"
    r"|\b(?:from|between) 20\d\d\b|\b20\d\d (?:and|or|to|through|until|till|onwards?|-|–)(?!\w)|\b\d{1,2}/\d{1,2}/\d{2,4}\b"
    r"|\b(?:until|after|(?<!season )before) (?:the )?(?:(?:last|this) season|season before last|(?:two|2) seasons ago|20\d\d)\b"
    r"|\b20\d\d-\d\d-\d\d\b", re.I)
SEASON_WORDS = re.compile(r"\b(?:the )?(season before last(?: season)?|(?:two|2) seasons ago|last season|this season)\b", re.I)
PENALTY = re.compile(r"\b(?:penalt(?:y|ys|ies)|pens|spot[- ]kicks?)\b(?! (?:area|box))", re.I)
SHOOTOUT = re.compile(r"\bshoot[- ]?outs?\b", re.I)
DECIDED_ON_PENALTIES = re.compile(
    r"\b(?:won|win(?:s|ning)?|lost|los(?:e|es|ing)|beat(?:en)?|decided|settled|went|go(?:es|ne|ing)?|through|out|eliminated)\b"
    r"(?:(?!\b(?:scored|goals?)\b)[^?.])*?\b(?:on|by|after|to|via|in|and|or) (?:penalties|pens)\b"
    r"|\b(?:need(?:ed|s)?|extra[- ]time (?:and|or)) (?:penalties|pens)\b", re.I)


def asks_penalties(question):
    """Penalties scored, taken, missed or won, but not a match decided on penalties."""
    return not SHOOTOUT.search(question) and bool(PENALTY.search(DECIDED_ON_PENALTIES.sub("", question)))


def everyday_word(text):
    found = EVERYDAY.search(text)
    return (found[0], GLOSSARY[found[1].lower()]) if found and not OWN_STAT.search(text) else None


def word_label(word):
    return f"{word[0][0].upper()}{word[0][1:]} = {stat_name(word[1])}"


def stat_name(column):
    text = column.replace("_per90", " per 90").replace("_pct", " %").replace("_", " ")
    return re.sub(r"^x([ga])\b", lambda m: f"x{m[1].upper()}", text)


def season_name(season):
    return f"{season}/{(season + 1) % 100:02d}"


def meant_season(words, current):
    words = words.lower()
    return current - (2 if "before" in words or "ago" in words else 1 if "last" in words else 0)


def season_names(seasons):
    return ", ".join(season_name(s) for s in sorted(seasons))


def limited_stats(sql):
    return [c for c in COVERAGE if re.search(rf"\b{c}\b", sql, re.I)]


def first_season(sql):
    return max((COVERAGE[c] for c in limited_stats(sql)), default=0)


def asked_seasons(question, current):
    """The seasons a question names: none if it names none, or None if it covers several that it doesn't list."""
    asked = {int(y) for y in re.findall(r"\b(20\d\d)[/-](?:20)?\d\d\b", question)}
    asked |= {2000 + int(a) for a, b in re.findall(r"(?<![\d/-])(\d\d)/(\d\d)\b(?![/-])", question) if int(b) == int(a) + 1}
    asked |= {meant_season(w, current) for w in SEASON_WORDS.findall(question)}
    if SEASON_RANGE.search(question):
        return None
    if not asked and re.search(r"\b(?:seasons?|career|ever|history|all[- ]time|since|last|first|20\d\d)\b", question, re.I):
        return None
    return asked


def part_of_seasons(question):
    """Whether a question is about a range of seasons, a month or a date, which no season blank can hold."""
    return bool(SEASON_RANGE.search(question) or PART_OF_SEASONS.search(question))


def names_one_season(question):
    """Whether a question names a season in words asked_seasons can't read, such as "in 2023" or "last term"."""
    return bool(re.search(r"\b20\d\d\b|\bprevious season\b|\b(?:last|previous) (?:year|term|campaign)\b", question, re.I))


def outside_data(outside, covered):
    return f"{season_names(outside)} is outside the data, which covers {season_name(covered[0])} to {season_name(covered[-1])}"


def coverage_note(sql, question, seasons, covered):
    asked = asked_seasons(question, covered[-1]) or set()
    years = {int(y) for y in re.findall(r"(?<![/-])\b20\d\d\b", question)} | asked
    outside = {y for y in years if y < covered[0]} | {y for y in asked if y > covered[-1]}
    if outside and seasons:
        return f"{outside_data(outside, covered)}, so this uses {season_names(seasons)} instead."
    stats = limited_stats(sql) or [c for c in COVERAGE if re.search(rf"\b{re.escape(stat_name(c))}(?!\w)", question, re.I)]
    stats = [c for c in stats if c.endswith("_per90") or c in db.RATIOS] or [c for c in stats if c not in db.QUALIFIED]
    first = max((COVERAGE[c] for c in stats), default=0)
    if stats and (MANY_SEASONS.search(question) or any(y < first for y in years)):
        return stats_note(stats, first, seasons)
    if outside or ALL_TIME.search(question):
        return f"The data covers {season_name(covered[0])} to {season_name(covered[-1])} only."
    return None


def stats_note(stats, first, seasons=()):
    then = f"this uses {season_names(seasons)} only" if seasons and min(seasons) >= first else "this has none for earlier seasons"
    return f"The data has {', '.join(map(stat_name, stats))} from {season_name(first)} on, so {then}."
