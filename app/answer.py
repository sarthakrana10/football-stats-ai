import hashlib
import json
import math
import os
import re
from datetime import date, timezone
from decimal import Decimal
from itertools import product
from typing import Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from app import db, names, rules, runware, sql_checks, ties
from app.card import ALL_FIVE, FIVE_SEASONS, THIS_SEASON, UNIT, add_competitions, add_to_line, computed_card, names_list, seasons_line, since, the, with_switch, without_seasons
from app.rules import season_name, season_names
from app.verified import library
from app.verified.shared import ACROSS_LEAGUES, COMPETITION_BLANK, COMPETITIONS, LEAGUES, number, player_label, plural

MODEL = "anthropic:claude@haiku-5.5"
USD_PER_MILLION_TOKENS = {"input": 0.10, "output": 0.50, "cached": 0.01, "cache_write": 0.125}

OPINION = "I can't answer that yet. Try one of these instead:"
NO_PENALTIES = "I don't have penalty goals or misses, only total goals."


NAMES = ("player", "team", "opponent", "against")


class Request(BaseModel):
    # The AI must fill in every blank, even with null, or it could leave out a condition without noticing.
    model_config = ConfigDict(extra="forbid", json_schema_extra=lambda schema: schema.update(required=[k for k in schema["properties"] if k != "rephrasings"]))
    query: Literal[(*library.DEFINITIONS, "none", "not_in_data")]
    player: str | None
    team: str | None
    opponent: str | None
    stat: Literal[tuple(dict.fromkeys(stat for d in library.DEFINITIONS.values() for stat in d.stats))] | None
    games: int | None
    competition: Literal[tuple(COMPETITION_BLANK)] | None
    limit: int | None
    season: Literal["this", "last", "before last", "every"] | int | None = None
    venue: Literal["home", "away"] | None = None
    against: str | None = None
    at_least: int | None = None
    rephrasings: list[str] | None = Field(None, exclude=True)
    _named: dict = PrivateAttr(default_factory=dict)
    _seasons: list | None = PrivateAttr(None)
    _scope: str = PrivateAttr("")
    _all_time: bool = PrivateAttr(False)  # Whether the Answer has to say that there is nothing before the first Covered season.
    _today: date = PrivateAttr(None)
    _left_club: bool = PrivateAttr(False)  # Whether the player has left the team asked about.

    def only(self):
        """The limits on which matches count, as the database queries take them."""
        return {
            "seasons": self._seasons, "competitions": LEAGUES if self.competition == "league" else self.competition and [self.competition], "at_home": self.venue and self.venue == "home",
            "against": self._named["against"]["id"] if self.against else None,
        }


LEAGUE = f"""When the question says "league" on its own, such as "league goals" or "in the league", it means the five domestic leagues ({", ".join(LEAGUES)}) and never the Champions League. "League" inside a competition's name, such as Champions League or Premier League, means that competition."""

EVERY = """the fan wants a whole total or an all-time answer and not one season's, however it is worded: everything a player or team has done, his whole spell at a club, the most there has ever been, the last five seasons, or a number for each season"""

REWRITE = """You rewrite the latest question sent to a football stats app so that it makes sense on its own, as JSON: "question".

The message is a JSON object with "earlier" (what was asked before and the answer shown, oldest first) and "latest".
If the latest question only makes sense after the earlier ones, write it out in full. Keep every player, team, opponent, competition (also just "league"), season, home or away and ranking size (top 5) that the conversation is still about, unless the latest question changes it. Replace words like "him", "they", "that team" with the name from the earlier questions or answers.
Keep season words as they were asked, such as "last season". If the latest question already makes sense on its own, return it unchanged.
Never answer it, and never add a condition nobody asked for."""

MISSING = """a competition not listed above (such as the World Cup or a domestic cup), a national team's games (such as a player's goals for England; the country of a club or a competition is not a national team) or a fact with no column and no way to work it out from the columns (such as goal minutes, penalty goals or misses, players' positions, ages, managers, possession or saves)"""

PICK = f"""You pick the Verified query that answers a football stats question and fill its blanks, as a JSON request.

The message is a JSON object with "question" and "found". "found" lists the players and teams the question names, each with the records that match it. found.players and found.teams are keyed by the name as written in the question. A player blank, and the opponent blank of {library.with_opponent(player=True)}, takes one of the found.players keys. A team or against blank, and the opponent blank of {library.with_opponent(player=False)}, takes one of the found.teams keys. Never copy one of the matching records into a blank. Never put a player in a team blank or a team in a player blank.
found.competitions gives the code of each competition the question names, keyed by the name as written, such as "prem".
"unknown", if it is there, lists words that match no player or team in the data. If the question uses them as the name of a player or team, put them in the blank as they are written, or in full for a short name such as "KDB".

These blanks mean the same on every query that takes them. Each is null unless the question asks for it:
- competition: one of {json.dumps(COMPETITIONS)} (code to name), written as the code, or "league". {LEAGUE} For those five the blank is "league", except on competition_table and rate_ranking, which need one competition: there it is null. "Domestic" and "top flight" mean "league" too. If the question names no competition and no league, as in "Compare Rice and Palmer in shots last season", it is null, which counts every competition: never write "league" as a guess. Only a club's points are always "league" then.
- season: "this" for this season, also if the question asks how a player is doing now, "last" for last season (also "last term" or "the previous season"), "before last" for the season before last or two seasons ago, and "every" if {EVERY}. Null if the question doesn't say, as in "Salah goals" or "Rice's goals for West Ham": never write "this" as a guess. For a season written as a year, the year it starts, such as 2023 for "2023/24" or "23/24". Never work out a year from words like "last season". "Since" a season or a year, as in "Salah goals since 2022/23", is that year too, and the query is the one that fits the rest of the question: the app works out which seasons count.
- venue: "home" or "away", for home games only or away games only.
- against: the one team the matches were played against, such as Chelsea in "Haaland's goals against Chelsea".

The Verified queries are listed with the blanks each one takes. Every other blank is null.

{library.prompt()}

If no Verified query fits, the question asks for something a query's blanks can't express (such as "against top 6 teams", "since January", "from 2023 to 2025", "last 3 seasons", the most anyone has in one game or one season, this season compared with last, next season, a month, a date, "in games he started", a player's stats for one club on any query but player_season_stat, or a season on a query that takes none), its stat is not one a query lists word for word (big chances, red cards, tackles and fouls are not listed, and big chances are not chances), or the question names more than two players, the query is "none" with every blank null. "rephrasings" is null too: a question match records could answer, such as "Haaland's goals in games he started" or "Which team wins the most points per game?", is never an opinion, even when no Verified query fits it.

These everyday words mean a stat, so a question that uses one is never an opinion: {json.dumps(rules.GLOSSARY)}. If no Verified query has that stat, the query is "none" and "rephrasings" is null.

Only if the question asks for an opinion or a prediction, such as "Who is the most underrated player?", "Who is the most important player at Arsenal?" or "Who will win the league?", the query is "none" and "rephrasings" lists exactly two questions that ask for a number one of the Verified queries can measure, such as "Top 10 players by assists in the Premier League". For every other question "rephrasings" is null.

Only if you are sure that the data can't answer the question at all, because it needs {MISSING}, the query is "not_in_data" with every blank null, also when a Verified query has the stat: a player's club goals never answer a question about his goals for a national team. The columns, for each player in each match, are his team, the opponent, competition, season, date, home or away, both teams' goals, whether he started, {", ".join(db.MATCH_STATS)}. head_to_head also has who won a penalty shootout and its score, so a match two teams decided on penalties is not missing. What can be worked out from those is not missing, such as minutes per goal, a team's results or its place in the table, and nor is a stat no Verified query has or an unusual question: those are "none" if no Verified query fits. If you aren't sure, the query is "none" too."""

RULES = f"""You may read only these two views:
player_matches_ai: one row per player per match he played in, so never filter on minutes to count his games. A run of games in a row is over his own rows, as a match he missed neither counts nor ends it. Columns: player_id, player, team_id, team, match_id, competition, season, match_date, at_home, opponent, goals_for, goals_against, started, {", ".join(db.MATCH_STATS)}.
player_seasons_ai: one row per player per competition per season. Columns: player_id, player, team_id, team, competition, season, apps, starts, detailed_apps, team_matches, {", ".join(db.MATCH_STATS)}, {", ".join(f"{c}_per90" for c in db.PER90)}, {", ".join(db.RATIOS)}, {", ".join(db.QUALIFIED)}.
competition is one of {json.dumps(COMPETITIONS)} (code to name), written as the code. If the question names none, count every competition: player_seasons_ai has a row for each, so add them up with group by player_id, player, and show no competition column.
{LEAGUE} Filter on those five codes then, and say "in the league" in the headline about one player or team, or "across the five leagues" about a ranking over all of them.

season is the year a season starts: 2026 is 2026/27. The message's "current_season" is this season, so last season is one less, and the season before last or two seasons ago is two less. If {EVERY}, cover every season, with no season filter. If the question doesn't say which season, use the current one, except for matches against one opponent, what a player did for a club the question names (unless he still plays there and the query needs a column listed under Coverage), and a record, such as the most in one game, the best season, the biggest win or the longest run, or if the message has "not_played_this_season", which lists players or teams of the question without a game this season: those cover every season too. Write the season as a number, never look it up with max(season).

Coverage: these columns have values only from the season given: {json.dumps(rules.COVERAGE)}. All other columns cover every season. If the question asks for one of them in an earlier season, answer with the same stat for its first season instead, and do not name the earlier season in the headline. Leave them out of a query about an earlier season that does not ask for them. They can also be null in a covered match; never count null as zero, and leave nulls out of a ranking, as they sort first.
player_seasons_ai counts a player's whole season under his latest team, so for totals by team, or a team's top scorer, use player_matches_ai.
player_matches_ai repeats a match for every player in it, also when at_home or team is filtered. Unless the query is about one player, never count its rows. {sql_checks.COUNT_ONCE}

Per 90 is a stat divided by minutes played, times 90, over matches with known minutes only.
Qualified: {", ".join(f"{flag} is true for {rate}+ {stat} per match the player's team has played in that competition" for flag, (stat, rate) in db.QUALIFIED.items())}.
Own goals count in goals_for and goals_against but never in a player's goals; own_goals counts them. Penalty shootout kicks are never goals, and a match decided by a shootout is a draw.
Everyday words and the stat each one means: {json.dumps(rules.GLOSSARY)}. Rank and answer by that stat, unless the question itself names another one."""

