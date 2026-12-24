import hashlib
import json
import math
import os
import re
from datetime import date, timezone
from decimal import Decimal
from itertools import groupby
from typing import Literal

import anthropic
import psycopg
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from app import db, names, rules, sql_checks
from app.card import card, computed_card, names_list, the, whose
from app.rules import season_name, season_names

MODEL = "anthropic:claude@haiku-5.5"
USD_PER_MILLION_TOKENS = {"input": 0.10, "output": 0.50, "cached": 0.01, "cache_write": 0.125}

COMPETITIONS = {
    "eng.1": "Premier League",
    "esp.1": "La Liga",
    "ger.1": "Bundesliga",
    "ita.1": "Serie A",
    "fra.1": "Ligue 1",
    "uefa.champions": "Champions League",
}

DETAILED_STATS = {
    "xg": ("expectedGoals", "xG", "expected goals"),
    "xa": ("expectedAssists", "xA", "expected assists"),
    "minutes": ("minutes", "minutes", "minutes"),
    "chances_created": ("shotAssists", "chances created", "chances created"),
    "shots": ("totalShots", "shots", "shots"),
    "shots_on_target": ("shotsOnTarget", "shots on target", "shots on target"),
}

OPINION = "I can't answer that yet. Try one of these instead:"
NO_PENALTIES = "I don't have penalty goals or misses, only total goals."
UNSUPPORTED = "I can't answer that yet. Try a question like \"Haaland's goals in his last 5 games\"."


VERIFIED = {
    "player_recent_form": ("Player recent form", ("player", "stat", "games", "competition", "venue", "against")),
    "player_season_stat": ("Player season stat", ("player", "stat", "competition", "season", "venue", "against")),
    "team_recent_form": ("Team recent form", ("team", "games", "competition", "venue")),
    "team_season_record": ("Team season record", ("team", "competition", "season", "venue")),
    "top_players": ("Top players", ("stat", "team", "competition", "limit", "season", "venue")),
    "competition_table": ("Competition table", ("competition",)),
    "head_to_head": ("Head-to-head", ("team", "opponent", "games", "competition", "season", "venue")),
    "player_comparison": ("Player comparison", ("player", "opponent", "stat", "competition", "season", "venue", "against")),
    "team_ranking": ("Team ranking", ("stat", "competition", "limit", "season", "venue")),
    "team_by_season": ("Team season by season", ("team", "stat", "competition", "season", "venue")),
    "biggest_results": ("Biggest results", ("team", "stat", "competition", "limit", "season", "venue")),
    "team_streak": ("Team streak", ("team", "stat", "competition", "season")),
    "team_comparison": ("Team comparison", ("team", "opponent", "competition", "season", "venue")),
    "player_by_season": ("Player season by season", ("player", "stat", "competition", "season")),
    "rate_ranking": ("Rate ranking", ("stat", "competition", "limit", "season")),
    "big_games": ("Big games", ("player", "stat", "at_least", "competition", "season")),
    "favourite_opponents": ("Favourite opponents", ("player", "stat", "competition", "season")),
}
PLAYER_STATS = ("goals", "assists", "goals_and_assists", *DETAILED_STATS)
TEAM_STATS = tuple(db.TEAM_COUNTS)
STATS = {
    "player_recent_form": PLAYER_STATS, "player_season_stat": PLAYER_STATS, "top_players": ("goals", "assists"), "player_comparison": ("goals", "assists", "goals_and_assists"),
    "team_ranking": TEAM_STATS, "team_by_season": TEAM_STATS, "biggest_results": ("wins", "losses", "goals"), "team_streak": ("wins", "unbeaten", "losses", "clean_sheets"),
    "player_by_season": PLAYER_STATS, "rate_ranking": (*(f"{c}_per90" for c in db.PER90), *db.RATIOS), "big_games": PLAYER_STATS, "favourite_opponents": PLAYER_STATS,
}
# The blanks a query can't do without. If one is empty, the question gets a Computed Answer.
NEEDED = {
    "team_ranking": ("stat",), "team_by_season": ("team",), "biggest_results": ("stat",), "team_streak": ("team", "stat"), "team_comparison": ("team", "opponent"),
    "player_by_season": ("player",), "rate_ranking": ("stat", "competition"), "big_games": ("player", "at_least"), "favourite_opponents": ("player",),
}
BY_SEASON = ("team_by_season", "player_by_season")
NAMES = ("player", "team", "opponent", "against")


class Request(BaseModel):
    # The AI must fill in every blank, even with null, or it could leave out a condition without noticing.
    model_config = ConfigDict(extra="forbid", json_schema_extra=lambda schema: schema.update(required=[k for k in schema["properties"] if k != "rephrasings"]))
    query: Literal[tuple(VERIFIED) + ("none",)]
    player: str | None
    team: str | None
    opponent: str | None
    stat: Literal[tuple(dict.fromkeys(stat for stats in STATS.values() for stat in stats))] | None
    games: int | None
    competition: Literal[tuple(COMPETITIONS)] | None
    limit: int | None
    season: Literal["this", "last", "before last", "every"] | int | None = None
    venue: Literal["home", "away"] | None = None
    against: str | None = None
    at_least: int | None = None
    rephrasings: list[str] | None = Field(None, exclude=True)
    _named: dict = PrivateAttr(default_factory=dict)
    _seasons: list | None = PrivateAttr(None)
    _scope: str = PrivateAttr("")

    def only(self):
        """The limits on which matches count, as the database queries take them."""
        return {
            "seasons": self._seasons, "competition": self.competition, "at_home": self.venue and self.venue == "home",
            "against": self._named["against"]["id"] if self.against else None,
        }


REWRITE = """You rewrite the latest question sent to a football stats app so that it makes sense on its own, as JSON: "question".

The message is a JSON object with "earlier" (what was asked before and the answer shown, oldest first) and "latest".
If the latest question only makes sense after the earlier ones, write it out in full. Keep every player, team, opponent, competition, season, home or away and ranking size (top 5) that the conversation is still about, unless the latest question changes it. Replace words like "him", "they", "that team" with the name from the earlier questions or answers.
Keep season words as they were asked, such as "last season". If the latest question already makes sense on its own, return it unchanged.
Never answer it, and never add a condition nobody asked for."""

