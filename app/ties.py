"""Ties for first place in a Computed Answer. Code counts who shares it and, if that is more than three, writes the sentence and picks the three."""
import re
from dataclasses import dataclass
from decimal import Decimal

import psycopg
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app import db, names
from app.ai_db import ROW_LIMIT
from app.card import names_list, short_date, the
from app.rules import season_name, stat_unit
from app.sql_checks import MATCH, TEAM_GOALS, Query, columns_in, ranked_column, same_for_both
from app.verified.shared import COMPETITIONS, MOST_NAMED

THINGS = {"player": "players", "team": "clubs", "opponent": "clubs", "season": "seasons", "competition": "competitions"}
# What a sentence may call them, next to how many they are.
CALLED = {"player": {"players", "scorers", "goalscorers", "men"}, "team": {"teams", "clubs", "sides"}, "opponent": {"teams", "clubs", "sides", "opponents"},
          "season": {"seasons", "times"}, "competition": {"competitions", "leagues"},
          "game": {"games", "matches", "times", "occasions", "performances", "hat-tricks"}}
SHARING = {"share", "shared", "are", "were", "have", "tied", "tie", "level", "joint", "way"}
# What a sentence about one can say next for it to be true of many, and how it is then written.
VERBS = {"has": "have", "leads": "lead", "holds": "hold", "shares": "share", "tops": "top",
         **{w: w for w in ("had", "have", "lead", "led", "hold", "held", "share", "scored", "recorded", "made", "won", "kept", "with")}}
ONE_ONLY = re.compile(r"\b(?:his|her|he|she|one of|among|along(?:side)?|only|alone|outright|other)\b", re.I)


@dataclass
class Tie:
    rows: list  # The tied rows, in the order they are named.
    total: int
    who: str | None  # The column that says who or what is tied.
    occasion: str | None  # "game" or "season" if one player can be in several rows.
    unit: str
    scope: str
    order: str | None  # What the first three are.
    by_people: bool  # Whether the AI's sentence is about who, and not the games or seasons.
    listed: bool  # Whether the query returned all it found, as a list does, and didn't pick out the top.

    def __post_init__(self):
        rows = {}
        for i, r in enumerate(self.rows if self.who else []):
            # Without games or seasons each row is somebody else, also if two share a name.
            rows.setdefault((self.who == "player" and r.get("player_id") or r[self.who]) if self.occasion else i, r)
        self.people = [self.name(r) for r in rows.values()]
        # The rows stop at the limit, so beyond it only the games can be counted.
        self.by_people = bool(self.who) and (not self.occasion or self.by_people and len(self.people) > 1 and self.total == len(self.rows))
        self.count = len(self.people) if self.by_people and self.occasion else self.total
        self.things = THINGS.get(self.who, "results") if self.by_people else f"{self.occasion}s"
        self.many = self.count > MOST_NAMED

    def name(self, row):
        value = row[self.who]
        return season_name(value) if self.who == "season" and isinstance(value, int) else COMPETITIONS.get(value, str(value))

    def label(self, row):
        """One of the games or seasons, such as "Ann Bee against PSV on 4 May 2024"."""
        day = row.get("its_date") or row.get("match_date")
        return " ".join(filter(None, (
            self.who and len(self.people) > 1 and self.name(row),
            self.occasion == "game" and row.get("opponent") and f"against {row['opponent']}",
            self.occasion == "game" and hasattr(day, "strftime") and f"on {short_date(day)}",
            self.occasion == "season" and f"in {season_name(row['season'])}",
        )))

    def counted(self, n, word):
        """Whether "n players", "n games" or "n share" is what code counts."""
        people = self.total if not self.occasion else len(self.people)
        return n > 1 and (n == people and word in CALLED.get(self.who, ()) or n == self.total and word in CALLED.get(self.occasion, ())
                          or n in (people, self.total) and word in SHARING)

    def named(self, text):
        return [p for p in self.people if p in text]

    def names_all(self, text):
        return len(self.named(text)) == len(self.people) > 0

    def leaves_out(self, text):
        """Whether a sentence names some of two or three but not all."""
        return not self.many and 0 < len(self.named(text)) < len(self.people)

    def sentence(self, headline, fine, says_how_many):
        """The first sentence when many are tied: the AI's if it is true of all of them, or else code's."""
        if (len(self.people) == 1 or not self.named(headline)) and self.same_for_all(headline) and fine(headline):
            return headline if says_how_many(headline) else f"{headline.rstrip('.')}. {self.count} {self.things} are level"
        if self.by_people and (swapped := self.swapped(headline)) and fine(swapped):
            return swapped
        value = f" on {self.unit}" if self.unit else " at the top"
        return f"{self.count} {self.things} are level{value}{' in a game' if self.by_people and self.occasion == 'game' and self.unit else ''}{self.scope}"

    def same_for_all(self, text):
        """Whether each value the text quotes is from the first row, and the same in all the tied ones."""
        return all(i == "1" and len({str(r.get(c)) for r in self.rows}) == 1 for i, c in re.findall(r"\{(\d+)\.(\w+)\}", text))

    def swapped(self, headline):
        """The AI's sentence with how many there are in place of the one it named."""
        one = rf"\{{\d+\.{self.who}\}}"
        found = re.fullmatch(rf"((?:.*(?::|\bby) )?){one}(?:(?:,? and |, ){one})*(?: (\w+)\b(.*)|([,.]?.*))", headline)
        if not found or ONE_ONLY.search(headline):
            return None
        before, verb, after, end = found.groups()
        if verb and (verb := {"is": "are", "was": "were"}.get(verb, "") if re.match(r" (?:tied|level|joint)\b", after) else VERBS.get(verb, "")):
            text = f"{self.count} {self.things} {verb}{after}"
        elif found[2] is None and before:
            text = f"{self.count} {self.things}{end}"
        else:
            return None
        return before + text if self.same_for_all(before + text) else None

    def first_three(self, shown):
        return f"{f'The three {self.order}' if self.order else 'Three of them'} are {names_list(shown)}."

    def more(self, headline, text):
        """What code adds after the sentence. "text" is the sentence with its values filled in."""
        if self.many:
            shown = self.people[:MOST_NAMED] if self.by_people else [self.label(r) for r in self.rows[:MOST_NAMED]]
            return self.first_three(shown) if all(shown) and len(set(shown)) == MOST_NAMED else ""
        added = [f"{names_list(self.people)} are level."] if len(self.people) > 1 and not self.named(text) else []
        quoted = {i for i, c in re.findall(r"\{(\d+)\.(\w+)\}", headline) if c in ("opponent", "match_date", "season")}
        if self.occasion and self.total > max(len(self.people), 1) and len(quoted) < self.total:
            shown = [self.label(r) for r in self.rows[:MOST_NAMED]]
            told = all(shown) and len(set(shown)) == len(shown)
            added.append(f"It happened in {self.total} {self.occasion}s" + (
                "." if not told else f": {names_list(shown)}." if self.total <= MOST_NAMED else f". {self.first_three(shown)}"))
        return " ".join(added)