COMPUTE = f"""You answer a football stats question that no Verified query fits by writing one PostgreSQL SELECT, as JSON: "seasons", "sql" and "headline".

{RULES}

The message's "found" lists, for each name in the question, the players (with their club in brackets) and teams it matches in the data. Filter on those full names exactly, without the club, such as player = 'Erling Haaland'. If the brackets give a player_id, filter on that instead of the name. found.competitions gives the code of each competition the question names, keyed by the name as written. For a player not in "found", match the full name with ilike. "unknown", if it is there, lists words that match nobody in the data. If the question is about a player or team with that name, return "sql" and "headline" as empty strings.

A rate is a per-90, a per-game average, a ratio or a percentage. A ranking of players by a rate counts only qualified players, so the query that ranks filters on the matching flag:
- {json.dumps({f"{c}_per90": "qualified_minutes" for c in db.PER90} | {c: sql_checks.FLAG_FOR[bottom] for c, (_, bottom, _) in db.RATIOS.items()})}
- a rate you work out yourself: the flag for what you divide by, qualified_shots for shots, qualified_shots_on_target for shots on target, otherwise qualified_minutes. From player_matches_ai, add player_id in (select player_id from player_seasons_ai where that flag and the same season and competition).
- return the columns rank, player, the numbers the rate comes from, then the rate, such as: select rank() over (order by goals_per90 desc) as rank, player, goals, minutes, goals_per90 from player_seasons_ai where competition = 'eng.1' and season = 2026 and qualified_minutes order by goals_per90 desc fetch first 10 rows with ties
- return 10 players if the question gives no number, and never more than 20. If it asks where one player ranks, rank everyone in a subquery and pick the player outside it.
Rankings by a total such as most goals, questions about named players, team rankings and single matches have no qualified filter.

Keep ties: use fetch first n rows with ties, never limit, and order by the ranked number only. "Top n" returns n rows, and a question for each season returns one row per season. Never return the same player twice unless a column such as season or competition tells the rows apart: add his rows up with group by player_id, player.

"seasons" is which seasons the fan meant, and the query covers those: a list of the years they start, such as [2024, 2025], if the question names them, also as "last season", even ones the data doesn't have; the current season's year if it asks how a player is doing now; "every" for every season, as explained above; or null if the question doesn't say. For a record with no season named it is "every". Null is not a guess at this season.

If the message has "last_finished_season", no later season has a champion, a runner-up, relegated teams or a final yet, so leave later ones out. A Champions League final is the last match of its season, so the 2026 final is in season 2025.

"headline" is one sentence that answers the question. Never type a number in it: quote every value from the rows as {{1.column}}, where 1 is the row number, such as {{1.goals}} for the goals column of the first row. "per 90" is the one number you may write. Rows count from 1. Never write that someone holds, shares or set a record, or "in history" or "all-time". Say who has the most instead. A record of wins, draws and losses is fine. Never mention the data, or say that the answer is for a whole career, spell or all meetings.

If the message has a "problem", your query in "previous_sql" failed a check. Write a new query that fixes the problem.

Only if the views cannot answer the question at all, because it needs {MISSING}, return "sql" and "headline" as empty strings. Never answer with a different stat or competition instead. Team results, points, streaks and records can be worked out from goals_for and goals_against, one row per match_id and team."""

FIX = """You write the one-sentence headline that answers a football stats question from the rows a query returned, as JSON: "headline".

The message is a JSON object with "question", "seasons" (the seasons the rows cover) and "rows" (row 1 is the first). Answer the question asked, in plain words for a football fan.
Never type a number in it: quote every value from the rows as {1.column}, where 1 is the row number, such as {1.goals} for the goals column of the first row. Rows count from 1. Quote only rows and columns that exist.
If the question claims a number ("did he score 20 goals?"), do not repeat it. Say yes or no, and quote the real number, such as "No, he scored {1.goals}".
If several rows share the best value, name every one of them, such as {1.team}, {2.team} and {3.team}.
Name a season only as {1.season} if the rows have that column, or as it is written in "seasons".
Never write that someone holds, shares or set a record, or "in history" or "all-time", as only a few seasons were counted. Say who has the most instead. A record of wins, draws and losses is fine.
Only state the answer. Never comment on the data, and never doubt the answer or say it should be checked."""

COVERS = "the last 5 seasons of the Premier League, La Liga, Bundesliga, Serie A, Ligue 1 and Champions League"
OUTSIDE_DATA = f"I can't answer that from my data. It only covers {COVERS}."
OUT_OF_TIME = "I couldn't work that one out. Try asking it another way."
NOBODY = "I have nobody called"
COULDNT_VERIFY = f"I couldn't verify an answer to that. My data only covers {COVERS}. Try asking it another way."
NOTHING_FOUND = "I found nothing like that in my data"
NO_EARLIER = "I don't have seasons before that."
NO_ROWS = "The query returned no rows. Check the names, competition codes and seasons it filters on, and return the rows the question asks for."

PROMPT_VERSION = hashlib.sha256((REWRITE + PICK + COMPUTE + FIX).encode()).hexdigest()[:12]