PICK = f"""You pick the Verified query that answers a football stats question and fill its blanks, as a JSON request.

The message is a JSON object with "question" and "found". "found" lists the players and teams the question names, each with the records that match it. found.players and found.teams are keyed by the name as written in the question. A player blank, and the opponent blank of player_comparison, takes one of the found.players keys. A team or against blank, and the opponent blank of head_to_head and team_comparison, takes one of the found.teams keys. Never copy one of the matching records into a blank. Never put a player in a team blank or a team in a player blank.
"unknown", if it is there, lists words that match no player or team in the data. If the question uses them as the name of a player or team, put them in the blank as they are written, or in full for a short name such as "KDB".

These blanks mean the same on every query that takes them. Each is null unless the question asks for it:
- competition: one of {json.dumps(COMPETITIONS)} (code to name), written as the code.
- season: "this" for this season, "last" for last season (also "last term" or "the previous season"), "before last" for the season before last or two seasons ago, and "every" for ever, career, all time, the last five seasons, or in every or each season. For a season written as a year, the year it starts, such as 2023 for "2023/24" or "23/24". Never work out a year from words like "last season".
- venue: "home" or "away", for home games only or away games only.
- against: the one team the matches were played against, such as Chelsea in "Haaland's goals against Chelsea".

The Verified queries are listed with the blanks each one takes. Every other blank is null.

player_recent_form: one player's goals, assists, or goals and assists over his last N games, such as "Salah's goals in his last 5 away games".
- player: the player's name exactly as written in the question.
- stat: "goals", "assists" or "goals_and_assists". If the question names no stat, use "goals_and_assists". For minutes played use "minutes", for xG or expected goals "xg", for xA or expected assists "xa", for chances created or key passes "chances_created", for shots "shots" and for shots on target "shots_on_target".
- games: N. If the question gives no number, use 5.
- competition, venue and against.

player_season_stat: one player's goals, assists, or goals and assists in a season, or added up over every season, such as "How many goals has Haaland scored this season?", "Salah's away goals last season" or "How many goals does Haaland have against Chelsea?".
- player: the player's name exactly as written in the question.
- stat: "goals", "assists" or, if the question asks for both, "goals_and_assists". If the question names no stat, use "goals". For minutes played use "minutes", for xG or expected goals "xg", for xA or expected assists "xa", for chances created or key passes "chances_created", for shots "shots" and for shots on target "shots_on_target".
- competition, season, venue and against.

team_recent_form: one team's results over its last N matches, such as "How has Arsenal performed in their last 5 games?" or "Barcelona's last 5 Champions League games".
- team: the team's name exactly as written in the question.
- games: N. If the question gives no number, use 5.
- competition and venue.

team_season_record: one team's wins, draws, losses, goals and clean sheets in a season, or added up over every season, such as "What's Barcelona's win/loss record this season?", "Arsenal's home record" or "How many clean sheets has Liverpool kept?".
- team: the team's name exactly as written in the question.
- competition, season and venue.

top_players: the players ranked by goals or assists, in one competition or in all of them, for every team or for one team, such as "Top 5 scorers in the Premier League" or "Arsenal's top scorer".
- stat: "goals" for scorers, "assists" for assist providers.
- team: the team's name exactly as written in the question, if it asks about one team's players. Otherwise null.
- limit: how many players. If the question gives no number, use 10.
- competition, season and venue.

competition_table: a competition's league table or standings this season, such as "Show me the Premier League table".
- competition.

head_to_head: the matches between two teams, such as "Show the last 5 Liverpool vs Manchester City results" or "Arsenal's home record against Chelsea".
- team: the first team's name exactly as written in the question. If venue is not null, the team that was at home or away.
- opponent: the second team's name exactly as written in the question.
- games: N. If the question gives no number, use 5.
- competition, season and venue.

player_comparison: two players' goals, assists, or goals and assists side by side, such as "Compare Saka and Foden in goals and assists".
- player: the first player's name exactly as written in the question.
- opponent: the second player's name exactly as written in the question.
- stat: "goals", "assists" or "goals_and_assists". If the question names no stat, use "goals_and_assists".
- competition, season, venue and against. The team both played against goes in "against", never in "opponent".

team_ranking: the teams ranked by one stat, such as "Which Premier League team has the most clean sheets?" or "Best defence in Serie A". It never ranks by points, and it can't rank from the other end, such as most goals conceded or fewest wins: for those the query is "none".
- stat: "goals" for goals scored, "goals_conceded" for the fewest goals conceded or the best defence, "clean_sheets", "wins", "draws" or "losses".
- limit: how many teams. If the question gives no number, use 10.
- competition, season and venue.

team_by_season: one team's stat with a number for each season, such as "Liverpool goals in each season" or "Arsenal's wins season by season".
- team: the team's name exactly as written in the question.
- stat: "goals", "goals_conceded", "clean_sheets", "wins", "draws" or "losses". If the question names no stat, use "wins".
- season: "every".
- competition and venue.

biggest_results: the biggest wins or defeats, or the matches with the most goals, for one team or for every team, such as "Barcelona's biggest win this season" or "Highest-scoring matches in La Liga".
- team: the team's name exactly as written in the question, or null if it names none.
- stat: "wins" for the biggest wins, "losses" for the biggest or worst defeats, "goals" for the highest-scoring matches.
- limit: how many matches. If the question gives no number, use 5.
- competition, season and venue.

team_streak: one team's longest run of matches, such as "Leverkusen's longest unbeaten run in 2023/24". For the run a team is on now, or a run of another kind (such as games without a win), the query is "none".
- team: the team's name exactly as written in the question.
- stat: "wins" for a winning run, "unbeaten", "losses" for a losing run, "clean_sheets" for a run of clean sheets.
- competition and season.

team_comparison: two teams' seasons side by side, such as "Compare Arsenal and Chelsea this season" or "Who has scored more goals, Arsenal or Chelsea?". Use it only if the question compares their seasons or a stat. For the matches between them, or if it isn't clear, as in "Arsenal vs Chelsea", use head_to_head.
- team: the first team's name exactly as written in the question.
- opponent: the second team's name exactly as written in the question.
- competition, season and venue.

player_by_season: one player's stat with a number for each season, such as "Salah's goals each season" or "Is Saka getting more assists every year?".
- player: the player's name exactly as written in the question.
- stat: as for player_season_stat. If the question names no stat, use "goals_and_assists".
- season: "every".
- competition.

rate_ranking: the players ranked by a rate in one competition, best first, such as "Best goals per 90 in Serie A" or "Best finisher in the Premier League". If the question names no competition, one team or a minimum of its own, the query is "none".
- stat: the rate, such as "goals_per90" for goals per 90 or per 90 minutes.
- limit: how many players. If the question gives no number, use 10.
- competition and season.

big_games: how many games one player had with at least N of a stat, such as "How many hat-tricks has Kane scored?" or "In how many games has Salah scored?". For games in a row, or with exactly N or fewer than N, the query is "none".
- player: the player's name exactly as written in the question.
- stat: as for player_season_stat.
- at_least: N. A hat-trick is 3 goals, a brace is 2, and a game he scored in is 1.
- competition and season.

favourite_opponents: the teams one player has the most of a stat against, such as "Who does Haaland score against most?".
- player: the player's name exactly as written in the question.
- stat: as for player_season_stat.
- competition and season.

If no Verified query fits, the question asks for something a query's blanks can't express (such as "against top 6 teams", "since January", "since 2023/24", "from 2023 to 2025", "last 3 seasons", this season compared with last, next season, a month, a date, "in games he started", a player's stats for one club, or a season on a query that takes none), its stat is not one a query lists word for word (big chances, cards, tackles and fouls are not listed, and big chances are not chances), or the question names more than two players, the query is "none" with every blank null. "rephrasings" is null too: a question match records could answer, such as "Haaland's goals in games he started" or "Which team has the most points away from home?", is never an opinion, even when no Verified query fits it.

These everyday words mean a stat, so a question that uses one is never an opinion: {json.dumps(rules.GLOSSARY)}. If no Verified query has that stat, the query is "none" and "rephrasings" is null.

Only if the question asks for an opinion or a prediction, such as "Who is the most underrated player?", "Who is the most important player at Arsenal?" or "Who will win the league?", the query is "none" and "rephrasings" lists exactly two questions that ask for a number one of the Verified queries can measure, such as "Top 10 players by assists in the Premier League". For every other question "rephrasings" is null."""

RULES = f"""You may read only these two views:
player_matches_ai: one row per player per match. Columns: player_id, player, team_id, team, match_id, competition, season, match_date, at_home, opponent, goals_for, goals_against, started, {", ".join(db.MATCH_STATS)}.
player_seasons_ai: one row per player per competition per season. Columns: player_id, player, team_id, team, competition, season, apps, starts, detailed_apps, team_matches, {", ".join(db.MATCH_STATS)}, {", ".join(f"{c}_per90" for c in db.PER90)}, {", ".join(db.RATIOS)}, {", ".join(db.QUALIFIED)}.
competition is one of {json.dumps(COMPETITIONS)} (code to name), written as the code. If the question names none, count every competition: player_seasons_ai has a row for each, so add them up with group by player_id, player, and show no competition column.

season is the year a season starts: 2026 is 2026/27. The message's "current_season" is this season, so last season is one less, and the season before last or two seasons ago is two less. If the question names no season, use the current one, except for a question about matches against one opponent or one that says ever, history, career or all time, which covers every season. Write the season as a number, never look it up with max(season).

Coverage: these columns have values only from the season given: {json.dumps(rules.COVERAGE)}. All other columns cover every season. If the question asks for one of them in an earlier season, answer with the same stat for its first season instead, and do not name the earlier season in the headline. Leave them out of a query about an earlier season that does not ask for them. They can also be null in a covered match; never count null as zero, and leave nulls out of a ranking, as they sort first.
player_seasons_ai counts a player's whole season under his latest team, so for totals by team, or a team's top scorer, use player_matches_ai.

Per 90 is a stat divided by minutes played, times 90, over matches with known minutes only.
Qualified: {", ".join(f"{flag} is true for {rate}+ {stat} per match the player's team has played in that competition" for flag, (stat, rate) in db.QUALIFIED.items())}.
Own goals count in goals_for and goals_against but never in a player's goals; own_goals counts them. Penalty shootout kicks are never goals, and a match decided by a shootout is a draw.
Everyday words and the stat each one means: {json.dumps(rules.GLOSSARY)}. Rank and answer by that stat, unless the question itself names another one."""

