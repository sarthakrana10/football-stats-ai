import re
from datetime import date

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
# What fans also call a stat.
OTHER_NAMES = {"xg": "expected goals", "xa": "expected assists", "chances_created": "key passes", "yellow_cards": "bookings"}
EVERYDAY = re.compile(rf"\b(?:(?:best|worst|most|least) )?({'|'.join(GLOSSARY)})s?\b", re.I)
OWN_STAT = re.compile(r"\b(?:by|using|based on|in terms of)\b(?! (?:season|league|competition|team|club)\b)", re.I)
ALL_TIME = re.compile(r"\b(?:career|ever(?![- ]since)|history|all[- ]time)\b", re.I)
NAMES_FIVE_SEASONS = re.compile(r"\b(?:five|5) seasons\b", re.I)
MANY_SEASONS = re.compile(r"\b(?:seasons|(?:by|each|every|per) season|career|ever|history|all[- ]time)\b", re.I)
# "His last 10/11 games" counts games.
WRITTEN_SEASON = re.compile(r"(?<![\d/-])(?!\d\d/\d\d (?:games?|match(?:es)?)\b)(?:((?:19|20)\d\d)[/-](?:19|20)?|(\d\d)/)(\d\d)\b(?![/-]\d)")
LONE_YEAR = re.compile(r"(?<![\d/-])\b20\d\d\b(?![/-]\d)")
EUROPEAN_FINAL = re.compile(r"^(?=.*\b(?:u?cl|champ(?:s|ion['’]?s?) league)\b).*\bfinals?\b", re.I)
# What only a finished season has. "Won the most games" is about any season.
SEASON_RESULT = re.compile(r"^(?!.*\b(?:games?|match(?:es)?|points?)\b).*\b(?:won|win|winners?|lifted)\b|\bchampions?(?! league)\b|\btitles?\b|\bcrowned\b|\brelegat|\brunners?[- ]?up\b|\bfinals?\b", re.I)
MONTHS = "january|february|april|june|july|august|september|october|november|december"
# "On 10/11" and "on Saturday 10/11" are dates.
ON_A_DATE = re.compile(r"\bon (?:the |\w+day,? )?\d\d/(?:0\d|1[0-2])\b(?!/)", re.I)
# A year that isn't a season: in a date, or a number such as "2000 minutes".
NO_SEASON = re.compile(
    rf"\b(?:{MONTHS}|march|may|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec) (?:19|20)\d\d\b"
    r"|\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{4}-\d\d-\d\d\b|\b(?:than|over|under|least) \d{4}\b|\b\d{4}(?:\+| ?(?:min|pass|touch|or more|or fewer))", re.I)
# A year that stands for a season, such as "in 2007" or "2007 season". Not every number like it: Como 1907 is a club.
BARE_YEAR = re.compile(
    r"\b(?:in|during|since|for|from|of|until|till|before|after|between|and|or|to|by)(?: the)? ((?:19|20)\d\d)\b(?![/-]\d)"
    r"|\b((?:19|20)\d\d)(?= season)|(?<![/-])\b(20\d\d)(?=\W*$)", re.I)
# Words that ask for a season the data has, next to one it may not have.
HELD_SEASON = re.compile(r"\b(?:(?:this|last|previous|current) (?:season|year|term|campaign)|season before last|(?:two|2) seasons ago|(?:last|past) \w+ seasons|(?:and|or|vs?|versus|than|to|until|with) now)\b", re.I)
# In the text season_text gives, where "#" is a season.
SEASON_RANGE = re.compile(r"\b(?:since|from|between|before|after|until|starting(?: in)?) (?:the |start of |beginning of |seasons? )*#|# (?:up )?(?:to|through|until|-|–) |# seasons? (?:onwards?|to date)\b", re.I)