class Rewritten(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str


class Computed(BaseModel):
    # Required of the AI, so that it always says which seasons were meant.
    model_config = ConfigDict(extra="forbid", json_schema_extra=lambda schema: schema.update(required=list(schema["properties"])))
    seasons: list[int] | Literal["every"] | None = None
    sql: str
    headline: str


class Headline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline: str


REPAIR_ROWS = 12
# What makes the Covered seasons sound like a whole career.
CAREER = re.compile(r"^in (?:(?:his|her|their) career,? |(?:(?:[^\s,]+ ){0,3}[^\s,]+['’]s?|the|its|their|club|football) history, )|\s+(?:in|of|during|throughout|over|across) (?:his|her|their|the|a) (?:\w+ )?(?:career\b|spell(?=[.,]|$)|(?:spell|time) (?:at|with) the club\b)|\bcareer[- ](?=\w)|\s+ever\b(?![- ]since)", re.I)
# What claims more than the Covered seasons can show, and the records that don't: a club's results, and the verb.
OVERCLAIMS = re.compile(r"\b(?:records?|record-\w+|history|career|all[- ]time)\b", re.I)
TALLY = r"\{\d+\.\w+\}(?:[-–]\{\d+\.\w+\}){1,2}"
RESULTS_RECORD = re.compile(r"\bhead[- ]to[- ]head records?\b|(?:['’]s?|\b(?:its|their|his|her)) records? (?:against|vs?|versus)\b|\ban? (?:winning|losing|unbeaten) record\b|\b(?:best|better|worst|worse)(?: (?:home|away|league|defensive))? records?\b|\b(?:home|away) records?\b(?! for\b)"
                            rf"|{TALLY} records?\b|\brecords? of {TALLY}"
                            r"|\brecords? of (?:\{\d+\.\w+\}|\d+) (?:wins?|draws?|loss(?:es)?|defeats?|points?)\b|\b(?:to|not|never|didn['’]t) record\b", re.I)
IN_HISTORY = re.compile(rf"\bin (?:the )?({'|'.join(COMPETITIONS.values())})(?:['’]s?)? history\b", re.I)
# Words that make a number the name of a group of clubs, as in "big six". Any other word, as in "scored 20", may claim a total.
GROUP = r"(?:big|bottom|leading|promoted|relegated)"
GROUP_HYPHEN = re.compile(rf"\b({GROUP})-(?=\d)", re.I)
# With one of these in the sentence, the fan's number may be said of something else than the query asked for.
CHANGES_A_NUMBER = re.compile(r"n['’]t\b|\b(?:never|not?|nobody|none|nor|neither|without|every|each|per|averag\w*|nearly|almost|short|if|would|could|might|needs?|until|unless|instead|"
                              r"combined|between|together|than|more|less|fewer|least|most|twice|thrice|again)\b", re.I)
HAS_A_NUMBER = r"(?:scor(?:ed|es|ing)|has|have|had|with|got|netted|hit|played|made|took|won|provided|recorded|completed)"
# What may come before a total, and after it. Anything else, such as "against Blues", may make it another number.
WHOSE = r"^(?:yes\b,? )?(?:(?!\b(?:in|at|on|against|for|from|since|before|after|when|while|by|to|as|but|during|over)\b)[^\d.:;!?])*"
ALL_OF_IT = r"(?: (?:in|of|for|during|across|over|the|so far|_when|_season|league{}))*[.!]?$"
PLACEHOLDER = re.compile(r"\{(\d+)\.(\w+)\}")
# "one" that means "a", as in "by one player". After a verb, "only", "all" or "leads by" it may be a count, as in "won one match".
ONE = re.compile(rf"(?<!\bonly )(?<!\bjust )(?<!\ball )\b(?:(?:by|for|from|against|at|with) one (?:player|scorer|goalkeeper|man|club|team|side|opponent)|in one (?:(?:{'|'.join(COMPETITIONS.values())}) )?(?:match|game|season))\b(?!-| (?:ago|more|fewer|less|or)\b)", re.I)
AN_AMOUNT = re.compile(r"\b(?:most|fewest|highest|lowest|best|biggest|longest|record)\b", re.I)
FIVE_LEAGUES = re.compile(r"\b(?:across (?:the |all |all the )?|(in|of|from) the )five leagues\b", re.I)
# "Above the bottom three" is where someone didn't finish.
NOT_IN = re.compile(r"\b(?:outside|above|below|into|clear)\b", re.I)
REPEATABLE = re.compile(rf"\b{GROUP} \d+\b(?! (?:times|seasons|years|points)\b)|" r"\b(?:top|last|first|at least|more than|minimum) \w+\b|\b\w+ or more\b|\bsince (?:\d+ )?[a-z]+ 20\d\d\b(?!/)|\b(?:20)?\d\d/\d\d\b|\b20\d\d\b|\b\d-\d\b", re.I)


def seasons_meant(conn, question, reply, named, current, covered, not_played):
    """The seasons a Computed Answer has to cover, and whether the fan or the AI said so. None for those code can't check: a range, a month or a date."""
    asked = rules.asked_seasons(question, current)
    if asked:
        return asked & set(covered) or None, True
    # "Since 2019/20" is every season there is.
    if rules.since_before_the_data(question, covered) or rules.without_since(question, covered) is not None:
        return set(covered), True
    if rules.part_of_seasons(question):
        return None, False
    if isinstance(reply.seasons, list) and reply.seasons:
        return set(reply.seasons) & set(covered) or None, True
    if rules.names_one_season(question):
        return None, False
    if reply.seasons == "every" or re.search(r"\bopponent\s*=", reply.sql, re.I) or for_a_club(conn, named, current, reply.sql):
        return set(covered), True
    if asked is None:
        return None, False
    every = not rules.says_when(question, current) and bool(not_played or sql_checks.ranks_a_record(reply.sql, covered))
    return rules.seasons_when_unnamed(covered, every), every


def not_held(conn, question, read=(), bare=False):
    """The reply to a question about seasons the app doesn't have, or None if it has at least one of them."""
    current = db.current_season(conn)
    covered = range(current - 4, current + 1)
    seasons = rules.seasons_not_held(question, covered, read, bare)
    return {"message": f"I don't have {season_names(seasons)}. My data covers {season_name(covered[0])} to {season_name(current)}.", "no_data": True} if seasons else None


def absent(conn, players, teams, current):
    """Each player and team where he has no Appearance for it this season, with the last season he had one, or None."""
    last = db.last_seasons_for(conn, list(players), list(teams))
    return {pair: last.get(pair) for pair in product(players, teams) if last.get(pair) != current}


def without_a_game(conn, players, current, competitions=None):
    """The names of those players who have no Appearance this season, in these competitions if the question is about some, and a sentence that says so.
    Then a sentence for when none of the players had one there in any Covered season, or None."""
    played = db.played_in(conn, [row["id"] for row in players], current - 4) if players else set()
    there = {(player, season) for player, season, competition in played if not competitions or competition in competitions}
    missing = [row for row in players if (row["id"], current) not in there]
    if not missing:
        return [], "", None
    place = competitions and ("the league" if set(competitions) == set(LEAGUES) else " or ".join(the(COMPETITIONS[c]) for c in COMPETITIONS if c in competitions))
    elsewhere = any((row["id"], current) == found[:2] for row in missing for found in played)
    text = lambda rows, where, when: f"{names_list([row['name'] for row in rows])} {'hasn' if len(rows) == 1 else 'haven'}'t played{where} {when}."
    never = text(players, f" in {place}", "in the last five seasons") if place and not there else None
    return [row["name"] for row in missing], text(missing, f" in {place}" if place and elsewhere else "", "this season"), never


def without_a_match(conn, teams, current, competitions=None):
    """The names of these teams if none of them has a match this season, and a sentence that says so.
    Then the button for the last season they were all in, in these competitions if the question is about some."""
    if not teams:
        return [], "", []
    played = db.clubs_played_in(conn, [row["id"] for row in teams], current - 4)
    if any(season == current for _, season, _ in played):
        return [], "", []
    found = [row["name"] for row in teams]
    seasons = set.intersection(*({season for team, season, competition in played if team == row["id"] and (not competitions or competition in competitions)} for row in teams))
    return found, f"{names_list(found)} haven't played in the competitions I cover this season.", [f"What about {season_name(max(seasons))}?"] if seasons else []


def not_played_reply(text, chips):
    """The reply to a question that none of its players or teams has a game for. The page shows the buttons of a Card also with a message."""
    return {"message": text, "card": {"say": text, "chips": chips}, "no_data": True}


def for_a_club(conn, named, current, sql):
    """Whether the question is about a player's games for a team it names, which covers every season. If he or another player it names is at that team now, the query has to say it is.
    A stat the data doesn't have for every season is this season's, unless he has left."""
    players, teams = ({row["id"]: row["name"] for row in named[kind].values()} for kind in ("players", "teams"))
    last = db.last_seasons_for(conn, list(players), list(teams))
    there_now = {team for (_, team), season in last.items() if season == current}
    held = rules.first_covered(sql) <= current - 4
    # "Ann for PSV or Cy for Ajax": every player and every team has its part.
    if held and len(players) > 1 and len(teams) > 1 and {player for player, _ in last} == set(players) and {team for _, team in last} == set(teams):
        return True
    return any(team not in there_now or (season != current or held) and sql_checks.counts_games_for(sql, {player, players[player]}, {team, teams[team]})
               for (player, team), season in last.items())


def club_not_played(conn, players, teams, current, only):
    """The reply to a question about this season and players of these teams, or None if one of the teams has a match in it. The button is for the last season one player was there.
    "only" is the limits on which matches count, as the database queries take them."""
    gone, text, _ = without_a_match(conn, teams, current)
    if not gone:
        return None
    there = len(players) == len(teams) == 1 and db.appearances(conn, players[0]["id"], {**only, "seasons": list(range(current - 4, current))}, 1, teams[0]["id"])
    return not_played_reply(text, [f"What about {season_name(there[0]['season'])}?"] if there else [])


def computed_answer(conn, question, client, run_sql, probe, read, rejected, refused):
    """Answers with a query the AI writes, unless the first call "refused" the question as not in the data. "rejected" gets each query a check turned down, with the check and its reason."""
    current = db.current_season(conn)
    context = {"current_season": current, **as_found(conn, read)}
    # Sent with every question, it made the AI leave this season out of "goals in the last 3 seasons".
    if rules.SEASON_RESULT.search(question):
        context["last_finished_season"] = current if rules.finished(current, current, today()) else current - 1
    context["found"] = {k: v for k, v in context["found"].items() if v}
    if not context["found"]:
        del context["found"]
    players = list(read.named["players"].values())
    only = None if read.excluded else read.only_competitions()
    anywhere = without_a_game(conn, players, current)
    there = without_a_game(conn, players, current, only) if only else anywhere
    subjects, button = players, [ALL_FIVE]
    if not players:
        if refused:
            return {"message": OUTSIDE_DATA}
        # "Former West Ham players" have games for other clubs.
        subjects = [] if rules.NO_LONGER_THERE.search(question) else list(read.named["teams"].values())
        gone, text, button = without_a_match(conn, subjects, current, only)
        anywhere = there = gone, text, None
    if there[0]:
        context["not_played_this_season"] = there[0]
    # "Arsenal's points this season without Saka" can still be answered.
    nobody = lambda missing: missing and len(missing) == len(subjects) and not rules.LEAVES_OUT.search(question)
    not_played, not_played_text, _ = anywhere
    clubs, called = list(read.named["teams"].values()), lambda rows: {v for row in rows for v in (row["id"], row["name"])}
    club_reply = players and club_not_played(conn, players, clubs, current, {"competitions": only and list(only), "at_home": None, "against": None})
    # If his club hasn't played either, the query shows which of the two the question is about.
    if nobody(not_played) and (refused or not club_reply) and rules.asked_seasons(question, current) == {current}:
        return not_played_reply(not_played_text, button)
    if refused:
        return {"message": OUTSIDE_DATA}
    sent = {"question": question, **context}
    covered = range(current - 4, current + 1)
    word = rules.everyday_word(question)
    found_nothing = 0  # How many queries passed every other check and found nothing.
    for effort in ("low", "medium"):
        reply = ask_ai(client, COMPUTE, json.dumps(sent), Computed, effort)
        if missing := not_held(conn, question, reply.seasons if isinstance(reply.seasons, list) else (), bare=bool(reply.sql.strip())):
            return missing
        if not reply.sql.strip():
            return {"message": OUTSIDE_DATA}
        # The competition may be of someone else's games, as in "goals against Champions League clubs", which the query shows.
        not_played, not_played_text, never = there if there[0] and only and sql_checks.keeps_player_to(reply.sql, only) else anywhere
        if nobody(not_played) and never:
            return not_played_reply(never, [])
        reject = lambda check, reason: rejected.append({"check": check, "reason": reason, "query": reply.sql})
        try:
            raw, tie = ties.find(conn, reply.sql, run_sql(reply.sql), reply.headline, probe)
        except psycopg.Error as e:
            check, problem = "query runs", f"The query failed: {str(e).splitlines()[0]}. Write one SELECT that reads only player_matches_ai and player_seasons_ai."
        else:
            message = played = None
            # A total gives one row, with 0 or nothing, also for a day without a match.
            if not any(v for r in raw for v in r.values() if not isinstance(v, str)):
                message, played = no_match_that_day(conn, sql_checks.one_date(reply.sql, probe), read.named)
                if message:
                    raw, tie = [], None
            rows = [{k: shown(v) for k, v in r.items()} for r in raw]
            seasons = seasons_in(reply, rows)
            meant, named = seasons_meant(conn, question, reply, read.named, current, covered, not_played)
            if club_reply and meant == {current} and sql_checks.counts_games_for(reply.sql, called(players), called(clubs)):
                return club_reply
            if nobody(not_played) and meant == {current}:
                return not_played_reply(not_played_text, button)
            problem, note, check = check_computed(reply, rows, seasons, covered), None, "rows"
            if not problem or problem == NO_ROWS:
                (problem, note), check = sql_checks.check_query(reply.sql, raw, question, probe), "query"
            # A query for the wrong seasons or names often finds nothing, so all are told.
            told = [("season", sql_checks.season_problem(reply.sql, seasons, question, meant, named, current, covered)),
                    ("everything used", " ".join(sql_checks.unused(reply.sql, raw, read, question))), (check, problem)]
            check, problem = (" and ".join(c for c, p in told if p), " ".join(p for _, p in told if p))
            if not problem and word and not sql_checks.reads_stat(reply.sql, word[1]):
                check, problem = "everyday word", f'"{word[0]}" means {word[1]}. Answer with {word[1]}.'
            if not rows:
                if not problem:
                    if message:
                        return {"message": message, "no_data": True}
                    found_nothing += not played
                check, problem = f"{check} and rows" if check else "rows", f"{problem} {NO_ROWS}".strip()
            if not problem:
                rows = [{k: quoted(v) if k == "season" or v is None else COMPETITIONS.get(v, v) if k == "competition" else v for k, v in r.items()} for r in rows]
                usable = {s for s in covered if s >= rules.first_covered(reply.sql) or s in seasons}
                untrue = lambda headline: headline_fault(headline, rows, question, seasons, usable, current, tie, reply.sql, only)
                wrong = lambda headline: untrue(headline) or overclaims(headline)
                # These need the database, and a slow rewrite may leave no time for it.
                first = max(covered[0], sql_checks.first_season(reply.sql))
                seen = sql_checks.seasons_read(reply.sql, covered)
                taken = seen and sql_checks.seasons_by_date(reply.sql, probe)
                counted = {s for s in (seen if taken is None else taken) or seasons if s >= first}
                one_match = sql_checks.about_one_match(reply.sql, probe)
                adds_up = not read.names_competitions() and sql_checks.counts_both_kinds(reply.sql) and not one_match
                all_time = rules.ALL_TIME.search(question)
                # Who scored in his club's last match doesn't depend on where the data starts.
                since_first = counted == set(covered) and meant in (None, counted) and not rules.names_them_all(question, covered) and bool(all_time or not one_match)
                season = one_season(reply.sql, seasons)
                # Code says itself where the data starts, so the AI's own words for it need no check.
                tidy = lambda headline: tidy_headline(without_seasons(headline, covered[0], current) if since_first else headline, season, current)
                reply.headline = tidy(reply.headline)
                if tie and tie.listed and not wrong(reply.headline) and tie.names_all(filled(reply.headline, rows)):
                    tie = None
                elif tie and tie.many:
                    reply.headline = tie.sentence(reply.headline, lambda text: not wrong(text), lambda text: without_tied(text, tie) != text)
                elif wrong(reply.headline):
                    try:
                        rewritten = tidy(repaired_headline(client, question, seasons, rows))
                    except Exception:  # Out of time, or the AI refused the call.
                        if untrue(reply.headline):
                            raise
                        rewritten = ""
                    if wrong(rewritten):
                        # A right answer is never lost over the word "record".
                        right = [h for h in (reply.headline, rewritten) if not untrue(h)]
                        if not right:
                            reject("headline", f"Wrong for the rows: {rewritten}")
                            break
                        rewritten = right[0]
                    reply.headline = rewritten
                headline = sentence = filled(reply.headline, rows)
                if tie and (more := tie.more(reply.headline, sentence)):
                    headline = f"{sentence.rstrip('.')}. {more}"
                if since_first:
                    headline = since(headline, covered[0])
                rows = [{k: v for k, v in r.items() if k != "player_id" or "player" not in r} for r in rows]
                result = {"headline": headline, "proof": sql_checks.trimmed(rows) if note else rows, "answer_type": "computed", "read_as": sql_read_as(reply.sql), "sql": reply.sql}
                result["card"] = computed_card(reply.headline, headline, rows)
                if since_first:
                    if all_time:
                        result["card"]["line"] = NO_EARLIER
                elif counted and (line := seasons_line(sentence, counted, covered)):
                    result["card"]["line"] = line
                if not_played and meant == set(covered) and not rules.names_them_all(question, covered):
                    add_to_line(result["card"], not_played_text)
                if adds_up:
                    add_competitions(result["card"])
                if note:
                    result["cutoff_note"] = note
                every_season = meant == set(covered) and not rules.asked_seasons(question, current) and seen
                result["assumptions"] = computed_assumptions(reply.sql, question, () if every_season else seasons, current, note)
                coverage = rules.coverage_note(reply.sql, question, seasons, covered, since_first and all_time)
                if every_season:
                    result["assumptions"].insert(0, f"Seasons: {season_name(first)} to {season_name(current)}" if first < current else f"Season: {season_name(current)}")
                    if first > covered[0]:
                        coverage = rules.stats_note(rules.limited_stats(reply.sql), first, {first})
                if coverage:
                    result["coverage_note"] = coverage
                return result
        reject(check, problem)
        sent = {"question": question, **context, "previous_sql": reply.sql, "problem": problem}
    if found_nothing == 2:
        return {"message": nothing_found(reply.sql, covered), "no_data": True}
    return {"message": COULDNT_VERIFY, "answer_type": "computed"}


def nothing_found(sql, covered):
    """Says that nothing was found, with the seasons the query looked in, or those of the data if that can't be told."""
    whole, seen = f"{season_name(covered[0])} to {season_name(covered[-1])}", sql_checks.seasons_read(sql, covered)
    if not seen:
        return f"{NOTHING_FOUND}. It covers {whole}."
    seen = sorted(s for s in seen if s >= sql_checks.first_season(sql))
    return f"{NOTHING_FOUND} for {whole if seen == list(covered) else names_list([season_name(s) for s in seen])}."


def no_match_that_day(conn, day, named):
    """What to say if the club or player of the question had no match on this day, or the two clubs didn't meet, and whether there was one."""
    if not day:
        return None, False
    synced = db.data_as_of(conn)
    last_day = synced and synced.astimezone(timezone.utc).date()
    if last_day and day > last_day:
        return f"I have no matches as late as {full_date(day)} yet. My data goes up to {full_date(last_day)}.", False
    teams, players = list(named["teams"].values()), list(named["players"].values())
    if not teams and not players or len(teams) > 2 or len(players) > 1:
        return None, False
    around = db.matches_around(conn, day, [t["id"] for t in teams], players[0]["id"] if players else None)
    if 0 in around:
        return None, True
    clubs = " and ".join(t["name"] for t in teams)
    if players:
        whose = f"{players[0]['name']} match{f' involving {clubs}' if teams else ''}"
    else:
        whose = f"match between {clubs}" if len(teams) == 2 else f"{clubs} match"
    on = lambda r: f"on {full_date(r['day']) if r['day'].year != day.year else full_date(r['day']).rsplit(' ', 1)[0]}"
    if len(teams) == 1 and not players:
        nearest = " and ".join(f"{result_for(teams[0]['id'], around[side])} {on(around[side])}" for side in (-1, 1) if side in around)
        nearest = nearest and f"They {nearest}. "
    else:
        said = [f"{words} was {r['home']} {r['home_score']}-{r['away_score']} {r['away']} {on(r)}"
                for side, words in ((-1, "the last one before that"), (1, "the next" if -1 in around else "the next one")) if (r := around.get(side))]
        nearest = f"T{', and '.join(said)[1:]}. " if said else ""
    # The day the data was last brought up to date may still have matches to come.
    return f"I have no {whose} on {full_date(day)}{' yet' if day == last_day else ''}. {nearest}Domestic cups aren't in my data.", False


def full_date(day):
    return f"{day.day} {day:%B %Y}"


def result_for(team_id, r):
    """A club's result as the end of a sentence about it, such as "won 4-0 at Leeds United"."""
    home = r["home_team_id"] == team_id
    ours, theirs = (r["home_score"], r["away_score"]) if home else (r["away_score"], r["home_score"])
    score, opponent = f"{max(ours, theirs)}-{min(ours, theirs)}", r["away"] if home else r["home"]
    if ours > theirs:
        return f"beat {opponent} {score}" if home else f"won {score} at {opponent}"
    return f"lost {score} {'to' if home else 'at'} {opponent}" if ours < theirs else f"drew {score} {'with' if home else 'at'} {opponent}"


def computed_assumptions(sql, question, seasons, current, note):
    word = rules.everyday_word(question)
    return [label for label in (
        rules.asked_seasons(question, current) == set() and seasons and f"Season: {season_names(seasons)}",
        not re.search(r"\bcompetition\b", sql, re.I) and "All competitions",
        word and rules.word_label(word),
        note and note.split(". ")[0].rstrip("."),
    ) if label]


def quoted(value):
    if value is None:
        return "n/a"
    return season_name(value) if isinstance(value, int) else value


def shown(value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float, Decimal)):
        return number(float(value)) if math.isfinite(value) else None
    return value if value is None else str(value)