COMPUTE = f"""You answer a football stats question that no Verified query fits by writing one PostgreSQL SELECT, as JSON: "sql" and "headline".

{RULES}

The message's "found" lists, for each name in the question, the players (with their club in brackets) and teams it matches in the data. Filter on those full names exactly, without the club, such as player = 'Erling Haaland'. If the brackets give a player_id, filter on that instead of the name. For a player not in "found", match the full name with ilike. "unknown", if it is there, lists words that match nobody in the data. If the question is about a player or team with that name, return "sql" and "headline" as empty strings.

A rate is a per-90, a per-game average, a ratio or a percentage. A ranking of players by a rate counts only qualified players, so the query that ranks filters on the matching flag:
- {json.dumps({f"{c}_per90": "qualified_minutes" for c in db.PER90} | {c: sql_checks.FLAG_FOR[bottom] for c, (_, bottom, _) in db.RATIOS.items()})}
- a rate you work out yourself: the flag for what you divide by, qualified_shots for shots, qualified_shots_on_target for shots on target, otherwise qualified_minutes. From player_matches_ai, add player_id in (select player_id from player_seasons_ai where that flag and the same season and competition).
- return the columns rank, player, the numbers the rate comes from, then the rate, such as: select rank() over (order by goals_per90 desc) as rank, player, goals, minutes, goals_per90 from player_seasons_ai where competition = 'eng.1' and season = 2026 and qualified_minutes order by goals_per90 desc fetch first 10 rows with ties
- return 10 players if the question gives no number, and never more than 20. If it asks where one player ranks, rank everyone in a subquery and pick the player outside it.
Rankings by a total such as most goals, questions about named players, team rankings and single matches have no qualified filter.

Keep ties: use fetch first n rows with ties, never limit, and order by the ranked number only. "Top n" returns n rows, and a question for each season returns one row per season. Never return the same player twice unless a column such as season or competition tells the rows apart: add his rows up with group by player_id, player.

"headline" is one sentence that answers the question. Never type a number in it: quote every value from the rows as {{1.column}}, where 1 is the row number, such as {{1.goals}} for the goals column of the first row. "per 90" is the one number you may write. Rows count from 1.

If the message has a "problem", your query in "previous_sql" failed a check. Write a new query that fixes the problem.

Only if the views cannot answer the question at all, because it needs a competition not listed above (such as the World Cup or a domestic cup) or a fact with no column and no way to work it out from the columns (such as goal minutes, penalties, positions, ages, managers, possession or saves), return "sql" and "headline" as empty strings. Never answer with a different stat or competition instead. Team results, points, streaks and records can be worked out from goals_for and goals_against, one row per match_id and team."""

FIX = """You write the one-sentence headline that answers a football stats question from the rows a query returned, as JSON: "headline".

The message is a JSON object with "question", "seasons" (the seasons the rows cover) and "rows" (row 1 is the first). Answer the question asked, in plain words for a football fan.
Never type a number in it: quote every value from the rows as {1.column}, where 1 is the row number, such as {1.goals} for the goals column of the first row. Rows count from 1. Quote only rows and columns that exist.
If the question claims a number ("did he score 20 goals?"), do not repeat it. Say yes or no, and quote the real number, such as "No, he scored {1.goals}".
If several rows share the best value, name every one of them, such as {1.team}, {2.team} and {3.team}. If more than NAME_ALL_TIED share it, say it is tied.
Name a season only as {1.season} if the rows have that column, or as it is written in "seasons".""".replace("NAME_ALL_TIED", str(sql_checks.NAME_ALL_TIED))

COVERS = "the last 5 seasons of the Premier League, La Liga, Bundesliga, Serie A, Ligue 1 and Champions League"
OUTSIDE_DATA = f"I can't answer that from my data. It only covers {COVERS}."
OUT_OF_TIME = "I couldn't work that one out. Try asking it another way."
NOBODY = "I have nobody called"
COULDNT_VERIFY = f"I couldn't verify an answer to that. My data only covers {COVERS}. Try asking it another way."

PROMPT_VERSION = hashlib.sha256((REWRITE + PICK + COMPUTE + FIX).encode()).hexdigest()[:12]