# "Since 2022/23" or "since the start of 2022", but not "since 2022/23 until May" or "since the 2022 World Cup".
SINCE_SEASON = re.compile(
    r"\b(?:ever )?since (?:the )?(?:(?:start|beginning) of (?:the )?)?(?:season )?(\d{2,4}[/-]\d{2,4}|(?:19|20)\d\d)\b(?:[- ](?:season|campaign)\b)?"
    r"(?![/'’-]| (?:[\w'’-]+ ){0,3}(?:world cup|euros?|finals?|summer|winter|transfer)\b)", re.I)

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


# "Given away", "5 points away from Arsenal" and "how many goals away is he from 10" are not about where a match was, and "home country" isn't either.
NOT_AWAY = re.compile(r"\b(?:giv(?:e|es|en|ing)|gave|throw(?:s|n|ing)?|threw) away\b|\baway (?:from|(?:is|are|was|were)\b.+? from)\b", re.I)
HOME = re.compile(r"\bhome\b(?![- ](?:town|country|nation|grown)s?\b)", re.I)
# Words by which a question leaves something out. Code can't always tell what, so it fills no blank from such a question.
OUTSIDE = "except|excluding|exclude|without|outside|other than|apart from|besides|ignoring|minus|not (?:counting|including)"
LEAVES_OUT = re.compile(rf"\b(?:{OUTSIDE}|not|non|away from(?! home))\b|n['’]t\b", re.I)
# "Which former West Ham player" and "players who left West Ham" are about games for other clubs.
NO_LONGER_THERE = re.compile(r"\b(?:former(?:ly)?|ex|left|used to|once|previously|no longer|departed|sold)\b", re.I)
# The text before a competition that is left out, with the ones named before it as commas: "outside the ,,, and ".
JUST_OUTSIDE = re.compile(rf"\b(?:{OUTSIDE})(?: (?:for|in|the))* (?:,+ (?:and|or) (?:the )?)*$", re.I)
# A player's goals never count own goals, so "goals excluding own goals" asks for nothing else.
WITHOUT_OWN_GOALS = re.compile(rf"\b(?:{OUTSIDE}|not|\w+n['’]?t (?:count|include)) (?:any |the |his |her |their )?own goals\b", re.I)
# "PSV record and points" asks for both.
RESULTS = r"(?:record|results|wins|draws|losses|defeats)"
RECORD_AND_POINTS = re.compile(rf"\b{RESULTS}(?:,| and| with| plus| &) (?:points|pts)\b|\b(?:points|pts)(?:,| and| plus| &) {RESULTS}\b", re.I)
ALL_COMPETITIONS = re.compile(r"\b(?:all|every) (?:the )?comp(?:etition)?s?\b", re.I)


def venue(question):
    """"home" or "away" if the question is about one of them, and None if it is about both or neither."""
    text = NOT_AWAY.sub("", re.sub(r"\baway from home\b", "away", question, flags=re.I))
    home, away = HOME.search(text), re.search(r"\baway\b", text, re.I)
    return None if bool(home) == bool(away) else "home" if home else "away"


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


def stat_words(column):
    """Every name of a stat, as the prompt lists them: "xG or expected goals"."""
    return " or ".join([stat_name(column), *([OTHER_NAMES[column]] if column in OTHER_NAMES else [])])


def stats_named(question):
    """The recorded stats a question names in full. One inside a longer name doesn't count: "big chances created" doesn't name chances created, or "key passes" passes."""
    named = {c: words[0] for c in db.MATCH_STATS if (words := re.findall(rf"\b(?:{'|'.join(map(re.escape, stat_words(c).split(' or ')))})\b", question, re.I))}
    return {c for c, word in named.items() if not any(word != longer and word.lower() in longer.lower() for longer in named.values())}


def stat_unit(stat, n):
    """What a number of a stat is called, such as "goal" for 1."""
    if n == 1 and stat == "goals_and_assists":
        return "goal or assist"
    return re.sub(r"^(goal|assist|shot|minute|chance|yellow card)s\b", r"\1", stat_name(stat)) if n == 1 else stat_name(stat)


def season_name(season):
    return f"{season}/{(season + 1) % 100:02d}"


def finished(season, current, today):
    """Whether a season has a winner. Every League and the Champions League are over by 15 June."""
    return season < current or today >= date(season + 1, 6, 15)