def find(conn, sql, raw, headline, probe):
    """The rows, with all that are tied for first if the query's limit left some out, and the Tie if there is one.
    What is ranked comes from the query, and whether the fan asked who comes from the AI's headline, never from the question's words."""
    try:
        query = Query(sql)
        column, key = ranked_first(query, list(raw[0]) if raw else [])
        split = query.outer.expression.args.get("offset") or any(w.args.get("partition_by") for e in query.shown for w in e.find_all(exp.Window))
        distinct = query.outer.expression.args.get("distinct")
        if not column or split or distinct and distinct.args.get("on"):
            return raw, None
        best = 1 if column == "rank" else raw[0][column]
        tied = [r for r in raw if r[column] == best]
        if not tied or not isinstance(best, (int, float, Decimal)):
            return raw, None
        games = query.level(query.outer) == "match" and not (distinct and not MATCH & set(raw[0]))
        full = len(raw) >= (query.limit() or ROW_LIMIT)
        listed = not full and column != "rank" and highest(query) != key
        cut = full and len(tied) == len(raw)
        total, undated = len(tied), games and "match_date" not in raw[0]
        if cut or undated and len(tied) > 1:
            for dated in (True, False) if undated else (False,):
                try:
                    found = probe(all_tied(query, column, best, dated, "match_date" in raw[0]))
                except psycopg.Error:
                    continue
                if found:
                    tied, total = found, found[0]["its_total"]
                    if len(found) > len(raw):
                        raw = [{k: v for k, v in r.items() if k in raw[0]} for r in found]
                break
        scope = narrowed_to(query)
    except SqlglotError:
        return raw, None
    who = next((c for c in ("player", "team") if c in tied[0]), None) if games else who_varies(tied)
    # Players sorted by their team's goals are those of one match, and don't share a record.
    if not games and not who or games and who == "player" and key is not None and columns_in(key) and columns_in(key) <= TEAM_GOALS:
        return raw, None
    if games and who != "player" and key is not None and same_for_both(key):
        # Such a match can have a row for each of its teams.
        once = list({r.get("match_id") or (r.get("its_date") or r.get("match_date"), frozenset((r.get("team"), r.get("opponent")))): r for r in reversed(tied)}.values())[::-1] \
            if "match_id" in tied[0] or "opponent" in tied[0] else tied
        tied, total = once, total * len(once) // len(tied)
    if total < 2:
        return raw, None
    days = [r.get("its_date") or r.get("match_date") for r in tied]
    # Those of one game, or one day, can't be told apart by how recent they are.
    games = games and not (who and None not in days and len(set(days)) == 1)
    order, occasion = None, "game" if games else None
    if games:
        if None not in days:
            tied, order = sorted(tied, key=lambda r: str(r.get("its_date") or r.get("match_date")), reverse=True), "most recent"
    elif who == "season":
        tied, order = sorted(tied, key=lambda r: r["season"], reverse=True), "most recent"
    elif who in ("player", "team", "opponent"):
        occasion = "season" if len({r["season"] for r in tied if r.get("season")}) > 1 else None
        place = names.fame(conn, "players" if who == "player" else "teams")
        tied, order = sorted(tied, key=lambda r: min(place(r.get(f"{who}_id")), place(r[who]))), "best known"
    quoted = {c for _, c in re.findall(r"\{(\d+)\.(\w+)\}", headline)}
    return raw, Tie(tied, total, who, occasion, unit_of(column, key, best), scope, order, who in quoted and not quoted & {"opponent", "season", *MATCH}, listed)