class Rewritten(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str


class Computed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str
    headline: str


class Headline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline: str


REPAIR_ROWS = 12
PLACEHOLDER = re.compile(r"\{(\d+)\.(\w+)\}")
REPEATABLE = re.compile(r"\b(?:top|last|first|at least|more than|minimum) \w+\b|\b\w+ or more\b|\bsince (?:\d+ )?[a-z]+ 20\d\d\b(?!/)|\b(?:20)?\d\d/\d\d\b|\b20\d\d\b|\b\d-\d\b", re.I)


def computed_answer(conn, question, client, run_sql, probe, found=None):
    current = db.current_season(conn)
    context = {"current_season": current}
    if found:
        context.update({k: v for k, v in found.items() if k != "found"})
        if named := {k: v for k, v in found["found"].items() if v}:
            context["found"] = named
    sent = {"question": question, **context}
    covered = range(current - 4, current + 1)
    word = rules.everyday_word(question)
    for effort in ("low", "medium"):
        reply = ask_ai(client, COMPUTE, json.dumps(sent), Computed, effort)
        if not reply.sql.strip():
            return {"message": OUTSIDE_DATA}
        try:
            raw = run_sql(reply.sql)
        except psycopg.Error as e:
            problem = f"The query failed: {str(e).splitlines()[0]}. Write one SELECT that reads only player_matches_ai and player_seasons_ai."
        else:
            rows = [{k: shown(v) for k, v in r.items()} for r in raw]
            seasons = seasons_in(reply, rows)
            every_season = not re.search(r"\bseason\b", reply.sql, re.I) and rules.asked_seasons(question, current) == set() and re.search(r"\bopponent\s*=", reply.sql, re.I)
            problem, note = check_computed(reply, rows, seasons, covered), None
            if not problem:
                problem, note = sql_checks.check_query(reply.sql, raw, seasons, question, current, covered, probe, every_season)
            if not problem and word and not sql_checks.reads_stat(reply.sql, word[1]):
                problem = f'"{word[0]}" means {word[1]}. Answer with {word[1]}.'
            if not problem:
                rows = [{k: quoted(v) if k == "season" or v is None else COMPETITIONS.get(v, v) if k == "competition" else v for k, v in r.items()} for r in rows]
                usable = {s for s in covered if s >= rules.first_season(reply.sql) or s in seasons}
                wrong = lambda: headline_fault(reply, raw, rows, question, seasons, usable, current)
                season = one_season(reply.sql, seasons)
                reply.headline = tidy_headline(reply.headline, season, current)
                if wrong():
                    reply.headline = tidy_headline(repaired_headline(client, question, seasons, rows), season, current)
                    if wrong():
                        break
                headline = filled(reply.headline, rows)
                rows = [{k: v for k, v in r.items() if k != "player_id" or "player" not in r} for r in rows]
                result = {"headline": headline, "proof": sql_checks.trimmed(rows) if note else rows, "answer_type": "computed", "read_as": sql_read_as(reply.sql), "sql": reply.sql}
                result["card"] = computed_card(reply.headline, headline, rows)
                if note:
                    result["cutoff_note"] = note
                result["assumptions"] = computed_assumptions(reply.sql, question, seasons, current, note)
                coverage = rules.coverage_note(reply.sql, question, seasons, covered)
                if every_season:
                    first = max(covered[0], rules.first_season(reply.sql))
                    result["assumptions"].insert(0, f"Seasons: {season_name(first)} to {season_name(current)}" if first < current else f"Season: {season_name(current)}")
                    if first > covered[0]:
                        coverage = rules.stats_note(rules.limited_stats(reply.sql), first, {first})
                if coverage:
                    result["coverage_note"] = coverage
                return result
        sent = {"question": question, **context, "previous_sql": reply.sql, "problem": problem}
    return {"message": COULDNT_VERIFY, "answer_type": "computed"}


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


def filled(headline, rows):
    return PLACEHOLDER.sub(lambda m: str(rows[int(m[1]) - 1][m[2]]), headline)


def one_season(sql, seasons):
    """The season the rows cover, or None unless every season filter in the query names the same one."""
    others = re.search(r"\bseason\s*(?:<|>|!|(?:not\s+)?(?:in|between)\b|=(?!\s*\d{4}\b(?!\s*[-+])))", sql, re.I)
    return next(iter(seasons)) if len(seasons) == 1 and not others else None


def tidy_headline(headline, season, current):
    """Fixes what code can without the AI: badly written placeholders, and season words the rows contradict."""
    if "{0." in headline:
        headline = PLACEHOLDER.sub(lambda m: f"{{{int(m[1]) + 1}.{m[2]}}}", headline)
    headline = re.sub(r"\{row\.(\w+)\}", r"{1.\1}", headline)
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
    except (anthropic.APIError, ValueError):
        return ""


def typed_numbers(headline, question, covered, seasons=()):
    text = re.sub(rf"\bper[- ]90\b|\b(?:top|big)[- ](?:5|five)\b|\bone of\b|{'|'.join(COMPETITIONS.values())}", "", PLACEHOLDER.sub("", headline), flags=re.I)
    text = rules.SEASON_WORDS.sub("", text)
    for season in seasons:
        text = re.sub(rf"\b{season_name(season)}\b", "", text)
    text, question = in_digits(text), in_digits(question)
    asked = numbers_in(" ".join(m[0] for m in THRESHOLD.finditer(question)))
    text = THRESHOLD.sub(lambda m: "" if numbers_in(m[0]) <= asked else m[0], text)
    for phrase in REPEATABLE.findall(question):
        season = re.match(r"(?:20)?(\d\d)(?:/\d\d)?$", phrase)
        if not season or 2000 + int(season[1]) in covered:
            text = re.sub(rf"(?<!\w){re.escape(phrase)}(?![\w/])", "", text, flags=re.I)
            if season and "/" in phrase:
                text = re.sub(rf"\b20{season[1]}\b(?![/-])", "", text)
    return numbers_in(text)


def check_computed(reply, rows, seasons, covered):
    """What is wrong with the query. headline_fault holds the checks on the headline, which keep the rows."""
    if any(s not in covered for s in seasons):
        return f"The data covers the seasons {covered[0]} to {covered[-1]} only. Use a season in that range."
    first = rules.first_season(reply.sql)
    if seasons and max(seasons) < first:
        limited = ", ".join(rules.limited_stats(reply.sql))
        return f"These columns have no values before season {first}: {limited}. If the question asks for them, answer for season {first} instead. If not, leave them out."
    if not rows:
        return "The query returned no rows. Check the names, competition codes and seasons it filters on, and return the rows the question asks for."
    empty = [c for c in rows[0] if sum(r[c] is None for r in rows) * 2 > len(rows)]
    if empty:
        return f"These columns are mostly null, as the stat was not recorded: {', '.join(empty)}. Answer from columns that have values, or leave out rows where they are null."
    return None


def headline_fault(reply, raw, rows, question, seasons, usable, current):
    """Whether the headline is wrong for rows that are right."""
    headline = reply.headline
    named = {rules.meant_season(w, current) for w in rules.SEASON_WORDS.findall(headline)}
    return (
        not headline.strip()
        or bool(named - usable or seasons and named - seasons)
        or re.search(r"\b(?:history|all[- ]time)\b", headline, re.I)
        or typed_numbers(headline, question, usable, seasons)
        or any(not 0 < int(m[1]) <= len(rows) or m[2] not in rows[0] for m in PLACEHOLDER.finditer(headline))
        or re.search(r"[{}]", filled(headline, rows))
        or len(rows) > 1 and re.search(r"\bthe only\b", headline, re.I)
        or sql_checks.leaves_out_a_tie(reply.sql, raw, headline, question)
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
    return anthropic.Anthropic(auth_token=os.environ["RUNWARE_API_KEY"], base_url="https://api.runware.ai", max_retries=0)


def season_label(season, current):
    label = season_name(season)
    finished = season < current or today() >= date(season + 1, 7, 1)
    return f"{label} (finished)" if finished else label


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
    """What the AI is told about the names in the question."""
    found = {"players": {n: [names.label(conn, row)] for n, row in read.named["players"].items()}, "teams": {n: [n] for n in read.named["teams"]}}
    return {"found": found, **({"unknown": read.unknown} if read.unknown else {})}


def interpret(conn, question, client=None, read=None):
    client = client or ai_client()
    read = read or names.read(conn, question, shown=question)
    return ask_ai(client, PICK, json.dumps({"question": question, **as_found(conn, read)}), Request)


def settle(conn, request, read, question):
    """Puts the players and teams that were picked in the request's blanks. For a name nobody picked it returns the Candidates or a message, never a guess."""
    asked = []
    for slot in [s for s in NAMES if request.query != "none" and s in VERIFIED[request.query][1]]:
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


def player_label(player):
    return f'{player["name"]} ({player["club"]})'


DEFAULT_STAT = {"player_recent_form": "goals_and_assists", "player_comparison": "goals_and_assists", "team_by_season": "wins", "player_by_season": "goals_and_assists", "big_games": "goals", "favourite_opponents": "goals"}
DEFAULT_LIMIT = {"biggest_results": 5}
TEAM_QUERIES = ("team_recent_form", "team_season_record", "head_to_head")


def kind_of(request, slot):
    return "players" if slot == "player" or slot == "opponent" and request.query == "player_comparison" else "teams"


AGAINST_A_GROUP = re.compile(r"\b(?:against|vs?|versus) (?:the )?(?:top|bottom|big) \w+", re.I)


LEAST = r"\b(?:fewest|(?<!at )least|lowest|smallest|narrowest|shortest)\b"
WORST = rf"{LEAST}|\b(?:worst|weakest|bottom)\b"
AVERAGES = r"\b(?:per|a|each|every) (?:game|match)\b|\baverag|percent|%|\bratio\b|\bpoints?\b"
# "Who was it against?" is about the match that was found.
AGAINST = r"\b(?:against|versus|vs?)\b(?!\W*$)"
# Words for something else than what each query finds, such as the fewest and not the most.
NOT_ITS_QUESTION = {
    "team_ranking": rf"{WORST}|{AVERAGES}|goal difference",
    "team_by_season": rf"{WORST}|{AVERAGES}|{AGAINST}|goal difference",
    "biggest_results": rf"{LEAST}|{AGAINST}",
    "team_streak": rf"{LEAST}|{AGAINST}|\b(?:current(?! season)|currently|right now|now|at the moment|still|ongoing|winless|without (?:a )?win(?:ning)?)\b",
    "team_comparison": rf"{AVERAGES}|goal difference",
    "player_by_season": rf"{WORST}|{AVERAGES}|{AGAINST}",
    "rate_ranking": rf"{WORST}|{AGAINST}|\b(?:at least|min|minimum)\b|\b(?:more than|over|under) \d|\b(?:defender|midfielder|striker|forward|winger|full-?back|goalkeeper|teenager)s?\b",
    "big_games": rf"{AGAINST}|\b(?:exactly|just|only|once|fewer|less|without|not|fail(?:ed|s)?|never|no (?:goals|assists)|in a row|consecutive|straight)\b|n[’']t\b",
    "favourite_opponents": rf"{WORST}|{AVERAGES}|\b(?:never|not)\b|n[’']t\b",
}
# Goals conceded are ranked from the fewest, but a club's seasons from the most.
CONCEDED = {
    "team_ranking": rf"\b(?:most|highest|worst|weakest|leakiest)\b|{AVERAGES}|goal difference", "team_by_season": rf"{NOT_ITS_QUESTION['team_by_season']}|\bbest\b",
}
HAT_TRICK = re.compile(r"\bhat[- ]?tricks?\b", re.I)


def not_its_question(request, question):
    """Whether the question wants something else than what the query finds."""
    pattern = CONCEDED.get(request.query) if request.stat == "goals_conceded" else NOT_ITS_QUESTION[request.query]
    # A match belongs to both teams, so it is home or away only for one of them.
    both_teams = request.query == "biggest_results" and request.stat == "goals" and request.venue and not request.team
    return bool(both_teams or re.search(pattern, question, re.I))


def another_way(conn, request, question):
    """Whether the question needs a Computed Answer, whatever the AI picked."""
    word = rules.everyday_word(question)
    if word and (request.query == "none" or "stat" in VERIFIED[request.query][1] and request.stat != word[1]):
        return True
    if request.query in STATS and request.stat not in (None, *STATS[request.query]):
        return True
    if (request.query == "none" or request.query == "top_players" and not request.stat) and not re.search(r"\b(?:will|should|could)\b", question, re.I):
        return any(re.search(rf"\b{re.escape(rules.stat_name(c))}\b", question, re.I) for c in db.MATCH_STATS)
    if request.query == "none":
        return False
    blanks = VERIFIED[request.query][1]
    if HAT_TRICK.search(question) and (request.query, request.at_least) != ("big_games", 3):
        return True
    if request.query == "rate_ranking" and request.season == "every":
        return True
    if request.query in NEEDED and (request.games or not all(getattr(request, blank) for blank in NEEDED[request.query]) or not_its_question(request, question)):
        return True
    # A condition the query has no blank for would be dropped without a word.
    if any(getattr(request, blank) not in (None, "this") for blank in (*NAMES, "season", "venue", "at_least") if blank not in blanks):
        return True
    if rules.part_of_seasons(question) or AGAINST_A_GROUP.search(question) or request.against and all(map(names.is_ordinary, names.word_list(request.against))):
        return True
    current = db.current_season(conn)
    asked = rules.asked_seasons(question, current)
    # A season the AI missed must not be answered as another one.
    if not asked and request.season in (None, "this", "every") and rules.names_one_season(question):
        return True
    if "season" not in blanks:
        return bool((asked or {current}) - {current})
    if request.query in BY_SEASON:
        return bool(asked)
    if not asked and rules.MANY_SEASONS.search(question) and (request.season == "this" or request.season is None and "games" not in blanks and not request.against):
        return True
    return len(asked or ()) > 1


def verified_assumptions(request, question, season):
    blanks = VERIFIED[request.query][1]
    numbers = numbers_in(question)
    default_stat = request.stat == DEFAULT_STAT.get(request.query, "goals") and not re.search(r"goal|scor|assist|g\+a|\bw[io]n", question, re.I)
    word = rules.everyday_word(question)
    return [label for label in (
        "games" not in blanks and not rules.asked_seasons(question, 0) and f"Season{'s' if len(request._seasons or ()) > 1 else ''}: {season}",
        "competition" in blanks and "games" not in blanks and not request.competition and "All competitions",
        "games" in blanks and request.games == 5 and "5" not in numbers and f"Last 5 {'matches' if request.query in TEAM_QUERIES else 'games'}",
        "limit" in blanks and request.limit == DEFAULT_LIMIT.get(request.query, 10) and str(request.limit) not in numbers and f"Top {request.limit}",
        "stat" in blanks and default_stat and f"Stat: {rules.stat_name(request.stat)}",
        word and word[1] == request.stat and rules.word_label(word),
    ) if label]


def build_answer(conn, request, question=""):
    request = request.model_copy(update={
        "games": min(max(request.games or 5, 1), 50),
        "limit": min(max(request.limit or DEFAULT_LIMIT.get(request.query, 10), 1), 50),
        "stat": request.stat or DEFAULT_STAT.get(request.query),
    })
    current = db.current_season(conn)
    note = None
    if request.query != "none" and "season" in VERIFIED[request.query][1]:
        note = fill_seasons(request, question, current)
    request._scope = scope(request, current)
    result = run_query(conn, request)
    if "headline" in result:
        result["answer_type"] = "verified"
        result["read_as"] = read_as(request)
        result["assumptions"] = verified_assumptions(request, question, result.get("season"))
        result["summary"] = summary(request, result["proof"])
        result["card"] = card(request, result, question)
        if note:
            result["coverage_note"] = " ".join(n for n in (result.get("coverage_note"), note) if n)
    elif note and "outside the data" in note:
        result["message"] = note.split(", so ")[0] + "."
    return result


def fill_seasons(request, question, current):
    """Turns the season words into the seasons that count. The question's own words win over the AI's reading of them.
    Returns a Coverage note if the data has only part of what was asked."""
    covered = range(current - 4, current + 1)
    asked = rules.asked_seasons(question, current)
    season = next(iter(asked)) if asked else {"this": current, "last": current - 1, "before last": current - 2}.get(request.season, request.season)
    if request.query == "head_to_head":
        # 5 is only the default, and a named season has all its meetings.
        if season is not None and request.games == 5 and "5" not in numbers_in(question):
            request.games = None
    elif request.query in BY_SEASON:
        season = "every"
    elif season is None:
        season = "every" if request.against or request.query == "favourite_opponents" else current
    if season is not None:
        request._seasons = list(covered) if season == "every" else [min(max(season, covered[0]), current)]
    seasons = set(request._seasons or covered)
    if isinstance(season, int) and season not in covered:
        return f"{rules.outside_data({season}, covered)}, so this uses {season_names(seasons)} instead."
    note = rules.coverage_note(request.stat or "", question, seasons, covered)
    if not note and min(seasons) < rules.COVERAGE.get(request.stat, 0):
        note = rules.stats_note([request.stat], rules.COVERAGE[request.stat])
    return note


def scope(request, current):
    """Which matches count, in words: the venue, the opponent, the season and the competition."""
    seasons, team = request._seasons, request.team and request._named["team"]["name"]
    place = {"home": "at home", "away": "away from home"}.get(request.venue)
    if place and request.query == "head_to_head":
        place = team and f"with {team} {'at home' if request.venue == 'home' else 'away'}"
    parts = (
        place,
        request.against and f"against {request._named['against']['name']}",
        seasons and ("in the last five seasons" if len(seasons) > 1 else "this season" if seasons == [current] else f"in {season_name(seasons[0])}"),
        request.competition and (request.query != "top_players" or team) and f"in {the(COMPETITIONS[request.competition])}",
    )
    return "".join(f" {part}" for part in parts if part)


def read_as(request):
    label, blanks = VERIFIED[request.query]
    team = request.query in TEAM_QUERIES
    parts = []
    for blank in blanks:
        value = request._seasons if blank == "season" else getattr(request, blank)
        if value is None and (blank != "competition" or "games" in blanks):
            continue
        if blank in NAMES:
            chosen = request._named[blank]
            name = player_label(chosen) if kind_of(request, blank) == "players" else chosen["name"]
            parts.append(f"against {name}" if blank == "against" else name)
        elif blank == "stat":
            parts.append(rules.stat_name(value))
        elif blank == "competition":
            parts.append(COMPETITIONS.get(value, "all competitions"))
        elif blank == "games":
            parts.append(f"last {plural(value, 'match' if team else 'game')}")
        elif blank == "season":
            parts.append(" to ".join(season_name(s) for s in dict.fromkeys((value[0], value[-1]))))
        elif blank == "venue":
            parts.append(f"{value} only")
        elif blank == "at_least":
            parts.append(f"{value} or more in a game")
        else:
            parts.append(f"top {value}")
    return f"{label}: {', '.join(parts)}"


def summary(request, proof):
    rows = [{k: v for k, v in r.items() if k != "url"} for r in proof]
    text = summary_text(request, rows) if rows else None
    return text if text and numbers_in(text) <= numbers_in(json.dumps(rows, ensure_ascii=False)) else None


def summary_text(request, rows):
    first = rows[0]
    if request.query in ("player_recent_form", "player_season_stat"):
        column = DETAILED_STATS[request.stat][2] if request.stat in DETAILED_STATS else request.stat.replace("_and_assists", "")
        known = [r for r in rows if r[column] != "n/a"]
        if not known:
            return None
        best = max(known, key=lambda r: r[column])
        if not best[column]:
            return f"No {column} in these games."
        return f"Most {column} in a game: {best[column]}, against {best['opponent']} on {best['date']}."
    if request.query == "team_recent_form":
        return f"Latest: {first['result']} against {first['opponent']} ({first['venue']}), {first['score']}, on {first['date']}."
    if request.query == "head_to_head":
        return f"Latest meeting: {first['home']} {first['score']} {first['away']} on {first['date']}."
    if request.query == "top_players":
        leaders = [r["player"] for r in rows if r["rank"] == 1]
        return f"{names_list(leaders)} {'leads' if len(leaders) == 1 else 'lead'} with {first['total']}."
    if request.query == "competition_table":
        return f"{first['team']} top {first.get('group', 'the table')} on {first['points']} points."
    if request.query == "team_season_record":
        if "season" in first:
            return f"Played in {names_list([r['season'] for r in rows if r['season'] != 'All seasons'])}."
        return f"Played in the {names_list([r['competition'] for r in rows if r['competition'] != 'All competitions'])}."
    if request.query == "team_ranking":
        return f"{names_list([r['team'] for r in rows if r['rank'] == 1])} lead with {first[rules.stat_name(request.stat)]}."
    if request.query in BY_SEASON:
        return f"Played in {names_list([r['season'] for r in rows if r['games'] != 'n/a'])}."
    if request.query == "biggest_results":
        return f"Top of the list: {first['home']} {first['score']} {first['away']} on {first['date']}."
    if request.query == "team_streak":
        return f"From {rows[-1]['date']} to {first['date']}."
    if request.query == "team_comparison":
        return " ".join(f"{name} won {r['won']} of {r['played']}." for name, r in {r["team"]: r for r in rows}.items())
    if request.query == "rate_ranking":
        return f"{names_list([r['player'] for r in rows if r['rank'] == 1])}: {first[rules.stat_name(request.stat)]} {rules.stat_name(request.stat)}."
    if request.query == "big_games":
        return f"Latest: against {first['opponent']} on {first['date']}."
    if request.query == "favourite_opponents":
        return f"{first['games']} {'game' if first['games'] == 1 else 'games'} against {first['opponent']}."
    totals = {r["player"]: r for r in rows}
    if len(totals) != 2:
        return None
    one, two = totals.values()
    parts = [f"level on {s}" if one[s] == two[s] else f"{max(one, two, key=lambda r: r[s])['player']} has more {s}" for s in ("goals", "assists") if s in first]
    text = "; ".join(parts) + "."
    return text[0].upper() + text[1:]


def run_query(conn, request):
    if request.query in SEARCHES:
        return SEARCHES[request.query](conn, request)
    if request.query == "top_players":
        return top_players(conn, request)
    if request.query == "team_recent_form" and request.team:
        return team_recent_form(conn, request)
    if request.query == "team_season_record" and request.team:
        return team_season_record(conn, request)
    if request.query == "competition_table":
        return competition_table(conn, request)
    if request.query == "player_season_stat" and request.player:
        return player_season_stat(conn, request)
    if request.query == "head_to_head":
        return head_to_head(conn, request)
    if request.query == "player_comparison":
        return player_comparison(conn, request)
    if request.query == "none" and len(request.rephrasings or []) >= 2:
        return {"message": OPINION, "rephrasings": request.rephrasings[:2]}
    if request.query != "player_recent_form" or not request.player:
        return {"message": UNSUPPORTED}
    games = request.games
    stat = request.stat
    player = request._named["player"]
    rows = db.appearances(conn, player["id"], request.only(), games)
    if not rows:
        return {"message": f"{player['name']} has no appearances{request._scope} in the last five seasons."}
    if stat in DETAILED_STATS:
        result = recent_detailed(player_label(player), rows, stat, games, request._scope)
        if rows[-1]["season"] < rules.COVERAGE[stat]:
            result["coverage_note"] = rules.stats_note([stat], rules.COVERAGE[stat])
    else:
        result = recent_form(player_label(player), rows, stat, games, request._scope)
    return with_season(conn, result, rows)


def with_season(conn, result, rows):
    result["season"] = season_range(sorted({r["season"] for r in rows}), db.current_season(conn))
    return result


def season_range(seasons, current):
    label = season_label(seasons[-1], current)
    return label if len(seasons) == 1 else f"{season_name(seasons[0])} to {label}"


def nothing(request, current, text):
    return {"message": f"{text}{request._scope}{' yet' if request._seasons == [current] else ''}."}


def split(request, rows):
    """The rows by competition, or by season when every season counts, with the name of that column."""
    if len(request._seasons) > 1:
        column, order, name = "season", map(season_name, request._seasons), lambda r: season_name(r["season"])
    else:
        column, order, name = "competition", COMPETITIONS.values(), lambda r: COMPETITIONS[r["competition"]]
    groups = {part: [r for r in rows if name(r) == part] for part in order}
    return column, {part: found for part, found in groups.items() if found}


def number(value):
    value = round(value, 2)
    return int(value) if value == int(value) else value


def detailed_value(r, key):
    return (r["detailed"] or {}).get(key)


def detailed_proof(r, key, column):
    value = detailed_value(r, key)
    return {
        "date": r["kickoff"].date().isoformat(),
        "competition": COMPETITIONS.get(r["competition"], r["competition"]),
        "opponent": r["opponent"] + (" (H)" if r["at_home"] else " (A)"),
        "score": f'{r["goals_for"]}-{r["goals_against"]}',
        column: "n/a" if value is None else number(value),
        "url": match_url(r),
    }


def recent_detailed(player_name, rows, stat, games, where):
    key, label, column = DETAILED_STATS[stat]
    proof = [detailed_proof(r, key, column) for r in rows]
    known = [v for v in (detailed_value(r, key) for r in rows) if v is not None]
    if not known:
        headline = f"{player_name}: {label} is n/a for his last {plural(len(rows), 'game')}"
    elif len(known) < len(rows):
        headline = f"{player_name}: {number(sum(known))} {label} from {len(known)} of his last {len(rows)} games"
    else:
        headline = f"{player_name}: {number(sum(known))} {label} in his last {plural(len(rows), 'game')}"
    headline += where
    if len(rows) < games:
        headline += f" (only {len(rows)} in the last five seasons)"
    return {"headline": headline, "proof": proof}


def season_detailed(request, name, rows):
    key, label, column = DETAILED_STATS[request.stat]
    proof = [detailed_proof(r, key, column) for r in rows]
    totals = {part: [v for r in found if (v := detailed_value(r, key)) is not None] for part, found in split(request, rows)[1].items()}
    known = sum(len(v) for v in totals.values())
    if not known:
        headline = f"{name}: {label} is n/a{request._scope}"
    else:
        coverage = f" from {known} of {len(rows)} games" if known < len(rows) else ""
        headline = f"{name}: {number(sum(sum(v) for v in totals.values()))} {label}{coverage}{request._scope}"
        if len(totals) > 1:
            headline += " (" + ", ".join(f"{number(sum(v)) if v else 'n/a'} {part}" for part, v in totals.items()) + ")"
    return headline, proof


def player_season_stat(conn, request):
    if request.stat not in ("goals", "assists", "goals_and_assists", *DETAILED_STATS):
        return {"message": "Season totals work for goals or assists, and for minutes, xG, xA, chances created and shots. Try \"How many goals has Haaland scored this season?\"."}
    player = request._named["player"]
    current = db.current_season(conn)
    rows = db.appearances(conn, player["id"], request.only())
    if not rows:
        return nothing(request, current, f"{player['name']} has no appearances")
    if request.stat in DETAILED_STATS:
        headline, proof = season_detailed(request, player_label(player), rows)
    else:
        headline, proof = season_counts(request, player_label(player), rows)
    if len(request._seasons) > 1:
        proof = [{"season": season_name(r["season"]), **p} for r, p in zip(rows, proof)]
    return {"headline": headline, "proof": proof, "season": season_range(request._seasons, current)}


STAT_KEYS = {"goals": "totalGoals", "assists": "goalAssists"}


def counts(rows, stats):
    return {s: sum(int(r["stats"].get(STAT_KEYS[s], 0)) for r in rows) for s in stats}


def season_counts(request, name, rows):
    stats = ("goals", "assists") if request.stat == "goals_and_assists" else (request.stat,)
    proof = [{
        "date": r["kickoff"].date().isoformat(),
        "competition": COMPETITIONS.get(r["competition"], r["competition"]),
        "opponent": r["opponent"] + (" (H)" if r["at_home"] else " (A)"),
        "score": f'{r["goals_for"]}-{r["goals_against"]}',
        **counts([r], stats),
        "url": match_url(r),
    } for r in rows]
    worded = lambda total: " and ".join(plural(total[s], s[:-1]) for s in stats)
    headline = f"{name}: {worded(counts(rows, stats))}{request._scope}"
    parts = {part: counts(found, stats) for part, found in split(request, rows)[1].items()}
    if len(parts) > 1:
        headline += " (" + ", ".join(f"{worded(t) if len(stats) > 1 else t[stats[0]]} {part}" for part, t in parts.items()) + ")"
    return headline, proof


def player_comparison(conn, request):
    if not request.player or not request.opponent:
        return {"message": 'Please name two players, for example "Compare Saka and Foden in goals and assists".'}
    pair = [request._named["player"], request._named["opponent"]]
    if pair[0]["id"] == pair[1]["id"]:
        return {"message": "Please name two different players."}
    stat = request.stat
    stats = ("goals", "assists") if stat == "goals_and_assists" else (stat,)
    current = db.current_season(conn)
    played = [db.appearances(conn, player["id"], request.only()) for player in pair]
    if not any(played):
        return nothing(request, current, f"{pair[0]['name']} and {pair[1]['name']} have no appearances")
    proof = []
    parts = []
    for player, rows in zip(pair, played):
        url = player_url(player["id"])
        column, groups = split(request, rows)
        proof += [{"player": player["name"], column: part, **counts(found, stats), "url": url} for part, found in groups.items()]
        totals = counts(rows, stats)
        if len(groups) > 1:
            proof.append({"player": player["name"], column: f"All {column}s", **totals, "url": url})
        what = " and ".join(plural(totals[s], s[:-1]) for s in stats)
        parts.append(f'{player_label(player)}: {what}')
    result = {"headline": "; ".join(parts) + request._scope, "proof": proof, "season": season_range(request._seasons, current)}
    if absent := [player["name"] for player, rows in zip(pair, played) if not rows]:
        result["coverage_note"] = nothing(request, current, f"{absent[0]} has no appearances")["message"]
    return result


def team_match(r):
    result = "Win" if r["goals_for"] > r["goals_against"] else "Loss" if r["goals_for"] < r["goals_against"] else "Draw"
    if r["shootout_for"] is not None and r["shootout_against"] is not None:
        won = "won" if r["shootout_for"] > r["shootout_against"] else "lost"
        high, low = sorted((r["shootout_for"], r["shootout_against"]), reverse=True)
        result = f"Draw ({won} {high}-{low} on penalties)"
    return {
        "date": r["kickoff"].date().isoformat(),
        "competition": COMPETITIONS.get(r["competition"], r["competition"]),
        "opponent": r["opponent"],
        "venue": "Home" if r["at_home"] else "Away",
        "score": f'{r["goals_for"]}-{r["goals_against"]}',
        "result": result,
        "url": match_url(r),
    }


def match_url(r):
    return f'https://www.espn.com/soccer/match/_/gameId/{r["match_id"]}'


def player_url(player_id):
    return f"https://www.espn.com/soccer/player/_/id/{player_id}"


def team_recent_form(conn, request):
    games = request.games
    team = request._named["team"]
    rows = db.recent_team_matches(conn, team["id"], games, request.only())
    if not rows:
        return {"message": f"{team['name']} has no matches{request._scope} in the last five seasons."}
    proof = [team_match(r) for r in rows]
    counts = [sum(p["result"].startswith(k) for p in proof) for k in ("Win", "Draw", "Loss")]
    record = f'{plural(counts[0], "win")}, {plural(counts[1], "draw")} and {counts[2]} {"loss" if counts[2] == 1 else "losses"}'
    headline = f"{team['name']}: {record} in their last {plural(len(rows), 'match')}{request._scope}"
    if len(rows) < games:
        headline += f" (only {len(rows)} in the last five seasons)"
    return with_season(conn, {"headline": headline, "proof": proof}, rows)


def results_url(team_id, current, season=None, competition=None):
    return f"https://www.espn.com/soccer/team/results/_/id/{team_id}" + (f"/league/{competition}" if competition else "") + (f"/season/{season}" if season not in (None, current) else "")


def record_lines(request, team, rows, current):
    """A team's record in each competition, or in each season. The last line is the total."""
    column, groups = split(request, rows)

    def line(name, rows, **where):
        total = {k: sum(r[k] for r in rows) for k in ("played", "won", "drawn", "lost", "goals_for", "goals_against", "clean_sheets")}
        return {column: name, **{k.replace("goals_", "goals ").replace("_", " "): v for k, v in total.items()}, "url": results_url(team["id"], current, **where)}

    lines = [line(part, found, season=found[0]["season"], competition=None if column == "season" else found[0]["competition"]) for part, found in groups.items()]
    if len(groups) > 1:
        lines.append(line(f"All {column}s", rows, season=None if column == "season" else request._seasons[0]))
    return lines


def record_text(total):
    losses = "loss" if total["lost"] == 1 else "losses"
    return (
        f'{plural(total["won"], "win")}, {plural(total["drawn"], "draw")} and {total["lost"]} {losses}, '
        f'{plural(total["goals for"], "goal")} for and {total["goals against"]} against, {plural(total["clean sheets"], "clean sheet")}'
    )


def team_season_record(conn, request):
    team = request._named["team"]
    current = db.current_season(conn)
    rows = db.team_season_record(conn, team["id"], request.only())
    if not rows:
        return nothing(request, current, f"{team['name']} has no matches")
    proof = record_lines(request, team, rows, current)
    return {"headline": f"{team['name']}: {record_text(proof[-1])}{request._scope}", "proof": proof, "season": season_range(request._seasons, current)}


def team_comparison(conn, request):
    pair = [request._named["team"], request._named["opponent"]]
    if pair[0]["id"] == pair[1]["id"]:
        return {"message": "Please name two different teams."}
    current = db.current_season(conn)
    proof, parts = [], []
    for team in pair:
        rows = db.team_season_record(conn, team["id"], request.only())
        if not rows:
            return nothing(request, current, f"{team['name']} has no matches")
        lines = record_lines(request, team, rows, current)
        proof += [{"team": team["name"], **line} for line in lines]
        parts.append(f"{team['name']}: {record_text(lines[-1])}")
    return {"headline": "; ".join(parts) + request._scope, "proof": proof, "season": season_range(request._seasons, current)}


def team_ranking(conn, request):
    word, current = rules.stat_name(request.stat), db.current_season(conn)
    # Over several competitions or seasons, or in a cup, some clubs play far fewer matches, and would concede the fewest goals just by that.
    uneven = request.stat == "goals_conceded" and (request.competition in (None, "uefa.champions") or len(request._seasons) > 1)
    rows = db.team_ranking(conn, request.stat, request.limit, uneven, request.only())
    if not rows:
        return nothing(request, current, f"No {word} recorded")
    season = request._seasons[0] if len(request._seasons) == 1 else None
    proof = [{"rank": r["pos"], "team": r["name"], "played": r["played"], word: r["total"], "url": results_url(r["team_id"], current, season, request.competition)} for r in rows]
    leaders = names_list([r["team"] for r in proof if r["rank"] == 1])
    result = {"headline": f"{'Fewest' if request.stat == 'goals_conceded' else 'Most'} {word}{request._scope}: {leaders} with {rows[0]['total']}", "proof": proof, "season": season_range(request._seasons, current)}
    if uneven:
        result["cutoff_note"] = f"Only clubs with at least {plural(rows[0]['cutoff'], 'match')}, half as many as the club with the most."
    return result


def team_by_season(conn, request):
    team, column = request._named["team"], db.TEAM_COUNTS[request.stat][0]
    current = db.current_season(conn)
    rows = db.team_season_record(conn, team["id"], request.only())
    if not rows:
        return nothing(request, current, f"{team['name']} has no matches")
    word = rules.stat_name(request.stat)
    played = {season: {"games": sum(r["played"] for r in found), word: sum(r[column] for r in found)} for season, found in split(request, rows)[1].items()}
    proof = season_lines(request, played, ("games", word), lambda season: results_url(team["id"], current, season, request.competition))
    return {"headline": f"{team['name']}: {word}{request._scope}: " + ", ".join(f"{r['season']} {r[word]}" for r in proof), "proof": proof, "season": season_range(request._seasons, current)}


def season_lines(request, played, columns, url):
    """One row for each Covered season, with n/a for a season that isn't in the data."""
    return [{"season": season_name(season), **(played.get(season_name(season)) or dict.fromkeys(columns, "n/a")), "url": url(season)} for season in request._seasons]


def biggest_results(conn, request):
    team, current = request._named.get("team"), db.current_season(conn)
    rows = db.biggest_results(conn, request.stat, team and team["id"], request.limit, request.only())
    if not rows:
        what = {"wins": "wins", "losses": "defeats", "goals": "matches"}[request.stat]
        return nothing(request, current, f"{team['name']} has no {what}" if team else f"No {what} recorded")
    proof = [{
        "rank": r["pos"],
        "date": r["kickoff"].date().isoformat(),
        "competition": COMPETITIONS.get(r["competition"], r["competition"]),
        "home": r["home"],
        "score": f'{r["home_score"]}-{r["away_score"]}',
        "away": r["away"],
        "goals" if request.stat == "goals" else "goal difference": r["size"],
        "url": match_url(r),
    } for r in rows]
    what = {"wins": "biggest win", "losses": "biggest defeat", "goals": "highest-scoring match"}[request.stat]
    top = [f"{r['home']} {r['score']} {r['away']}" for r in proof if r["rank"] == 1]
    shown = names_list(top) if len(top) < 4 else f"{len(top)} matches, such as {top[0]}"
    headline = f"{whose(team['name']) if team else 'The'} {what}{request._scope}: {shown}"
    return {"headline": headline, "proof": proof, "season": season_range(request._seasons, current)}


RUNS = {
    "wins": ("winning run", lambda r: r["goals_for"] > r["goals_against"]),
    "unbeaten": ("unbeaten run", lambda r: r["goals_for"] >= r["goals_against"]),
    "losses": ("losing run", lambda r: r["goals_for"] < r["goals_against"]),
    "clean_sheets": ("run of clean sheets", lambda r: r["goals_against"] == 0),
}


def team_streak(conn, request):
    team, current = request._named["team"], db.current_season(conn)
    name, counts = RUNS[request.stat]
    rows = db.recent_team_matches(conn, team["id"], None, request.only())
    runs = [list(run) for kept, run in groupby(rows, key=counts) if kept]
    if not runs:
        return nothing(request, current, f"{team['name']} has no {name}" if rows else f"{team['name']} has no matches")
    # The newest matches come first, so of runs as long as each other this is the latest.
    run = max(runs, key=len)
    going = run[0] is rows[0] and rows[0]["season"] == current
    tied = sum(len(r) == len(run) for r in runs)
    first, last = (f"{r['kickoff'].day} {r['kickoff']:%b %Y}" for r in (run[-1], run[0]))
    headline = f"{whose(team['name'])} longest {name}{request._scope}: {plural(len(run), 'match')}, {f'from {first} to {last}' if len(run) > 1 else f'on {last}'}"
    headline += (", and it is still going" if going else "") + (f" (the latest of {tied} runs this long)" if tied > 1 else "")
    return {"headline": headline, "proof": [team_match(r) for r in run], "season": season_range(request._seasons, current)}


def head_to_head(conn, request):
    if not request.team or not request.opponent:
        return {"message": 'Please name two teams, for example "Show the last 5 Liverpool vs Manchester City results".'}
    games = request.games
    pair = [request._named["team"], request._named["opponent"]]
    first, second = pair
    if first["id"] == second["id"]:
        return {"message": "Please name two different teams."}
    rows = db.head_to_head(conn, first["id"], second["id"], games, request.only())
    if not rows and request._scope:
        return nothing(request, db.current_season(conn), f"{first['name']} and {second['name']} have not met")
    if not rows:
        return {"message": f"{first['name']} and {second['name']} have not met in the covered competitions over the last five seasons."}
    wins = {first["id"]: 0, second["id"]: 0}
    draws = 0
    proof = []
    for r in rows:
        away_id = second["id"] if r["home_team_id"] == first["id"] else first["id"]
        home = (r["home_team_id"], r["home"], r["home_score"], r["home_shootout"])
        away = (away_id, r["away"], r["away_score"], r["away_shootout"])
        result = "Draw"
        if home[2] != away[2]:
            winner = max(home, away, key=lambda side: side[2])
            wins[winner[0]] += 1
            result = f"{winner[1]} win"
        else:
            draws += 1
            if home[3] is not None and away[3] is not None:
                winner = max(home, away, key=lambda side: side[3])
                high, low = sorted((home[3], away[3]), reverse=True)
                result = f"Draw ({winner[1]} won {high}-{low} on penalties)"
        proof.append({
            "date": r["kickoff"].date().isoformat(),
            "competition": COMPETITIONS.get(r["competition"], r["competition"]),
            "home": home[1],
            "score": f'{home[2]}-{away[2]}',
            "away": away[1],
            "result": result,
            "url": match_url(r),
        })
    headline = (
        f"{first['name']} {plural(wins[first['id']], 'win')}, {second['name']} {plural(wins[second['id']], 'win')}"
        f" and {plural(draws, 'draw')} in their {'last ' if games else ''}{plural(len(rows), 'meeting')}{request._scope}"
    )
    if games and len(rows) < games and not request._seasons:
        headline += f" (only {len(rows)} in the last five seasons)"
    return with_season(conn, {"headline": headline, "proof": proof}, rows)


def recent_form(player_name, rows, stat, games, where):
    proof = []
    for r in rows:
        goals = int(r["stats"].get("totalGoals", 0))
        assists = int(r["stats"].get("goalAssists", 0))
        proof.append({
            "date": r["kickoff"].date().isoformat(),
            "competition": COMPETITIONS.get(r["competition"], r["competition"]),
            "opponent": r["opponent"] + (" (H)" if r["at_home"] else " (A)"),
            "score": f'{r["goals_for"]}-{r["goals_against"]}',
            "goals": goals,
            "assists": assists,
            "url": match_url(r),
        })
    goals = plural(sum(r["goals"] for r in proof), "goal")
    assists = plural(sum(r["assists"] for r in proof), "assist")
    what = {"goals": goals, "assists": assists, "goals_and_assists": f"{goals} and {assists}"}[stat]
    headline = f"{player_name}: {what} in his last {plural(len(rows), 'game')}{where}"
    if len(rows) < games:
        headline += f" (only {len(rows)} in the last five seasons)"
    return {"headline": headline, "proof": proof}


def top_players(conn, request):
    if request.stat not in ("goals", "assists"):
        return {"message": "Top players works for goals or assists. Try \"Top 5 scorers in the Premier League\"."}
    limit = request.limit
    team = request._named["team"] if request.team else None
    rows = db.top_players(conn, STAT_KEYS[request.stat], limit, team and team["id"], request.only())
    title = team["name"] if team else COMPETITIONS.get(request.competition, "All competitions")
    current = db.current_season(conn)
    if not rows:
        where = f" for {title}" if team else f" in {the(title)}" if request.competition else ""
        return nothing(request, current, f"No {request.stat} recorded{where}")
    proof = [
        {
            "rank": 1 + sum(o["total"] > r["total"] for o in rows),
            "player": r["name"],
            "total": r["total"],
            "url": player_url(r["player_id"]),
        }
        for r in rows
    ]
    headline = f"{title}, most {request.stat}{request._scope}: top {min(limit, len(proof))}"
    if len(proof) > limit:
        headline += f" ({len(proof)} players, as ties at the cut-off are included)"
    # A button is about the leader, who may share his name with another player.
    return {"headline": headline, "proof": proof, "season": season_range(request._seasons, current), "names": {rows[0]["name"]: rows[0]["player_id"]}}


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


def competition_table(conn, request):
    if request.competition not in COMPETITIONS:
        return {"message": "Please name a competition, for example \"Show me the Premier League table\"."}
    name = COMPETITIONS[request.competition]
    table = db.standings(conn, request.competition)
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
    return {
        "headline": f"{name} table",
        "proof": proof,
        "season": season_label(table["season"], db.current_season(conn)),
    }


def game_value(r, stat):
    """A player's stat in one game, or None if the data doesn't have it."""
    return detailed_value(r, DETAILED_STATS[stat][0]) if stat in DETAILED_STATS else sum(counts([r], stat.split("_and_")).values())


def stat_columns(rows, stat):
    """A player's stat added up over the games that have it, with goals and assists as two counts."""
    if stat not in DETAILED_STATS:
        return counts(rows, stat.split("_and_"))
    known = [v for r in rows if (v := game_value(r, stat)) is not None]
    return {rules.stat_name(stat): number(sum(known)) if known else "n/a", "games counted": len(known)}


def unavailable(request, player):
    return {"message": f"{whose(player['name'])} {rules.stat_name(request.stat)} {"isn't" if request.stat in ("xg", "xa") else "aren't"} available{request._scope}."}


def player_by_season(conn, request):
    player, current = request._named["player"], db.current_season(conn)
    rows = db.appearances(conn, player["id"], request.only())
    if not rows:
        return nothing(request, current, f"{player['name']} has no appearances")
    if all(game_value(r, request.stat) is None for r in rows):
        return unavailable(request, player)
    played = {season: {"games": len(found), **stat_columns(found, request.stat)} for season, found in split(request, rows)[1].items()}
    columns = next(iter(played.values()))
    proof = season_lines(request, played, columns, lambda season: player_url(player["id"]))

    def text(r):
        if r["games"] == "n/a":
            return f"{r['season']} n/a"
        partly = f" from {r['games counted']} of {r['games']} games" if 0 < r.get("games counted", 0) < r["games"] else ""
        return f"{r['season']} " + " and ".join(str(r[c]) for c in columns if not c.startswith("games")) + partly

    word = rules.stat_name(request.stat)
    return {"headline": f"{player_label(player)}: {word}{request._scope}: " + ", ".join(map(text, proof)), "proof": proof, "season": season_range(request._seasons, current)}


def rate_ranking(conn, request):
    word, season = rules.stat_name(request.stat), request._seasons[0]
    if season < rules.COVERAGE[request.stat]:
        return {"message": rules.stats_note([request.stat], rules.COVERAGE[request.stat])}
    current = db.current_season(conn)
    top, bottom, flag = db.rate_parts(request.stat)
    counted, per_match = db.QUALIFIED[flag]
    rows = db.rate_ranking(conn, request.stat, request.limit, request.competition, season)
    if not rows:
        return nothing(request, current, f"No player has played enough to be ranked by {word}")
    proof = [{
        "rank": r["pos"], "player": r["player"], "club": r["team"], rules.stat_name(top).replace("+", "and"): number(r["top"]), rules.stat_name(bottom): number(r["bottom"]),
        word: number(r["rate"]), "url": player_url(r["player_id"]),
    } for r in rows]
    leaders = names_list([r["player"] for r in proof if r["rank"] == 1])
    return {
        "headline": f"Best {word}{request._scope}: {leaders} with {proof[0][word]}", "proof": proof, "season": season_range(request._seasons, current),
        "cutoff_note": f"Only players with at least {per_match} {rules.stat_name(counted)} for each match their club has played in the competition.",
        "names": {r["player"]: r["player_id"] for r in rows[:1]},
    }


def big_games(conn, request):
    player, current, stat, least = request._named["player"], db.current_season(conn), request.stat, request.at_least
    rows = db.appearances(conn, player["id"], request.only())
    if not rows:
        return nothing(request, current, f"{player['name']} has no appearances")
    known = [r for r in rows if game_value(r, stat) is not None]
    if not known:
        return unavailable(request, player)
    big = [r for r in known if game_value(r, stat) >= least]
    what = plural(len(big), "hat-trick") if (stat, least) == ("goals", 3) else f"{plural(len(big), 'game')} with {least} or more {rules.stat_name(stat)}"
    out_of = f"from {len(known)} of {len(rows)} games" if len(known) < len(rows) else f"in {plural(len(rows), 'game')}"
    proof = (season_detailed if stat in DETAILED_STATS else season_counts)(request, player["name"], big)[1]
    if len(request._seasons) > 1:
        proof = [{"season": season_name(r["season"]), **p} for r, p in zip(big, proof)]
    return {"headline": f"{player_label(player)}: {what} {out_of}{request._scope}", "proof": proof, "season": season_range(request._seasons, current)}


OPPONENTS = 10


def favourite_opponents(conn, request):
    player, current, stat = request._named["player"], db.current_season(conn), request.stat
    rows = db.appearances(conn, player["id"], request.only())
    if not rows:
        return nothing(request, current, f"{player['name']} has no appearances")
    known = [r for r in rows if game_value(r, stat) is not None]
    if not known:
        return unavailable(request, player)
    faced = {}
    for r in known:
        faced.setdefault(r["opponent_id"], []).append(r)
    totals = {team: total for team, games in faced.items() if (total := sum(game_value(r, stat) for r in games))}
    if not totals:
        return nothing(request, current, f"{player['name']} has no {rules.stat_name(stat)}")
    ranks = {team: 1 + sum(other > total for other in totals.values()) for team, total in totals.items()}
    proof = [{
        "rank": ranks[team], "opponent": faced[team][0]["opponent"], "games": len(faced[team]),
        **{k: v for k, v in stat_columns(faced[team], stat).items() if k != "games counted"}, "url": results_url(team, current),
    } for team in sorted(totals, key=lambda team: (ranks[team], faced[team][0]["opponent"])) if ranks[team] <= OPPONENTS]
    first = names_list([r["opponent"] for r in proof if r["rank"] == 1])
    partly = f" from {len(known)} of {len(rows)} games" if len(known) < len(rows) else ""
    return {
        "headline": f"{player_label(player)}: most {rules.stat_name(stat)}{request._scope}: {number(max(totals.values()))} against {first}{partly}",
        "proof": proof, "season": season_range(request._seasons, current),
    }


SEARCHES = {
    "team_ranking": team_ranking, "team_by_season": team_by_season, "biggest_results": biggest_results, "team_streak": team_streak, "team_comparison": team_comparison,
    "player_by_season": player_by_season, "rate_ranking": rate_ranking, "big_games": big_games, "favourite_opponents": favourite_opponents,
}


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}{'es' if word.endswith('ch') else 's'}"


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