def seasons_in(reply, rows):
    found = {str(r.get("season")) for r in rows} | set(re.findall(r"\bseason\s*=\s*(\d{4})\b(?!\s*[-+])", reply.sql, re.I))
    return {int(s) for s in found if s.isdigit()}


# "1 goals", as the AI writes the word before it knows the number. "Ligue 1 goals" stays.
ONE_OF_MANY = re.compile(r"(?<![\d.,/–-])(?<!Ligue )\b1 ((?:own |league |yellow |red )?(?:goal|assist|win|draw|game|club|title|point|card|season|defeat|match(?=es)|loss(?=es)))e?s\b")


def filled(headline, rows):
    return ONE_OF_MANY.sub(r"1 \1", PLACEHOLDER.sub(lambda m: str(rows[int(m[1]) - 1][m[2]]), headline))


def one_season(sql, seasons):
    """The season the rows cover, or None unless every season filter in the query names the same one."""
    others = sql_checks.OTHER_SEASONS.search(sql)
    return next(iter(seasons)) if len(seasons) == 1 and not others else None


def tidy_headline(headline, season, current):
    """Fixes what code can without the AI: badly written placeholders, and season words the rows contradict."""
    if "{0." in headline:
        headline = PLACEHOLDER.sub(lambda m: f"{{{int(m[1]) + 1}.{m[2]}}}", headline)
    headline = re.sub(r"\{row\.(\w+)\}", r"{1.\1}", headline)
    headline = IN_HISTORY.sub(lambda m: f"in {the(m[1])}", re.sub(r"\bin the history of\b", "in", headline, flags=re.I))
    headline = re.sub(r"\s+in (?:(?:its|their|the|club|football)(?:['’]s)? )*history\b|\s+of all[- ]time\b|\ball[- ]time (?=\w)", "", CAREER.sub("", headline), flags=re.I)
    headline = headline[:1].upper() + headline[1:]
    if season is None:
        return headline

    def named(m):
        before, words, owner = m.groups()
        if rules.meant_season(words, current) == season:
            return m[0]
        text = f"{before or ('' if owner else 'in ')}{season_name(season)}{owner or ''}"
        return text[0].upper() + text[1:] if m.start() == 0 else text
    return re.sub(rf"(\b(?:in|of|during|for|from|since) )?{rules.SEASON_WORDS.pattern}('s)?", named, headline, flags=re.I)