def meant_season(words, current):
    words = words.lower()
    return current - (2 if "before" in words or "ago" in words else 1 if "last" in words else 0)


def season_names(seasons):
    return ", ".join(season_name(s) for s in sorted(seasons))


def limited_stats(sql):
    return [c for c in COVERAGE if re.search(rf"\b{c}\b", sql, re.I)]


def first_covered(sql):
    return max((COVERAGE[c] for c in limited_stats(sql)), default=0)


def season_text(question):
    """A question with each season written out, such as "2023/24", "2023-24" or "23/24", as "#", and without its dates. Then those seasons."""
    found = set()

    def written(m):
        year, short, end = m.groups()
        season = int(year or ("19" if short >= "50" else "20") + short)
        if (season + 1) % 100 != int(end):
            return m[0]
        found.add(season)
        return "#"
    text = WRITTEN_SEASON.sub(written, NO_SEASON.sub(" ", ON_A_DATE.sub(" ", question)))
    return text, found


def bare_years(text):
    return {int(y) for found in BARE_YEAR.findall(text) for y in found if y}


def names_a_held_season(question, text, covered):
    """Whether a question also asks for a season the data has. The year the Current season ends in is partly one."""
    years = {int(y) for y in re.findall(r"\b20\d\d\b", text)}
    return bool(HELD_SEASON.search(text) or years & set(covered) or re.search(rf"\b{covered[-1] + 1}\b(?![/-]\d)", question))


def seasons_not_held(question, covered, read=(), bare=False):
    """The seasons a question asks for, if the data has none of them. "read" is the years the AI read in it.
    With "bare", a year on its own counts too. It may also be something else, so that is only for once the AI has read the question."""
    text, written = season_text(question)
    named = written or bare and bare_years(text) or set(read)
    if read and re.search(r"\bbefore (?:the )?#", text, re.I):
        named = set(read)  # "The season before 2022/23" names a season it doesn't ask for.
    if not named or named & set(covered) or names_a_held_season(question, text, covered) or reaches_the_data(text, named, covered, () if set(read) & set(covered) else read):
        return set()
    return named


def reaches_the_data(text, named, covered, read=()):
    """Whether a range that starts or ends outside the data runs into it, such as "since 2019/20"."""
    text = re.sub(r"\b(?:19|20)\d\d\b", "#", text)
    start = r"(?:the |start of |beginning of |end of |seasons? )*#"
    if min(named) < covered[0] and max(named) > covered[-1]:
        return bool(re.search(rf"\b(?:since|from|between) {start}|# ?(?:to|through|until|till|-|–)", text, re.I))
    if min(named) > covered[-1]:
        return bool(re.search(rf"\b(?:before|until|till|up to) {start}", text, re.I))
    # "From 2007/08" can also mean that one season, so the AI's reading of it wins.
    opens = rf"\b(?:after|between{'' if read else '|from|starting(?: in)?'}) {start}|# ?(?:to|through|until|till|onwards?|-|–)(?!\w)|# seasons? (?:onwards?|to date)\b"
    return bool(re.search(r"\bsince\b", text, re.I) or len(named) == 1 and re.search(opens, text, re.I))


def since_before_the_data(question, covered):
    """Whether a question asks for everything since a season before the data, which is every Covered season."""
    text, written = season_text(question)
    named = written | bare_years(text)
    return bool(named and max(named) < covered[0] and re.search(r"\bsince\b", text, re.I) and not names_a_held_season(question, text, covered))


def without_since(question, covered):
    """The rest of a question that asks for everything since the first Covered season or an earlier one, which is every Covered season.
    None if it doesn't ask that, or also says something else of when."""
    since = SINCE_SEASON.search(question)
    if not since:
        return None
    seasons = {int(since[1])} if since[1].isdigit() else season_text(since[1])[1]
    rest = question[:since.start()] + question[since.end():]
    ends = re.search(r"\b(?:until|till|up to|before|after)\b", rest, re.I)
    if not seasons or max(seasons) > covered[0] or ends or asked_seasons(rest, covered[-1]) or part_of_seasons(rest) or names_one_season(rest) or HELD_SEASON.search(rest):
        return None
    return rest


