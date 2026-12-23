import hashlib
import json
import math
import os
import re
from datetime import date, timezone
from decimal import Decimal
from typing import Literal

import anthropic
import psycopg
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from app import db, rules, sql_checks
from app.card import STAT_WORDS, card, computed_card, names_list, the
from app.names import names_in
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
    "player_recent_form": ("Player recent form", ("player", "stat", "games")),
    "player_season_stat": ("Player season stat", ("player", "stat", "competition")),
    "team_recent_form": ("Team recent form", ("team", "games")),
    "team_season_record": ("Team season record", ("team", "competition")),
    "top_players": ("Top players", ("stat", "competition", "limit")),
    "competition_table": ("Competition table", ("competition",)),
    "head_to_head": ("Head-to-head", ("team", "opponent", "games")),
    "player_comparison": ("Player comparison", ("player", "opponent", "stat", "competition")),
}


class Name(BaseModel):
    model_config = ConfigDict(extra="forbid")
    written: str
    usual: str


class Names(BaseModel):
    model_config = ConfigDict(extra="forbid")
    players: list[Name]
    teams: list[Name]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Literal[tuple(VERIFIED) + ("none",)]
    player: str | None
    team: str | None
    opponent: str | None
    stat: Literal["goals", "assists", "goals_and_assists", "xg", "xa", "minutes", "chances_created", "shots", "shots_on_target"] | None
    games: int | None
    competition: Literal[tuple(COMPETITIONS)] | None
    limit: int | None
    rephrasings: list[str] | None = Field(None, exclude=True)
    _found: dict = PrivateAttr(default_factory=dict)
    _others: list = PrivateAttr(default_factory=list)


REWRITE = """You rewrite the latest question sent to a football stats app so that it makes sense on its own, as JSON: "question".

The message is a JSON object with "earlier" (what was asked before and the answer shown, oldest first) and "latest".
If the latest question only makes sense after the earlier ones, write it out in full. Keep every player, team, opponent, competition, season, home or away and ranking size (top 5) that the conversation is still about, unless the latest question changes it. Replace words like "him", "they", "that team" with the name from the earlier questions or answers.
Keep season words as they were asked, such as "last season". If the latest question already makes sense on its own, return it unchanged.
Never answer it, and never add a condition nobody asked for."""

FIND = """You list the players and teams a football stats question names, as JSON: "players" and "teams". Some names are misspelled.
"written" is the name exactly as it is in the question. "usual" is the same name in its usual spelling, such as "halland" and "Haaland", or "Erling Haaland" for "erlin halland". Correct the spelling only. Do not add a first name that is not there, but write out a short name such as "KDB" in full.
A competition, a country or any other word that is not a player or a team is left out."""