def repaired_headline(client, question, seasons, rows):
    sent = {"question": question, "seasons": [season_name(s) for s in sorted(seasons)],
            "rows": rows[:REPAIR_ROWS]}
    try:
        return ask_ai(client, FIX, json.dumps(sent, ensure_ascii=False), Headline, think=False).headline
    except (runware.APIError, ValueError):
        return ""


def without_tied(text, tie):
    """The text without how many are tied, where it says what code counts."""
    def counted(m):
        return m[2] if tie.counted(int(in_digits(m[1])), m[2].lower()) else m[0]
    return re.sub(rf"(?<![\w.{{-])({NUMBER})[- ](?:(?:different|separate) )?([a-z][a-z-]*)", counted, text, flags=re.I)


def without_other_uses(text, rows):
    """The text without the number words that aren't results: one player, the five leagues, and the top or bottom as many as there are rows."""
    def introduces(m):
        """Whether a phrase comes before the first value of its sentence, so it says what is listed and not what someone did."""
        before, after = re.split(r"[.!?] ", m.string[:m.start()])[-1], re.split(r"[.!?] ", m.string[m.end():])[0]
        return not PLACEHOLDER.search(before) and bool(PLACEHOLDER.search(after)) and not NOT_IN.search(before)

    def an(m):
        before = text[:m.start()]
        # "9 goals in one match", but not "9 goals and has played in one match".
        counted = any(re.fullmatch(rf"{UNIT.pattern} ", before[value.end():]) for value in PLACEHOLDER.finditer(before))
        return re.sub(r"\bone\b", "a", m[0], flags=re.I) if counted or AN_AMOUNT.search(before) else m[0]

    def group(m):
        listed = introduces(m) or re.search(r"\b(?:are|were) the $", m.string[:m.start()], re.I)
        return "" if listed and numbers_in(m[1]) == {str(len(rows))} else m[0]
    # "Bottom three times" is how often.
    ranked = rf"\b(?:top|bottom)[- ]({NUMBER})\b(?!-| (?:times|seasons|years|points)\b)"
    text = FIVE_LEAGUES.sub(lambda m: m[0] if m[1] and not introduces(m) else "", ONE.sub(an, text))
    return re.sub(ranked, group, text, flags=re.I)


def numbers_asked_for(headline, question, sql, rows, usable, named, only):
    """Patterns for the fan's own number where the query proves it: one game's or one season's number if the sentence says so right there,
    and a total if it is of the seasons and competitions the answer names. "named" is the seasons in the sentence, "only" the competitions in the question."""
    asked = numbers_in(question)
    if not asked or not rows or CHANGES_A_NUMBER.search(headline):
        return []
    said = {code for code, name in COMPETITIONS.items() if name.lower() in headline.lower()} or (set(LEAGUES) if re.search(r"\bleague\b", headline, re.I) else None)
    found = []
    for kept in sql_checks.numbers_kept(sql, rows, usable):
        if kept.number not in asked or said and not kept.competitions <= said:
            continue
        goals = kept.stat == "goals" or kept.stat in sql_checks.TEAM_GOALS
        unit = "goals?" if goals else {"games": "(?:games?|match(?:es)?)", "apps": "(?:games?|match(?:es)?|appearances?)"}.get(kept.stat) or re.sub(r"s\b", "s?", rules.stat_unit(kept.stat, 2))
        number = rf"\b{HAS_A_NUMBER} {kept.number} {unit}\b"
        if goals:
            number = rf"\b(?:{HAS_A_NUMBER} {kept.number} (?:league )?goals?|scor\w+ {kept.number})\b"
        if kept.stat == "goals_against":
            number = rf"\b(?:conced\w+|let in|shipped) {kept.number}(?: goals?)?\b"
        one_game = kept.by == {"match_id"}
        if one_game or kept.competitions == (said or only or set(COMPETITIONS)) and (len(kept.competitions) == 1 or "competition" not in kept.by):
            if kept.by - {"competition"}:
                one, its = ("(?:game|match)", "_opponent") if one_game else ("season", "_season")
                found += [rf"{number} in (?:an?|1)(?: single)?(?: (?:league|home|away))? {one}\b", rf"(?<!\bin )(?<!\bplayed )_ {one}(?:e?s)? with {kept.number} {unit}\b"]
                # "9 goals against Blues" is one game's only if that is what the fan asked about.
                if not one_game or re.search(rf"\b{kept.number}\b[^?.,]* in (?:an?|1)\b[^?.,]*\b{one}\b", in_digits(question), re.I):
                    found.append(rf"{number} {'against' if one_game else 'in'} {its}\b(?!,? (?:and|or|&|_ |{its}|in _ |across|over))")
            if not one_game and (named <= kept.seasons if len(kept.seasons) == 1 else not named and "season" not in kept.by):
                more = (r"|all competitions" if len(kept.competitions) == len(COMPETITIONS) else "") + (r"|(?:last|past) 5 seasons" if len(kept.seasons) == 5 else "")
                found.append(WHOSE + number + ALL_OF_IT.format(more))
    return found


def typed_numbers(headline, question, covered, seasons=(), asked_for=()):
    text = re.sub(rf"\bper[- ]90\b|\b(?:top|big)[- ](?:5|five)\b|\bone of\b|{'|'.join(COMPETITIONS.values())}", "", PLACEHOLDER.sub(lambda m: f"_{m[2]}" if m[2] in ("opponent", "season") else "_", headline), flags=re.I)
    text = rules.SEASON_WORDS.sub("_when", text)
    for season in seasons:
        text = re.sub(rf"\b{season_name(season)}\b", "_when", text)
    text, question = (" ".join(GROUP_HYPHEN.sub(r"\1 ", in_digits(t)).split()) for t in (text, question))
    for pattern in asked_for:
        text = re.sub(pattern, "", text, flags=re.I)
    asked = numbers_in(" ".join(m[0] for m in THRESHOLD.finditer(question)))
    text = THRESHOLD.sub(lambda m: "" if numbers_in(m[0]) <= asked else m[0], text)
    for phrase in REPEATABLE.findall(question):
        season = re.match(r"(?:20)?(\d\d)(?:/\d\d)?$", phrase)
        if not season or 2000 + int(season[1]) in covered:
            total = "(?! goals?\\b)" if re.match(GROUP, phrase, re.I) else ""
            text = re.sub(rf"(?<!\w){re.escape(phrase)}(?![\w/]){total}", "", text, flags=re.I)
            if season and "/" in phrase:
                text = re.sub(rf"\b20{season[1]}\b(?![/-])", "", text)
    return numbers_in(text)