def asked_seasons(question, current):
    """The seasons a question names: none if it names none, or None if it covers several that it doesn't list."""
    text, written = season_text(question)
    asked = written | {meant_season(w, current) for w in SEASON_WORDS.findall(question)}
    if SEASON_RANGE.search(text):
        return None
    if not asked and re.search(r"\b(?:seasons?|career|ever|history|all[- ]time|since|last|first|20\d\d)\b", question, re.I):
        return None
    return asked


def part_of_seasons(question):
    """Whether a question is about a range of seasons, a month or a date, which no season blank can hold."""
    return bool(SEASON_RANGE.search(season_text(question)[0]) or ON_A_DATE.search(question) or PART_OF_SEASONS.search(question))


def names_one_season(question):
    """Whether a question names a season in words asked_seasons can't read, such as "in 2023" or "last term"."""
    return bool(re.search(r"\b20\d\d\b|\bprevious season\b|\b(?:last|previous) (?:year|term|campaign)\b", question, re.I))


def seasons_when_unnamed(covered, every):
    """The seasons that count when a question names none, for Verified and Computed Answers alike. "every" is whether this kind of question covers them all, as a record does."""
    return set(covered) if every else {covered[-1]}


def with_title_season(question, europe, current, today):
    """A question about a title with its one bare year written out as a season, such as "2025/26".
    A Champions League final is played in the year its season ends. A League's year is the one its season starts in, unless that season isn't finished: then it is the one it ends in."""
    years = LONE_YEAR.findall(question)
    if len(years) != 1 or season_text(question)[1] or part_of_seasons(question):
        return question
    year = int(years[0])
    return LONE_YEAR.sub(season_name(year - 1 if europe or not finished(year, current, today) else year), question)


def says_when(question, current):
    """Whether a question says in any way which seasons, months or dates it is about."""
    return bool(asked_seasons(question, current) != set() or part_of_seasons(question) or names_one_season(question) or HELD_SEASON.search(question))


def names_them_all(question, covered):
    """Whether a question names the Covered seasons itself, so that an Answer needn't say where the data starts. "Since 2019/20" reaches further back."""
    text, written = season_text(question)
    named = written | bare_years(text) | {int(y) for y in re.findall(r"\b20\d\d\b", text)}
    return bool(asked_seasons(question, covered[-1]) or NAMES_FIVE_SEASONS.search(question) or named and min(named) >= covered[0])


def coverage_note(sql, question, seasons, covered, said=False):
    """What the data lacks of what was asked, or None. "said" is whether the Answer already says that there is nothing earlier."""
    asked = asked_seasons(question, covered[-1]) or set()
    years = {int(y) for y in re.findall(r"(?<![/-])\b20\d\d\b", question)} | bare_years(question) | season_text(question)[1] | asked
    outside = {y for y in years if y < covered[0]} | {y for y in asked if y > covered[-1]}
    stats = limited_stats(sql) or [c for c in COVERAGE if re.search(rf"\b{re.escape(stat_name(c))}(?!\w)", question, re.I)]
    stats = [c for c in stats if c.endswith("_per90") or c in db.RATIOS] or [c for c in stats if c not in db.QUALIFIED]
    first = max((COVERAGE[c] for c in stats), default=0)
    if stats and (MANY_SEASONS.search(question) or any(y < first for y in years)):
        return stats_note(stats, first, seasons)
    if not said and (outside or ALL_TIME.search(question)):
        return f"The data covers {season_name(covered[0])} to {season_name(covered[-1])} only."
    return None


def stats_note(stats, first, seasons=()):
    then = f"this uses {season_names(seasons)} only" if seasons and min(seasons) >= first else "this has none for earlier seasons"
    return f"The data has {', '.join(map(stat_name, stats))} from {season_name(first)} on, so {then}."