def highest(query):
    """What a query sets equal to the highest or lowest there is, or None."""
    return next((query.expand(test.this, query.outer) for test in query.conditions(query.outer)
                 if isinstance(test, exp.EQ) and isinstance(test.expression, exp.Subquery) and test.expression.find(exp.Max, exp.Min)), None)


def ranked_first(query, shown):
    """The column whose best value puts a row first, and what it is worked out from."""
    key, column = ranked_column(query, shown)
    if key or column:
        return (column if not key or key[0] == 0 else None), key and key[1]
    key = highest(query)
    return next((name for name, e in zip(shown, query.shown) if e == key), None), key


def all_tied(query, column, best, dated, has_date):
    """The query for every row tied for first, newest first if they are games, with how many there are."""
    select = query.outer.expression.copy()
    select.set("limit", None)
    select.set("order", None)
    if dated:
        day = exp.column("match_date")
        select.select(exp.alias_(exp.Max(this=day) if select.args.get("group") else day, "its_date"), copy=False)
    newest = " order by its_date desc" if dated else " order by match_date desc" if has_date else ""
    return f"select *, count(*) over () as its_total from ({select.sql('postgres')}) t where {exp.to_identifier(column, quoted=True).sql('postgres')} = {best}{newest}"


def who_varies(tied):
    columns = [c for c in THINGS if c in tied[0]] + [c for c, v in tied[0].items() if isinstance(v, str) and c not in THINGS and not c.endswith("_id")]
    return next((c for c in columns if len({r[c] for r in tied}) > 1), next(iter(columns), None))


def unit_of(column, key, best):
    """The value they share, with what it counts."""
    if column == "rank":
        return ""
    value = f"{{1.{column}}}"
    read = columns_in(key) if isinstance(key, (exp.Column, exp.Sum, exp.Max, exp.Min)) else ()
    stat = next(iter(read)) if len(read) == 1 else None
    if stat in {*db.MATCH_STATS, *db.RATIOS, "apps", *(f"{c}_per90" for c in db.PER90)}:
        word = stat_unit(stat, best)
        return f"{value}% {word.removesuffix(' %')}" if word.endswith(" %") else f"{value} {word}"
    return f"{value} ({column.replace('_', ' ')})" if len(column) > 2 else value


def narrowed_to(query):
    """The one club, opponent or competition a query is about, in words."""
    found = {}
    for scope in query.scopes:
        for test in query.tests(scope):
            if isinstance(test, exp.EQ) and isinstance(test.expression, exp.Literal) and isinstance(column := query.expand(test.this, scope), exp.Column):
                found.setdefault(column.name, set()).add(test.expression.name)
    one = {c: next(iter(v)) for c, v in found.items() if len(v) == 1}
    return "".join((
        f" for {one['team']}" if "team" in one else "", f" against {one['opponent']}" if "opponent" in one else "",
        f" in {the(COMPETITIONS[one['competition']])}" if one.get("competition") in COMPETITIONS else ""))