def check_computed(reply, rows, seasons, covered):
    """What is wrong with the query. headline_fault holds the checks on the headline, which keep the rows."""
    if any(s not in covered for s in seasons):
        return f"The data covers the seasons {covered[0]} to {covered[-1]} only. Use a season in that range."
    first = rules.first_covered(reply.sql)
    if seasons and max(seasons) < first:
        limited = ", ".join(rules.limited_stats(reply.sql))
        return f"These columns have no values before season {first}: {limited}. If the question asks for them, answer for season {first} instead. If not, leave them out."
    if not rows:
        return NO_ROWS
    empty = [c for c in rows[0] if sum(r[c] is None for r in rows) * 2 > len(rows)]
    if empty:
        return f"These columns are mostly null, as the stat was not recorded: {', '.join(empty)}. Answer from columns that have values, or leave out rows where they are null."
    return None


def overclaims(headline):
    """Whether a sentence speaks of a record or of history, which five seasons can't show. "A record of 5 wins" is no such record."""
    return bool(OVERCLAIMS.search(RESULTS_RECORD.sub("", headline)))


def headline_fault(headline, rows, question, seasons, usable, current, tie, sql, only):
    """Whether the headline is wrong for rows that are right."""
    named = {rules.meant_season(w, current) for w in rules.SEASON_WORDS.findall(headline)}
    return (
        not headline.strip()
        or bool(named - usable or seasons and named - seasons)
        or typed_numbers(without_other_uses(without_tied(headline, tie) if tie else headline, rows), question, usable, seasons, numbers_asked_for(headline, question, sql, rows, usable, named, only))
        or any(not 0 < int(m[1]) <= len(rows) or m[2] not in rows[0] for m in PLACEHOLDER.finditer(headline))
        or re.search(r"[{}]", filled(headline, rows))
        or len(rows) > 1 and re.search(r"\bthe only\b", headline, re.I)
        or tie and tie.leaves_out(filled(headline, rows))
    )


def sql_read_as(query):
    flat = " ".join(query.split()).rstrip(";")
    found = re.search(r"\bfrom\b", flat, re.I)
    return flat[found.start():] if found else flat


def example_requests():
    blank = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}
    return [
        ("Erling Haaland's goals in his last 5 games", {**blank, "query": "player_recent_form", "player": "Erling Haaland", "stat": "goals", "games": 5}),
        ("How has Arsenal performed in their last 5 games?", {**blank, "query": "team_recent_form", "team": "Arsenal", "games": 5}),
        ("Top 5 scorers in the Premier League", {**blank, "query": "top_players", "stat": "goals", "competition": "eng.1", "limit": 5}),
        ("Show me the Premier League table", {**blank, "query": "competition_table", "competition": "eng.1"}),
    ]


def with_names(conn, request):
    """Fills in the players and teams of a question the owner wrote, or gives nothing if one is not in the data."""
    request._named = {slot: names.of(conn, kind_of(request, slot), name) for slot in NAMES if (name := getattr(request, slot))}
    return request if all(request._named.values()) else None


def compute_examples(conn):
    synced = db.data_as_of(conn)
    examples = []
    for question, fields in example_requests():
        request = with_names(conn, Request(**fields))
        result = request and build_answer(conn, request, question)
        if not result or "message" in result:
            continue
        result["names"] = names_shown(conn, result, None)
        result["request"] = fields
        result["source"] = "ESPN"
        result["data_as_of"] = synced and synced.astimezone(timezone.utc).isoformat()
        examples.append((question, result))
    db.save_examples(conn, examples)


def today():
    return date.today()


def ai_client():
    """The AI library, for the tools the owner runs. The site uses runware.Client, as loading the library takes seconds."""
    import anthropic
    return anthropic.Anthropic(auth_token=os.environ["RUNWARE_API_KEY"], base_url=runware.URL, max_retries=0)


def season_label(season, current):
    label = season_name(season)
    return f"{label} (finished)" if rules.finished(season, current, today()) else label


def ask_ai(client, system, content, schema, effort="low", think=True):
    response = client.messages.create(
        **({} if think else {"thinking": {"type": "disabled"}}),
        model=MODEL,
        max_tokens=4000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": content}],
        output_config={
            "effort": effort,
            "format": {"type": "json_schema", "schema": schema.model_json_schema()},
        },
    )
    text = next(b.text for b in response.content if b.type == "text")
    return schema.model_validate_json(text)


def in_full(client, question, earlier):
    """The question as one that stands on its own. The one typed comes back if only marks or capitals differ."""
    sent = {"earlier": earlier, "latest": question}
    text = ask_ai(client, REWRITE, json.dumps(sent, ensure_ascii=False), Rewritten).question.strip()
    words = lambda t: re.findall(r"\w+", t.casefold())
    return question if words(text) == words(question) else text


def as_found(conn, read):
    """What the AI is told about the players, teams and competitions in the question."""
    found = {"players": {n: [names.label(conn, row)] for n, row in read.named["players"].items()}, "teams": {n: [n] for n in read.named["teams"]}, "competitions": read.competitions}
    return {"found": found, **({"unknown": read.unknown} if read.unknown else {})}


def interpret(conn, question, client=None, read=None):
    client = client or ai_client()
    read = read or names.read(conn, question, shown=question)
    return ask_ai(client, PICK, json.dumps({"question": question, **as_found(conn, read)}), Request)


def settle(conn, request, read, question):
    """Puts the players and teams that were picked in the request's blanks. For a name nobody picked it returns the Candidates or a message, never a guess."""
    asked = []
    for slot in [s for s in NAMES if s in library.blanks(request.query)]:
        if name := getattr(request, slot):
            row, problem = settled_name(conn, read, kind_of(request, slot), name, question)
            if "message" in problem:
                return problem
            if problem:
                asked.append(problem)
            else:
                request._named[slot] = row
                setattr(request, slot, row["name"])
    return who_was_meant(asked) if asked else None


def settled_name(conn, read, kind, name, question):
    """The picked player or team the AI means by a name, or what to show instead."""
    words = set(names.word_list(name.split(" (")[0]))
    meant = [row for row in read.named[kind].values() if words == set(row["words"])] or [row for row in read.named[kind].values() if words <= set(row["words"])]
    if len(meant) == 1:
        return meant[0], {}
    if unknown := read.like_nobody(name):
        return None, {"message": nobody(unknown)}
    if ask := names.unsettled(conn, question, read, name, [kind]):
        return None, ask if ask["options"] else {"message": nobody(name)}
    return None, {"message": COULDNT_VERIFY}


def unpicked_in_sql(conn, sql, read, question):
    """What to show instead of a Computed Answer whose query uses a name that nobody picked, or one that also fits somebody else."""
    asked = []
    for name in dict.fromkeys(n.replace("''", "'") for n in re.findall(r"'((?:[^']|'')*)'", sql)):
        words = set(names.word_list(name))
        if not words:
            continue
        if meant := [row for rows in read.named.values() for row in rows.values() if words <= set(row["words"])]:
            if any(f"'{row['id']}'" in sql or not names.others(conn, name, row) for row in meant):
                continue
            return {"message": COULDNT_VERIFY, "answer_type": "computed"}
        if unknown := read.like_nobody(name):
            return {"message": nobody(unknown)}
        if ask := names.unsettled(conn, question, read, name):
            asked += [ask] if ask["options"] else []
        elif names.only_players(conn, name):
            return {"message": COULDNT_VERIFY, "answer_type": "computed"}
    return who_was_meant(asked) if asked else None


def who_was_meant(asked):
    asked = sorted(asked, key=lambda group: group["at"])
    return {"message": f"Who did you mean by “{asked[0]['written']}”?", "candidates": asked}


def nobody(name):
    return f"{NOBODY} “{name}”. My data only covers {COVERS}."


def names_shown(conn, answer, read):
    """The id of each player and team the app itself names in an Answer, so its buttons and the next Follow-up need no new pick."""
    card = answer.get("card") or {}
    picked = {row["name"]: row["id"] for rows in read.named.values() for row in rows.values()} if read else {}
    text = " ; ".join([answer.get("headline", ""), *card.get("chips", []), *answer.get("rephrasings", [])])
    shown = names.read(conn, text, shown=text).named
    return {**{row["name"]: row["id"] for rows in shown.values() for row in rows.values()}, **picked, **answer.get("names", {})}


def kind_of(request, slot):
    return "players" if slot == "player" or slot == "opponent" and library.takes_a_player(request.query) else "teams"


AGAINST_A_GROUP = re.compile(r"\b(?:against|vs?|versus) (?:the )?(?:top|bottom|big) \w+", re.I)
# "Last 3 meetings", but not "last 3 seasons".
LAST_N = re.compile(r"\b(?:last|past|latest|previous|most recent) (\d+)\b(?!/| (?:[\w-]+ ){0,2}(?:seasons?|years?|months?|weeks?|days?)\b)", re.I)
# "Their 5 most recent games", but not "2024/25 games".
N_GAMES = re.compile(r"(?<![\d/-])\d+ (?:[\w-]+ ){0,2}(?:games?|match(?:es)?)\b", re.I)
LAST_WIN = re.compile(r"\blast (?:win|won|time)\b|^\W*when\b", re.I)
HAT_TRICK = re.compile(r"\bhat[- ]?tricks?\b", re.I)