PICK = f"""You pick the Verified query that answers a football stats question and fill its blanks, as a JSON request.

The message is a JSON object with "question" and "found". "found" lists the players and teams the question names, each with the records that match it. found.players and found.teams are keyed by the name as written in the question. A player or opponent blank on a player query takes one of the found.players keys; a team or opponent blank on a team query takes one of the found.teams keys. Never copy one of the matching records into a blank. Never put a player in a team blank or a team in a player blank.

The Verified queries are:

player_recent_form: one player's goals, assists, or goals and assists over his last N games.
- player: the player's name exactly as written in the question.
- stat: "goals", "assists" or "goals_and_assists". If the question names no stat, use "goals_and_assists". For minutes played use "minutes", for xG or expected goals "xg", for xA or expected assists "xa", for chances created or key passes "chances_created", for shots "shots" and for shots on target "shots_on_target".
- games: N. If the question gives no number, use 5.
- team, competition and limit: null.

player_season_stat: one player's goals, assists, or goals and assists this season, such as "How many goals has Haaland scored this season?".
- player: the player's name exactly as written in the question.
- stat: "goals", "assists" or, if the question asks for both, "goals_and_assists". If the question names no stat, use "goals". For minutes played use "minutes", for xG or expected goals "xg", for xA or expected assists "xa", for chances created or key passes "chances_created", for shots "shots" and for shots on target "shots_on_target".
- competition: one of the codes below, written as the code, if the question names one. Otherwise null.
- team, games and limit: null.

team_recent_form: one team's results over its last N matches, such as "How has Arsenal performed in their last 5 games?".
- team: the team's name exactly as written in the question.
- games: N. If the question gives no number, use 5.
- player, stat, competition and limit: null.

team_season_record: one team's wins, draws, losses, goals and clean sheets this season, split by competition, such as "What's Barcelona's win/loss record this season?" or "How many clean sheets has Liverpool kept?".
- team: the team's name exactly as written in the question.
- competition: one of the codes below, written as the code, if the question names one. Otherwise null.
- player, stat, games and limit: null.

top_players: the players ranked by goals or assists in one competition this season, such as "Top 5 scorers in the Premier League".
- stat: "goals" for scorers, "assists" for assist providers.
- competition: one of {json.dumps(COMPETITIONS)} (code to name), written as the code. Null if the question names none.
- limit: how many players. If the question gives no number, use 10.
- player, team and games: null.

competition_table: a competition's league table or standings, such as "Show me the Premier League table".
- competition: one of the codes above, written as the code. Null if the question names none.
- player, team, stat, games and limit: null.

head_to_head: the recent matches between two teams, such as "Show the last 5 Liverpool vs Manchester City results".
- team: the first team's name exactly as written in the question.
- opponent: the second team's name exactly as written in the question.
- games: N. If the question gives no number, use 5.
- player, stat, competition and limit: null.

player_comparison: two players' goals, assists, or goals and assists this season side by side, such as "Compare Saka and Foden in goals and assists".
- player: the first player's name exactly as written in the question.
- opponent: the second player's name exactly as written in the question.
- stat: "goals", "assists" or "goals_and_assists". If the question names no stat, use "goals_and_assists".
- competition: one of the codes above, written as the code, if the question names one. Otherwise null.
- team, games and limit: null.

opponent is null for every other query.

If no Verified query fits, the question asks for something a query's blanks can't express (such as "away games only", "against top 6 teams", "since January" or any season but this one), its stat is not one a query lists word for word (big chances, cards, tackles and fouls are not listed, and big chances are not chances), it counts games rather than a stat ("In how many games has he scored?"), or the question names more than two players, the query is "none" with every blank null. "rephrasings" is null too: a question match records could answer, such as "Haaland's goals in away games this season" or "Who has the most goals across all seasons?", is never an opinion, even when no Verified query fits it.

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

The message's "found" lists, for each name in the question, the players (with their club in brackets) and teams it matches in the data. Filter on those full names exactly, without the club, such as player = 'Erling Haaland'. If the brackets give a player_id, filter on that instead of the name. If a name matches several players, return a row for each. For a player not in "found", match the full name with ilike.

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
COULDNT_VERIFY = f"I couldn't verify an answer to that. My data only covers {COVERS}. Try asking it another way."

PROMPT_VERSION = hashlib.sha256((REWRITE + FIND + PICK + COMPUTE + FIX).encode()).hexdigest()[:12]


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
        context["found"] = found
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
        ("Haaland's goals in his last 5 games", {**blank, "query": "player_recent_form", "player": "Haaland", "stat": "goals", "games": 5}),
        ("How has Arsenal performed in their last 5 games?", {**blank, "query": "team_recent_form", "team": "Arsenal", "games": 5}),
        ("Top 5 scorers in the Premier League", {**blank, "query": "top_players", "stat": "goals", "competition": "eng.1", "limit": 5}),
        ("Show me the Premier League table", {**blank, "query": "competition_table", "competition": "eng.1"}),
    ]


def compute_examples(conn):
    synced = db.data_as_of(conn)
    examples = []
    for question, fields in example_requests():
        result = build_answer(conn, Request(**fields), question=question)
        if "message" in result:
            continue
        result.pop("candidates", None)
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


def only_picked(found, name, chosen):
    """The Candidates the visitor picked while typing, or all of them if none was picked."""
    chosen = chosen or {}
    # The AI may write part of the picked name, so any picked id among them counts.
    return [c for c in found if c["id"] == chosen.get(name)] or [c for c in found if c["id"] in chosen.values()] or found


def chosen_picks(conn, request, chosen):
    find = db.find_teams if request.query in TEAM_QUERIES else db.find_players
    named = {slot: getattr(request, slot) for slot in ("player", "opponent", "team") if chosen and getattr(request, slot)}
    matches = {slot: only_picked(find(conn, name), name, chosen) for slot, name in named.items()}
    return {slot: found[0]["id"] for slot, found in matches.items() if len(found) == 1}


def in_full(client, question, earlier):
    """The question as one that stands on its own. The one typed comes back if only marks or capitals differ."""
    sent = {"earlier": earlier, "latest": question}
    text = ask_ai(client, REWRITE, json.dumps(sent, ensure_ascii=False), Rewritten).question.strip()
    words = lambda t: re.findall(r"\w+", t.casefold())
    return question if words(text) == words(question) else text


def interpret(conn, question, client=None, chosen=None):
    client = client or ai_client()
    named, usual = find_names(conn, question, client)
    players, others = likely_found(conn, named["players"][:4], usual, chosen)
    teams = {n: [c["name"] for c in only_picked(db.find_teams(conn, usual.get(n, n)), usual.get(n, n), chosen)[:5]] for n in named["teams"][:4]}
    sent = {"question": question, "found": {"players": players, "teams": teams}}
    request = ask_ai(client, PICK, json.dumps(sent), Request)
    written = {name: k for names in sent["found"].values() for k, records in names.items() for r in records for name in (r, r.split(" (")[0]) if name not in names}
    request = request.model_copy(update={f: usual.get(name := written.get(getattr(request, f), getattr(request, f)), name) for f in ("player", "opponent", "team")})
    request._found = {k: v for k, v in sent["found"].items() if v}
    request._others = [g for g in others if not teams.get(g["slot"])]
    return request


def find_names(conn, question, client):
    """The players and teams named, as written, and the usual spelling of any that only the AI recognised."""
    named, unsure = names_in(conn, question)
    usual = {}
    if unsure:
        read = ask_ai(client, FIND, question, Names)
        for kind in named:
            for name in getattr(read, kind):
                read_as = set(db.name_words(name.written))
                if any(read_as <= set(db.name_words(n)) for n in named["players"] + named["teams"]):
                    continue
                # A longer name beats the part code found, even if it is not in the data: "Wayne Rooney" is not another Wayne.
                for k in named:
                    named[k] = [n for n in named[k] if not set(db.name_words(n)) < read_as]
                named[kind].append(name.written)
                usual[name.written] = name.usual
    return named, usual


def likely_found(conn, names, usual, chosen):
    """The players each name most likely means, as the AI is told, and the other Candidates where one was chosen for the visitor."""
    labels, others = {}, []
    for name in names:
        spelled = usual.get(name, name)
        ranked = best_known_first(db.find_players(conn, spelled), spelled)
        found = [c for _, c in ranked]
        likely = only_picked(found, spelled, chosen)
        if likely is found and found and len(best := likely_players(ranked)) == 1:
            likely = best
        same_name = [c["name"] for c in found]
        labels[name] = [player_label(c, same_name.count(c["name"]) > 1) for c in likely[:5]]
        if len(likely) == 1 and len(found) > 1:
            others.append({"slot": spelled, "options": options([c for c in found if c["id"] != likely[0]["id"]])})
    return labels, others


def options(rows):
    return [{k: c[k] for k in ("id", "name", "club") if k in c} for c in rows[:20]]


CLEARLY_AHEAD = 2


def best_known_first(found, name):
    """Players with every typed word whole in their name come before partial matches."""
    words = set(db.name_words(name))
    whole = lambda c: words <= set(db.name_words(c["name"]))
    return sorted(((whole(c), c) for c in found), key=lambda w: (not w[0], -w[1]["fame"]))


def likely_players(ranked):
    """The player a partial name most likely means, or the Active ones when two are about as well known."""
    first, *rest = best = [c for whole, c in ranked if whole == ranked[0][0]]
    if not rest or first["fame"] >= CLEARLY_AHEAD * rest[0]["fame"]:
        return [first]
    return [c for c in best if c["active"]]


def choose(conn, kind, name, picks, slot):
    find = db.find_players if kind == "player" else db.find_teams
    found = find(conn, name)
    if not found:
        return None, [], {"message": f'No {kind} called "{name}" has played in the covered competitions over the last five seasons.'}
    pick = (picks or {}).get(slot)
    if kind == "player":
        ranked = best_known_first(found, name)
        likely = likely_players(ranked)
        found = [c for _, c in ranked]
    else:
        likely = found if len(found) == 1 else [c for c in found if c["active"]]
    chosen = [c for c in found if c["id"] == pick] or likely
    if len(chosen) != 1:
        message = f'More than one {kind} matches "{name}". Pick the one you meant.'
        return None, [], {"message": message, "candidates": [{"slot": slot, "options": options(found)}]}
    others = [c for c in found if c["id"] != chosen[0]["id"]]
    return chosen[0], [{"slot": slot, "options": options(others)}] if others else [], None


def with_candidates(result, alternatives):
    if alternatives and "message" not in result:
        result["candidates"] = alternatives
    return result


def player_label(player, with_id=False):
    return f'{player["name"]} ({player["club"]}{f", player_id {player['id']}" if with_id else ""})'


DEFAULT_STAT = {"player_recent_form": "goals_and_assists", "player_comparison": "goals_and_assists"}
TEAM_QUERIES = ("team_recent_form", "team_season_record", "head_to_head")


def another_way(conn, request, question):
    word = rules.everyday_word(question)
    if word and (request.query == "none" or "stat" in VERIFIED[request.query][1] and request.stat != word[1]):
        return True
    if request.query in ("top_players", "player_comparison") and request.stat not in (None, "goals", "assists") \
            and (request.query, request.stat) != ("player_comparison", "goals_and_assists"):
        return True
    if (request.query == "none" or request.query == "top_players" and not request.stat) and not re.search(r"\b(?:will|should|could)\b", question, re.I):
        return any(re.search(rf"\b{re.escape(rules.stat_name(c))}\b", question, re.I) for c in db.MATCH_STATS)
    current = db.current_season(conn)
    return request.query != "none" and bool((rules.asked_seasons(question, current) or {current}) - {current})


def verified_assumptions(request, question, season):
    blanks = VERIFIED[request.query][1]
    numbers = numbers_in(question)
    default_stat = request.stat == DEFAULT_STAT.get(request.query, "goals") and not re.search(r"goal|scor|assist|g\+a", question, re.I)
    word = rules.everyday_word(question)
    return [label for label in (
        "games" not in blanks and not rules.asked_seasons(question, 0) and f"Season: {season}",
        "competition" in blanks and not request.competition and "All competitions",
        "games" in blanks and request.games == 5 and "5" not in numbers and f"Last 5 {'matches' if request.query in TEAM_QUERIES else 'games'}",
        "limit" in blanks and request.limit == 10 and "10" not in numbers and "Top 10",
        "stat" in blanks and default_stat and f"Stat: {STAT_WORDS.get(request.stat, request.stat)}",
        word and word[1] == request.stat and rules.word_label(word),
    ) if label]


def build_answer(conn, request, picks=None, question=""):
    request = request.model_copy(update={
        "games": min(max(request.games or 5, 1), 50),
        "limit": min(max(request.limit or 10, 1), 50),
        "stat": request.stat or DEFAULT_STAT.get(request.query),
    })
    result = run_query(conn, request, picks)
    if "headline" in result:
        result["answer_type"] = "verified"
        result["read_as"] = read_as(conn, request, picks)
        result["assumptions"] = verified_assumptions(request, question, result.get("season"))
        result["summary"] = summary(request, result["proof"])
        result["card"] = card(request, result, question)
    return result


def read_as(conn, request, picks):
    label, blanks = VERIFIED[request.query]
    team = request.query in TEAM_QUERIES
    parts = []
    for blank in blanks:
        value = getattr(request, blank)
        if blank in ("player", "team", "opponent"):
            chosen = choose(conn, "team" if team else "player", value, picks, blank)[0]
            parts.append(chosen["name"] if team else player_label(chosen))
        elif blank == "stat":
            parts.append(STAT_WORDS.get(value, value))
        elif blank == "competition":
            parts.append(COMPETITIONS.get(value, "all competitions"))
        elif blank == "games":
            parts.append(f"last {plural(value, 'match' if team else 'game')}")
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
        return f"Played in the {names_list([r['competition'] for r in rows if r['competition'] != 'All competitions'])}."
    totals = {r["player"]: r for r in rows}
    if len(totals) != 2:
        return None
    one, two = totals.values()
    parts = [f"level on {s}" if one[s] == two[s] else f"{max(one, two, key=lambda r: r[s])['player']} has more {s}" for s in ("goals", "assists") if s in first]
    text = "; ".join(parts) + "."
    return text[0].upper() + text[1:]


def run_query(conn, request, picks):
    if request.query == "top_players":
        return top_players(conn, request)
    if request.query == "team_recent_form" and request.team:
        return team_recent_form(conn, request, picks)
    if request.query == "team_season_record" and request.team:
        return team_season_record(conn, request, picks)
    if request.query == "competition_table":
        return competition_table(conn, request)
    if request.query == "player_season_stat" and request.player:
        return player_season_stat(conn, request, picks)
    if request.query == "head_to_head":
        return head_to_head(conn, request, picks)
    if request.query == "player_comparison":
        return player_comparison(conn, request, picks)
    if request.query == "none" and len(request.rephrasings or []) >= 2:
        return {"message": OPINION, "rephrasings": request.rephrasings[:2]}
    if request.query != "player_recent_form" or not request.player:
        return {"message": UNSUPPORTED}
    games = request.games
    stat = request.stat
    player, alternatives, failure = choose(conn, "player", request.player, picks, "player")
    if failure:
        return failure
    rows = db.recent_appearances(conn, player["id"], games)
    if stat in DETAILED_STATS:
        result = recent_detailed(player_label(player), rows, stat, games)
        if rows and rows[-1]["season"] < rules.COVERAGE[stat]:
            result["coverage_note"] = rules.stats_note([stat], rules.COVERAGE[stat])
    else:
        result = recent_form(player_label(player), rows, stat, games)
    return with_candidates(with_season(conn, result, rows), alternatives)


def with_season(conn, result, rows):
    if rows:
        result["season"] = season_label(rows[0]["season"], db.current_season(conn))
        if rows[-1]["season"] != rows[0]["season"]:
            result["season"] = f'{season_name(rows[-1]["season"])} to {result["season"]}'
    return result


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
        "url": f'https://www.espn.com/soccer/match/_/gameId/{r["match_id"]}',
    }


def recent_detailed(player_name, rows, stat, games):
    key, label, column = DETAILED_STATS[stat]
    proof = [detailed_proof(r, key, column) for r in rows]
    known = [v for v in (detailed_value(r, key) for r in rows) if v is not None]
    if not known:
        headline = f"{player_name}: {label} is n/a for his last {plural(len(rows), 'game')}"
    elif len(known) < len(rows):
        headline = f"{player_name}: {number(sum(known))} {label} from {len(known)} of his last {len(rows)} games"
    else:
        headline = f"{player_name}: {number(sum(known))} {label} in his last {plural(len(rows), 'game')}"
    if len(rows) < games:
        headline += f" (only {len(rows)} in the last five seasons)"
    return {"headline": headline, "proof": proof}


def season_detailed(name, rows, stat, where, current):
    key, label, column = DETAILED_STATS[stat]
    proof = [detailed_proof(r, key, column) for r in rows]
    totals = {}
    for r in rows:
        competition = COMPETITIONS.get(r["competition"], r["competition"])
        totals.setdefault(competition, [])
        if detailed_value(r, key) is not None:
            totals[competition].append(detailed_value(r, key))
    known = sum(len(v) for v in totals.values())
    if not known:
        headline = f"{name}: {label} is n/a this season{where}"
    else:
        coverage = f" from {known} of {len(rows)} games" if known < len(rows) else ""
        headline = f"{name}: {number(sum(sum(v) for v in totals.values()))} {label}{coverage} this season{where}"
        if len(totals) > 1:
            split = [(c, totals[c]) for c in COMPETITIONS.values() if c in totals]
            headline += " (" + ", ".join(f"{number(sum(v)) if v else 'n/a'} {c}" for c, v in split) + ")"
    return {"headline": headline, "proof": proof, "season": season_label(current, current)}


def player_season_stat(conn, request, picks):
    if request.stat not in ("goals", "assists", "goals_and_assists", *DETAILED_STATS):
        return {"message": "Season totals work for goals or assists, and for minutes, xG, xA, chances created and shots. Try \"How many goals has Haaland scored this season?\"."}
    player, alternatives, failure = choose(conn, "player", request.player, picks, "player")
    if failure:
        return failure
    current = db.current_season(conn)
    competition = request.competition if request.competition in COMPETITIONS else None
    rows = db.season_appearances(conn, player["id"], current, competition)
    where = f" in the {COMPETITIONS[competition]}" if competition else ""
    if not rows:
        return {"message": f"{player['name']} has no appearances{where} this season yet."}
    if request.stat in DETAILED_STATS:
        return with_candidates(season_detailed(player_label(player), rows, request.stat, where, current), alternatives)
    keys = {"goals": "totalGoals", "assists": "goalAssists"}
    stats = ("goals", "assists") if request.stat == "goals_and_assists" else (request.stat,)
    totals = {}
    proof = []
    for r in rows:
        counts = {s: int(r["stats"].get(keys[s], 0)) for s in stats}
        name = COMPETITIONS.get(r["competition"], r["competition"])
        so_far = totals.setdefault(name, dict.fromkeys(stats, 0))
        for s in stats:
            so_far[s] += counts[s]
        proof.append({
            "date": r["kickoff"].date().isoformat(),
            "competition": name,
            "opponent": r["opponent"] + (" (H)" if r["at_home"] else " (A)"),
            "score": f'{r["goals_for"]}-{r["goals_against"]}',
            **counts,
            "url": f'https://www.espn.com/soccer/match/_/gameId/{r["match_id"]}',
        })
    worded = lambda counts: " and ".join(plural(counts[s], s[:-1]) for s in stats)
    headline = f"{player_label(player)}: {worded({s: sum(t[s] for t in totals.values()) for s in stats})} this season{where}"
    if len(totals) > 1:
        split = [(c, totals[c]) for c in COMPETITIONS.values() if c in totals]
        headline += " (" + ", ".join(f"{worded(t) if len(stats) > 1 else t[stats[0]]} {c}" for c, t in split) + ")"
    return with_candidates({"headline": headline, "proof": proof, "season": season_label(current, current)}, alternatives)


def player_comparison(conn, request, picks):
    if not request.player or not request.opponent:
        return {"message": 'Please name two players, for example "Compare Saka and Foden in goals and assists".'}
    if request.stat not in (None, "goals", "assists", "goals_and_assists"):
        return {"message": "Comparisons work for goals, assists, or goals and assists. Try \"Compare Saka and Foden in goals and assists\"."}
    pair = []
    alternatives = []
    for slot, name in (("player", request.player), ("opponent", request.opponent)):
        player, others, failure = choose(conn, "player", name, picks, slot)
        if failure:
            return failure
        pair.append(player)
        alternatives += others
    if pair[0]["id"] == pair[1]["id"]:
        return {"message": "Please name two different players."}
    stat = request.stat
    stats = ("goals", "assists") if stat == "goals_and_assists" else (stat,)
    keys = {"goals": "totalGoals", "assists": "goalAssists"}
    current = db.current_season(conn)
    competition = request.competition if request.competition in COMPETITIONS else None
    where = f" in the {COMPETITIONS[competition]}" if competition else ""
    proof = []
    parts = []
    for player in pair:
        rows = db.season_appearances(conn, player["id"], current, competition)
        split = {}
        for r in rows:
            name = COMPETITIONS.get(r["competition"], r["competition"])
            counts = split.setdefault(name, dict.fromkeys(stats, 0))
            for s in stats:
                counts[s] += int(r["stats"].get(keys[s], 0))
        url = f'https://www.espn.com/soccer/player/_/id/{player["id"]}'
        ordered = [(c, split[c]) for c in COMPETITIONS.values() if c in split]
        for name, counts in ordered:
            proof.append({"player": player["name"], "competition": name, **counts, "url": url})
        totals = {s: sum(c[s] for _, c in ordered) for s in stats}
        if len(ordered) > 1:
            proof.append({"player": player["name"], "competition": "All competitions", **totals, "url": url})
        what = " and ".join(plural(totals[s], s[:-1]) for s in stats)
        parts.append(f'{player_label(player)}: {what}')
    return with_candidates({"headline": "; ".join(parts) + f" this season{where}", "proof": proof, "season": season_label(current, current)}, alternatives)


def team_recent_form(conn, request, picks):
    games = request.games
    team, alternatives, failure = choose(conn, "team", request.team, picks, "team")
    if failure:
        return failure
    rows = db.recent_team_matches(conn, team["id"], games)
    proof = []
    for r in rows:
        result = "Win" if r["goals_for"] > r["goals_against"] else "Loss" if r["goals_for"] < r["goals_against"] else "Draw"
        if r["shootout_for"] is not None and r["shootout_against"] is not None:
            won = "won" if r["shootout_for"] > r["shootout_against"] else "lost"
            high, low = sorted((r["shootout_for"], r["shootout_against"]), reverse=True)
            result = f"Draw ({won} {high}-{low} on penalties)"
        proof.append({
            "date": r["kickoff"].date().isoformat(),
            "competition": COMPETITIONS.get(r["competition"], r["competition"]),
            "opponent": r["opponent"],
            "venue": "Home" if r["at_home"] else "Away",
            "score": f'{r["goals_for"]}-{r["goals_against"]}',
            "result": result,
            "url": f'https://www.espn.com/soccer/match/_/gameId/{r["match_id"]}',
        })
    counts = [sum(p["result"].startswith(k) for p in proof) for k in ("Win", "Draw", "Loss")]
    record = f'{plural(counts[0], "win")}, {plural(counts[1], "draw")} and {counts[2]} {"loss" if counts[2] == 1 else "losses"}'
    headline = f"{team['name']}: {record} in their last {plural(len(rows), 'match')}"
    if len(rows) < games:
        headline += f" (only {len(rows)} in the last five seasons)"
    return with_candidates(with_season(conn, {"headline": headline, "proof": proof}, rows), alternatives)


def team_season_record(conn, request, picks):
    team, alternatives, failure = choose(conn, "team", request.team, picks, "team")
    if failure:
        return failure
    competition = request.competition if request.competition in COMPETITIONS else None
    where = f" in {the(COMPETITIONS[competition])}" if competition else ""
    rows = db.team_season_record(conn, team["id"], competition)
    if not rows:
        return {"message": f"{team['name']} has no matches{where or ' recorded'} this season yet."}
    keys = ("played", "won", "drawn", "lost", "goals_for", "goals_against", "clean_sheets")
    total = {k: sum(r[k] for r in rows) for k in keys}
    base = f'https://www.espn.com/soccer/team/results/_/id/{team["id"]}'

    def line(name, r, url):
        return {
            "competition": name,
            "played": r["played"],
            "won": r["won"],
            "drawn": r["drawn"],
            "lost": r["lost"],
            "goals for": r["goals_for"],
            "goals against": r["goals_against"],
            "clean sheets": r["clean_sheets"],
            "url": url,
        }

    proof = [line(COMPETITIONS.get(r["competition"], r["competition"]), r, f'{base}/league/{r["competition"]}') for r in rows]
    if len(rows) > 1:
        proof.append(line("All competitions", total, base))
    losses = "loss" if total["lost"] == 1 else "losses"
    headline = (
        f'{team["name"]}: {plural(total["won"], "win")}, {plural(total["drawn"], "draw")} and {total["lost"]} {losses}, '
        f'{plural(total["goals_for"], "goal")} for and {total["goals_against"]} against, '
        f'{plural(total["clean_sheets"], "clean sheet")}{where}'
    )
    current = db.current_season(conn)
    return with_candidates({"headline": headline, "proof": proof, "season": season_label(current, current)}, alternatives)


def head_to_head(conn, request, picks):
    if not request.team or not request.opponent:
        return {"message": 'Please name two teams, for example "Show the last 5 Liverpool vs Manchester City results".'}
    games = request.games
    pair = []
    alternatives = []
    for slot, name in (("team", request.team), ("opponent", request.opponent)):
        team, others, failure = choose(conn, "team", name, picks, slot)
        if failure:
            return failure
        pair.append(team)
        alternatives += others
    first, second = pair
    if first["id"] == second["id"]:
        return {"message": "Please name two different teams."}
    rows = db.head_to_head(conn, first["id"], second["id"], games)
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
            "url": f'https://www.espn.com/soccer/match/_/gameId/{r["match_id"]}',
        })
    headline = (
        f"{first['name']} {plural(wins[first['id']], 'win')}, {second['name']} {plural(wins[second['id']], 'win')}"
        f" and {plural(draws, 'draw')} in their last {plural(len(rows), 'meeting')}"
    )
    if len(rows) < games:
        headline += f" (only {len(rows)} in the last five seasons)"
    return with_candidates(with_season(conn, {"headline": headline, "proof": proof}, rows), alternatives)


def recent_form(player_name, rows, stat, games):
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
            "url": f'https://www.espn.com/soccer/match/_/gameId/{r["match_id"]}',
        })
    goals = plural(sum(r["goals"] for r in proof), "goal")
    assists = plural(sum(r["assists"] for r in proof), "assist")
    what = {"goals": goals, "assists": assists, "goals_and_assists": f"{goals} and {assists}"}[stat]
    headline = f"{player_name}: {what} in his last {plural(len(rows), 'game')}"
    if len(rows) < games:
        headline += f" (only {len(rows)} in the last five seasons)"
    return {"headline": headline, "proof": proof}


def top_players(conn, request):
    if request.stat not in ("goals", "assists"):
        return {"message": "Top players works for goals or assists. Try \"Top 5 scorers in the Premier League\"."}
    if request.competition not in COMPETITIONS:
        return {"message": "Please name a competition, for example \"Top 5 scorers in the Premier League\"."}
    limit = request.limit
    key = {"goals": "totalGoals", "assists": "goalAssists"}[request.stat]
    rows = db.top_players(conn, request.competition, key, limit)
    name = COMPETITIONS[request.competition]
    if not rows:
        return {"message": f"No {request.stat} recorded in {name} this season yet."}
    proof = [
        {
            "rank": 1 + sum(o["total"] > r["total"] for o in rows),
            "player": r["name"],
            "total": r["total"],
            "url": f'https://www.espn.com/soccer/player/_/id/{r["player_id"]}',
        }
        for r in rows
    ]
    headline = f"{name}, most {request.stat} this season: top {min(limit, len(proof))}"
    if len(proof) > limit:
        headline += f" ({len(proof)} players, as ties at the cut-off are included)"
    current = db.current_season(conn)
    return {"headline": headline, "proof": proof, "season": season_label(current, current)}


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