def fill_left_out(request, read, question):
    """The request with the competition, "league", home or away the question names in a blank the AI left empty, where that has only one meaning.
    A League it names also takes the place of "league". Points count League matches only, so with them an empty competition is "league".
    A "league" the AI wrote is taken out if nothing in the question asks for it. "Record and points" is the record with its points."""
    if request.query == "team_season_record" and rules.RECORD_AND_POINTS.search(question):
        request = request.model_copy(update={"stat": "points"})
    blanks, only, venue = library.blanks(request.query), read.only_competitions(), rules.venue(question)
    leaves_out = rules.LEAVES_OUT.search(question)
    if request.competition == "league" and request.stat != "points" and not only and not read.maybe_league and not (leaves_out and (read.excluded or read.competitions)):
        request = request.model_copy(update={"competition": None})
    if leaves_out:
        return request
    filled = {}
    if request.stat == "points" and not request.competition:
        filled["competition"] = "league"
    if only and "competition" in blanks and not request.competition:
        if len(only) == 1:
            filled["competition"] = next(iter(only))
        elif only == set(LEAGUES) and not read.competitions and "competition" not in library.DEFINITIONS[request.query].needed:
            filled["competition"] = "league"
    elif only and "competition" in blanks and request.competition == "league" and len(only) == 1 and only < set(LEAGUES):
        filled["competition"] = next(iter(only))
    # In a match between two teams, "at home" may be either one's home.
    if venue and "venue" in blanks and not request.venue and request.query != "head_to_head":
        filled["venue"] = venue
    return request.model_copy(update=filled)


def read_since(conn, request, question):
    """The request for every season and the question without its "since 2022/23", if that is all the seasons there are. Else both as they are."""
    current = db.current_season(conn)
    rest = rules.without_since(question, range(current - 4, current + 1))
    if request.query == "none" or rest is None:
        return request, question
    # "His best season since 2022/23" isn't a total, so there the AI has to have read it as every season itself.
    if rules.asked_seasons(rest, current) is None and request.season != "every" and not library.DEFINITIONS[request.query].every_season:
        return request, question
    return request.model_copy(update={"season": "every"}), rest


def in_title_seasons(conn, request, question):
    """The question with a year in it as the season Titles reads it as, and the year of a Champions League final too if it gets a Computed Answer. Any other question stays as it is."""
    final = request.query == "none" and rules.EUROPEAN_FINAL.search(question)
    if request.query != "titles" and not final:
        return question
    return rules.with_title_season(question, final or request.competition == "uefa.champions", db.current_season(conn), today())


def as_table(conn, request, question):
    """The request, or the Competition table if it ranks by points in one whole League this season: that has the official points."""
    current = db.current_season(conn)
    asked = rules.asked_seasons(question, current)
    this_season = asked == {current} or not asked and request.season in (None, "this", current)
    if request.query == "team_ranking" and request.stat == "points" and request.competition in LEAGUES and not request.venue and this_season:
        return request.model_copy(update={"query": "competition_table", "stat": None, "limit": None})
    return request


def left_out(request, read, question, rows):
    """What the question names that a Verified query doesn't use. "rows" is its Proof."""
    used = {row["id"] for row in request._named.values()}
    # A ranking that isn't limited to a player, or to a team, is about them all.
    ranked = "players" if any("player" in r for r in rows) else "teams" if any("team" in r for r in rows) else None
    if ranked and not (ranked == "teams" and library.takes_a_player(request.query)) and all(kind_of(request, slot) != ranked for slot in request._named):
        used |= {row["id"] for row in read.named[ranked].values() if not names.named_after("against", row, question)}
    found = [row["name"] for _, row in read.unused(question, used)]
    only = read.only_competitions()
    counted = set(LEAGUES if request.competition == "league" else [request.competition] if request.competition else COMPETITIONS)
    table_of_none = "competition" in library.DEFINITIONS[request.query].needed and request.competition in (None, "league")  # The fan is asked for one.
    if read.excluded:
        if counted != set(COMPETITIONS) - read.excluded:
            found.append("a competition it leaves out")
    elif only and not table_of_none and not set(read.competitions.values()) <= counted <= only:
        found.append(" and ".join([*read.competitions, *(["league"] if read.league else [])]))
    venue = rules.venue(question)
    if venue and request.venue != (venue_of_team(request, question, venue) or request.venue or venue):
        found.append(venue)
    if library.takes_a_player(request.query) and re.search(r"\bagainst\b", question, re.I) and not (request.against or request.opponent or request.query == "favourite_opponents"):
        found.append("against")
    return found


def venue_of_team(request, question, venue):
    """Where the request's team has to play. In a match between two teams that is only clear if the question says it between them, as in "PSV home record against Ajax"."""
    if request.query != "head_to_head" or len(request._named) < 2:
        return venue
    text = " ".join(names.word_list(question))
    team, opponent = (" ".join(request._named[slot]["words"]) for slot in ("team", "opponent"))
    between = lambda first, second: re.search(rf"(?<!against )(?<!\bv )(?<!\bvs )\b{first}\b.*\b{venue}\b.*\b{second}\b", text)
    return venue if between(team, opponent) else {"home": "away", "away": "home"}[venue] if between(opponent, team) else None


def names_another_stat(request, question):
    """Whether the question names a recorded stat in full, and the request has another one. Goals, assists and minutes are left out, as they also say other things, such as "in the last 10 minutes"."""
    rest = rules.WITHOUT_OWN_GOALS.sub("", question)
    # A club's goals do count own goals.
    if (library.takes_a_player(request.query) or request.query in ("top_players", "rate_ranking")) and re.search(r"goal|scor", rest, re.I):
        question = rest
    named = rules.stats_named(question) - {"goals", "assists", "minutes"}
    return bool(named) and request.stat not in db.RATIOS and not any(c in (request.stat or "") for c in named)


def another_way(conn, request, question):
    """Whether the question needs a Computed Answer, whatever the AI picked."""
    word = rules.everyday_word(question)
    if word and (request.query == "none" or "stat" in library.blanks(request.query) and request.stat != word[1]):
        return True
    if request.query == "none" and not re.search(r"\b(?:will|should|could)\b", question, re.I):
        return bool(rules.stats_named(question))
    if request.query == "none":
        return False
    blanks = library.blanks(request.query)
    if "stat" in blanks and names_another_stat(request, question):
        return True
    if HAT_TRICK.search(question) and (request.query, request.at_least) != ("big_games", 3):
        return True
    if not library.fits(request, question) or request.stat == "points" and N_GAMES.search(in_digits(question)):
        return True
    # A condition the query has no blank for would be dropped without a word.
    if any(getattr(request, blank) not in (None, "this") for blank in (*NAMES, "season", "venue", "at_least") if blank not in blanks):
        return True
    if rules.part_of_seasons(question) or AGAINST_A_GROUP.search(question) or request.against and all(map(names.is_ordinary, names.word_list(request.against))):
        return True
    current = db.current_season(conn)
    asked = rules.asked_seasons(question, current)
    # Nothing but a Covered season may reach a Verified query.
    if (asked or {s for s in [request.season] if isinstance(s, int)}) - set(range(current - 4, current + 1)):
        return True
    # A season the AI missed must not be answered as another one.
    if not asked and request.season in (None, "this", "every") and rules.names_one_season(question):
        return True
    if "season" not in blanks:
        return bool((asked or {current}) - {current})
    if library.DEFINITIONS[request.query].every_season:
        return bool(asked)
    if not asked and rules.MANY_SEASONS.search(question) and (request.season == "this" or request.season is None and request.query != "titles" and "games" not in blanks and not request.against):
        return True
    return len(asked or ()) > 1


def verified_assumptions(request, question, season):
    blanks = library.blanks(request.query)
    numbers = numbers_in(question)
    default_stat = request.stat == library.default(request.query, "stat", "goals") and not re.search(r"goal|scor|assist|g\+a|\bw[io]n", question, re.I)
    word = rules.everyday_word(question)
    return [label for label in (
        "games" not in blanks and not rules.asked_seasons(question, 0) and f"Season{'s' if len(request._seasons or ()) > 1 else ''}: {season}",
        "competition" in blanks and "games" not in blanks and not request.competition and "All competitions",
        "games" in blanks and request.games == 5 and "5" not in numbers and f"Last 5 {'games' if library.takes_a_player(request.query) else 'matches'}",
        "limit" in blanks and request.limit == library.default(request.query, "limit", 10) and str(request.limit) not in numbers and f"Top {request.limit}",
        "stat" in blanks and default_stat and f"Stat: {rules.stat_name(request.stat)}",
        word and word[1] == request.stat and rules.word_label(word),
    ) if label]


def up_to_50(n):
    return min(max(n, 1), 50)


def build_answer(conn, request, question="", read=None):
    games = request.games or library.default(request.query, "games", 5)
    request = request.model_copy(update={
        "games": games and up_to_50(games),
        "limit": up_to_50(request.limit or library.default(request.query, "limit", 10)),
        "stat": request.stat or library.default(request.query, "stat"),
        "competition": request.competition or library.default(request.query, "competition"),
    })
    current = db.current_season(conn)
    players = [row for slot, row in request._named.items() if kind_of(request, slot) == "players"]
    not_played, not_played_text, never = without_a_game(conn, players, current, request.only()["competitions"])
    if never:
        return not_played_reply(never, [])
    subjects, button = players, [ALL_FIVE]
    if not players:
        subjects = list(request._named.values())
        not_played, not_played_text, button = without_a_match(conn, subjects, current, request.only()["competitions"])
    note = None
    if "season" in library.blanks(request.query):
        note = fill_seasons(conn, request, question, current, not_played)
    # The last 5 games have no season blank, and would come from earlier seasons.
    asked_now = request._seasons == [current] or not request._seasons and (rules.asked_seasons(question, current) == {current} or request.season == "this")
    if asked_now and players and request.team:
        if reply := club_not_played(conn, players, [request._named["team"]], current, request.only()):
            return reply if has_earlier_seasons(request, current) else not_played_reply(reply["message"], [])
    if asked_now and not_played and len(not_played) == len(subjects):
        return not_played_reply(not_played_text, button if has_earlier_seasons(request, current) else [])
    request._scope, request._today = scope(request, current), today()
    if request.query == "none":
        result = {"message": OPINION, "rephrasings": request.rephrasings[:2]}
    else:
        found = library.answer(conn, request, question)
        # "season" takes the place of "seasons", so the reply's keys keep their order.
        result = dict(("season", season_range(v, current)) if k == "seasons" else (k, v) for k, v in found.items())
    if "headline" in result:
        result["answer_type"] = "verified"
        result["read_as"] = read_as(request)
        result["assumptions"] = verified_assumptions(request, question, result.get("season"))
        result["summary"] = checked_summary(result.pop("summary"), result["proof"], [row["name"] for row in request._named.values()])
        result["card"] = result.pop("card")  # Moved to the end, as the keys of every Answer come in the same order.
        if request._all_time:
            start_with_first(result["card"], current)
        # A query without a season, such as the last 5 games, has it only in its rows. "Only 3 in the last five seasons" already says which.
        if not request._seasons and "last five seasons" not in (result["card"].get("line") or ""):
            add_to_line(result["card"], seasons_line("", set(found["seasons"]), range(current - 4, current + 1)))
        # A club's last matches have no seasons here, and "last" would read as saying when, as "season by season" would.
        if not_played and (len(request._seasons or ()) > 1 and not rules.says_when(question, current)
                           or not players and (not request._seasons or library.DEFINITIONS[request.query].every_season)):
            add_to_line(result["card"], not_played_text)
        if not request.competition and request.games != 1 and not (read and read.names_competitions()):
            add_competitions(result["card"])
        # In a comparison the other player may have played this season.
        this_season = not_played and request._seasons == [current]
        if this_season:
            result["coverage_note"] = not_played_text
        if request._left_club or not_played:
            result["card"]["chips"] = [c for c in result["card"]["chips"] if "this season" not in c]
            switch = ALL_FIVE if this_season else None
        else:
            switch = other_seasons(request, question, current)
        if switch:
            result["card"]["chips"] = with_switch(result["card"]["chips"], switch)
        if note:
            result["coverage_note"] = " ".join(n for n in (result.get("coverage_note"), note) if n)
    return result


def start_with_first(card, current):
    """Says in the first sentence of a Verified Answer's Card where the data starts, and then that there is nothing earlier."""
    say = card["say"] if " matches. " in card["say"] else card["say"].replace(": ", " is ", 1)  # "The biggest win is", unless "4 matches. The three most recent are" follows.
    card["say"] = since(without_seasons(say, current - 4, current), current - 4)
    card["line"] = f"{NO_EARLIER} {(card.get('line') or '').removeprefix(f'{FIVE_SEASONS}.')}".strip()


def has_earlier_seasons(request, current):
    """Whether the data has the request's stat for a season before this one."""
    return rules.COVERAGE.get(request.stat, 0) < current


def other_seasons(request, question, current):
    """The button that asks for the other choice of seasons, or None if the fan named one or there is no other."""
    if not request._seasons or library.DEFINITIONS[request.query].every_season or not has_earlier_seasons(request, current) or rules.says_when(question, current):
        return None
    return ALL_FIVE if request._seasons == [current] else THIS_SEASON if len(request._seasons) > 1 and current in request._seasons else None


def fill_seasons(conn, request, question, current, not_played):
    """Turns the season words into the seasons that count. The question's own words win over the AI's reading of them.
    Returns a Coverage note if the data has only part of what was asked."""
    covered = range(current - 4, current + 1)
    asked = rules.asked_seasons(question, current)
    season = next(iter(asked)) if asked else {"this": current, "last": current - 1, "before last": current - 2}.get(request.season, request.season)
    if request.query == "titles" and request.season == "last" and not asked and not rules.names_one_season(question):
        # "When did they last win it?" is about every season. Once this season is over, "the last final" is this season's.
        if request._named and LAST_WIN.search(question):
            season = "every"
        elif rules.finished(current, current, today()):
            season = current
    if request.team and request.player:
        request._left_club = bool(absent(conn, [request._named["player"]["id"]], [request._named["team"]["id"]], current))
        # For a club he has left, this season would be nothing.
        if season is None and (request._left_club or rules.COVERAGE.get(request.stat, 0) <= covered[0]):
            season = "every"
    if {"games", "season"} <= set(library.blanks(request.query)):
        if request.games is None and (last := LAST_N.search(in_digits(question))):
            request.games = up_to_50(int(last[1]))
        if season is None and (request.games is None or rules.NAMES_FIVE_SEASONS.search(question)):
            season = "every"
        # 5 is only the default, and a named season has all its meetings.
        if season is not None and request.games == 5 and "5" not in numbers_in(rules.NAMES_FIVE_SEASONS.sub("", question)):
            request.games = None
    elif library.DEFINITIONS[request.query].every_season:
        season = "every"
    elif season is None:
        request._seasons = sorted(rules.seasons_when_unnamed(covered, request.against or not_played or library.default(request.query, "season") == "every"))
    if season is not None:
        request._seasons = list(covered) if season == "every" else [season]
    seasons = set(request._seasons or covered)
    request._all_time = bool(request._seasons == list(covered) and rules.COVERAGE.get(request.stat, 0) <= covered[0] and rules.ALL_TIME.search(question) and not rules.names_them_all(question, covered))
    note = rules.coverage_note(request.stat or "", question, seasons, covered, request._all_time)
    if not note and min(seasons) < rules.COVERAGE.get(request.stat, 0):
        note = rules.stats_note([request.stat], rules.COVERAGE[request.stat])
    return note


def every_league(request):
    """Whether "league" is all five Leagues, as in a ranking, and not those of one player or team."""
    return request.competition == "league" and not request.player and not request.team


def scope(request, current):
    """Which matches count, in words: the venue, the opponent, the season and the competition."""
    seasons = request._seasons
    place = {"home": "at home", "away": "away from home"}.get(request.venue)
    parts = (
        request.team and library.takes_a_player(request.query) and f"for {request._named['team']['name']}",
        place,
        request.against and f"against {request._named['against']['name']}",
        seasons and ("in the last five seasons" if len(seasons) > 1 else "this season" if seasons == [current] else f"in {season_name(seasons[0])}"),
        request.competition and (ACROSS_LEAGUES if every_league(request) else f"in {the(COMPETITION_BLANK[request.competition])}"),
    )
    return "".join(f" {part}" for part in parts if part)


def read_as(request):
    blanks = library.blanks(request.query)
    parts = []
    for blank in blanks:
        value = request._seasons if blank == "season" else getattr(request, blank)
        if value is None and (blank != "competition" or "games" in blanks):
            continue
        if blank in NAMES:
            chosen = request._named[blank]
            name = player_label(chosen) if kind_of(request, blank) == "players" else chosen["name"]
            parts.append(f"against {name}" if blank == "against" else f"for {name}" if blank == "team" and request.player else name)
        elif blank == "stat":
            parts.append(rules.stat_name(value))
        elif blank == "competition":
            parts.append("all five leagues" if every_league(request) else COMPETITION_BLANK.get(value, "all competitions"))
        elif blank == "games":
            parts.append(f"last {plural(value, 'game' if library.takes_a_player(request.query) else 'match')}")
        elif blank == "season":
            parts.append(" to ".join(season_name(s) for s in dict.fromkeys((value[0], value[-1]))))
        elif blank == "venue":
            parts.append(f"{value} only")
        elif blank == "at_least":
            parts.append(f"{value} or more in a game")
        else:
            parts.append(f"top {value}")
    return f"{library.DEFINITIONS[request.query].label}: {', '.join(parts)}"


def checked_summary(text, proof, named):
    """The Summary, unless it has a number that isn't in the Proof or in a name, such as Schalke 04."""
    rows = [{k: v for k, v in r.items() if k != "url"} for r in proof]
    return text if text and numbers_in(text) <= numbers_in(json.dumps([rows, named], ensure_ascii=False)) else None


def season_range(seasons, current):
    label = season_label(seasons[-1], current)
    return label if len(seasons) == 1 else f"{season_name(seasons[0])} to {label}"


NUMBER_WORDS = {
    word: str(n)
    for n, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen twenty".split()
    )
}
NUMBER_WORDS.update({"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90", "hundred": "100"})
TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
UNITS = "one|two|three|four|five|six|seven|eight|nine"
COMPOUND = re.compile(rf"\b({TENS})[- ]({UNITS})\b", re.I)
WORD = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", re.I)
NUMBER = rf"(?:\d+|{'|'.join(NUMBER_WORDS)})"
THRESHOLD = re.compile(rf"\b(?:at least|more than|fewer than|less than|exactly|over|under|minimum|min|all|the) {NUMBER}\b|\b{NUMBER}(?:\+| or (?:more|fewer|less)\b| (?:different|separate|seperate)\b)", re.I)


def in_digits(text):
    text = COMPOUND.sub(lambda m: str(int(NUMBER_WORDS[m[1].lower()]) + int(NUMBER_WORDS[m[2].lower()])), text)
    return WORD.sub(lambda m: NUMBER_WORDS[m[1].lower()], text)


def numbers_in(text):
    return set(re.findall(r"\d+(?:\.\d+)?", in_digits(text)))
