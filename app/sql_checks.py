import re

import psycopg
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope
from sqlglot.optimizer.simplify import simplify

from app import db

LABELS = {"player_id", "player", "team_id", "team", "match_id", "competition", "season", "match_date", "at_home", "opponent", "started"}
SCOPING = {"competition", "season", "team_id", "team"}
MATCHES, SEASONS = "player_matches_ai", "player_seasons_ai"
SCHEMA = {
    MATCHES: {c: "text" for c in [*LABELS, "goals_for", "goals_against", *db.MATCH_STATS]},
    SEASONS: {c: "text" for c in [
        "player_id", "player", "team_id", "team", "competition", "season", "apps", "starts", "detailed_apps", "team_matches",
        *db.MATCH_STATS, *(f"{c}_per90" for c in db.PER90), *db.RATIOS, *db.QUALIFIED]},
}
GAMES = {"apps", "detailed_apps", "team_matches", "starts"}
FLAG_FOR = {**{stat: flag for flag, (stat, _) in db.QUALIFIED.items()}, "passes": "qualified_minutes"}
RATES = {
    **{f"{c}_per90": ({"qualified_minutes"}, {*expr.split(" + "), "minutes"}) for c, expr in db.PER90.items()},
    **{c: ({FLAG_FOR[bottom]}, {top, bottom}) for c, (top, bottom, _) in db.RATIOS.items()},
}
UNITS = {"minutes": "min", "shots": "shots", "shots_on_target": "shots on target"}
NESTED = (exp.Window, exp.Subquery, exp.Select)
MAX_MATCH_MINUTES = 130
MAX_SEASON_MATCHES = 70
MAX_ROWS = 20

NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 1)}
TOP_N = re.compile(
    r"^\W*(?:(?:show|give|list|name|tell|who|what|which|find|rank|are|is|were|me|us|the)\W+)*top (\d+|" + "|".join(NUMBERS) + r")\b"
    r"(?!\s+(?:\w+\s+){0,2}(?:leagues?|competitions?|teams?|clubs?|sides?|seasons?)\b)", re.I)
SPLIT = re.compile(r"\b(?:each|every)\b|\b(?:by|per) (?:season|league|competition|team|club|month|opponent)\b", re.I)
SUPERLATIVE = re.compile(r"^\W*(?:who|which player)\b.*\b(?:most(?! recent)|best|highest|fewest|lowest|worst|least)\b", re.I)
BY_SEASON = re.compile(r"\b(?:season by season|by season|each season)\b", re.I)
OWN_CUTOFF = re.compile(r"qualif|regular|minimum|at least", re.I)
NAMED_SEASON = re.compile(r"\b(20\d\d)\s?[/-]\s?(?:20)?\d\d\b")
SEASON_LIMITS = re.compile(r"\b(?:before|after|until|except|excluding|without)\b", re.I)
OTHER_TIMES = re.compile(
    r"\b(?:seasons|career|ever|all[- ]time|history|since|between|first|last|past|previous|recent|latest|record|days?|weeks?|months?|years?"
    r"|(?:a|an|single|one|each|every|per|by|best|worst|which|what) season|season by|today|yesterday|20\d\d"
    r"|january|february|march|april|may|june|july|august|september|october|november|december)\b", re.I)


def asked_seasons(question, previous, current, covered):
    for text in (question, previous):
        named = {int(y) for y in NAMED_SEASON.findall(text)}
        if re.search(r"\b(?:last|previous) season\b", text, re.I):
            named.add(current - 1)
        if re.search(r"\b(?:this|current) season\b", text, re.I):
            named.add(current)
        if named:
            return None if SEASON_LIMITS.search(text) or not named <= set(covered) else named
        if OTHER_TIMES.search(text):
            return None
    return {current}


def is_measure(e):
    return any(isinstance(n, (exp.Count, exp.Window)) or isinstance(n, exp.Column) and n.name not in LABELS for n in e.walk())


def columns_in(e):
    return {c.name for c in e.find_all(exp.Column)}


def conjuncts(e):
    e = e.unnest()
    return conjuncts(e.left) + conjuncts(e.right) if isinstance(e, exp.And) else [e]


def rates(e):
    found = []
    for n in e.walk(prune=lambda n: isinstance(n, NESTED)):
        if isinstance(n, exp.Column) and n.name in RATES:
            found.append(RATES[n.name])
        elif isinstance(n, exp.Avg) and any(c.table == MATCHES and c.name not in LABELS for c in n.find_all(exp.Column)):
            found.append((set(db.QUALIFIED), columns_in(n) - LABELS | {"apps"}))
        elif isinstance(n, exp.Div):
            below = [b for b in n.expression.walk(prune=lambda b: isinstance(b, NESTED))]
            names = {b.name for b in below if isinstance(b, exp.Column)} - LABELS
            counted = any(isinstance(b, exp.Count) for b in below)
            if names or counted:
                flags = {FLAG_FOR[c] for c in names if c in FLAG_FOR} or set(db.QUALIFIED)
                inputs = (columns_in(n) - LABELS - GAMES - set(RATES)) | ({"apps"} if counted or names & GAMES else set())
                found.append((flags, inputs))
    return found


class Query:
    def __init__(self, sql):
        self.root = qualify(sqlglot.parse_one(sql, dialect="postgres"), schema=SCHEMA, dialect="postgres",
                            quote_identifiers=False, validate_qualify_columns=False)
        self.scopes = traverse_scope(self.root)
        self.outer = self.scopes[-1]

    def projection(self, scope, name):
        while isinstance(scope.expression, exp.SetOperation):
            scope = scope.set_operation_scopes[0]
        return next(((e.unalias(), scope) for e in scope.expression.selects if e.alias_or_name == name), (None, scope))

    def expand(self, node, scope):
        def swap(c):
            if not isinstance(c, exp.Column):
                return c
            source = scope.sources.get(c.table)
            if isinstance(source, exp.Table):
                return exp.column(c.name, table=source.name)
            if c.table and not isinstance(source, Scope):
                return c
            inner, origin = self.projection(source or scope, c.name)
            if inner is None or not c.table and any(not i.table for i in inner.find_all(exp.Column)):
                return c
            inner = self.expand(inner, origin)
            return exp.Literal.number(1) if c.table and is_measure(inner) and self.level(source) == "other" else inner
        return node.transform(swap)

    def projections(self):
        if not isinstance(self.outer.expression, exp.Select):
            return []
        return [(e.alias_or_name, self.expand(e.unalias(), self.outer)) for e in self.outer.expression.selects]

    def rows_level(self, scope):
        levels = set()
        for _, source in scope.selected_sources.values():
            if isinstance(source, Scope):
                levels.add(self.level(source))
            else:
                levels.add("match" if source.name == MATCHES else "player")
        return next((v for v in ("match", "player") if v in levels), "other")

    def level(self, scope):
        if isinstance(scope.expression, exp.SetOperation):
            return self.level(scope.set_operation_scopes[0])
        group = scope.expression.args.get("group")
        if group:
            names = set().union(*(columns_in(self.expand(g, scope)) for g in group.expressions))
            return "match" if names & {"match_id", "match_date"} else "player" if names & {"player", "player_id"} else "other"
        if any(a.find_ancestor(exp.Window, exp.Select) is scope.expression for e in scope.expression.selects for a in e.find_all(exp.AggFunc)):
            return "other"
        return self.rows_level(scope)

    def lead(self, order, scope):
        for i, o in enumerate(order.expressions if order else []):
            key = self.expand(o.this, scope)
            window = key.find(exp.Window)
            inside = window and self.lead(window.args.get("order"), scope)
            if inside:
                return i, inside[1]
            if is_measure(key):
                return i, key
        return None

    def windows(self, scope):
        return [] if isinstance(scope.expression, exp.SetOperation) else list(scope.find_all(exp.Window))

    def ranking_keys(self, scope):
        orders = [scope.expression.args.get("order"), *(w.args.get("order") for w in self.windows(scope))]
        return [found[1] for found in (self.lead(o, scope) for o in orders) if found]

    def extremes(self, scope):
        if isinstance(scope.expression, exp.SetOperation):
            return []
        return [self.expand(a.this, scope) for a in scope.find_all(exp.Max, exp.Min)]

    def rate_rankings(self):
        for scope in self.scopes:
            keys = self.ranking_keys(scope) if self.level(scope) == "player" else []
            if not isinstance(scope.expression, exp.SetOperation) and self.rows_level(scope) == "player":
                keys += self.extremes(scope)
            found = [r for k in keys for r in rates(k)]
            if found and not self.names_players(scope):
                yield scope, found

    def conditions(self, scope):
        clauses = [scope.expression.args.get(k) for k in ("where", "having")]
        found = [c.this for c in clauses if c] + [j.args["on"] for j in scope.expression.args.get("joins") or [] if j.args.get("on") and not j.side]
        return [c for e in found for c in conjuncts(e)]

    def inner_scopes(self, scope):
        outer_joined = {j.this.alias_or_name for j in scope.expression.args.get("joins") or [] if j.side}
        for name, (_, source) in scope.selected_sources.items():
            if isinstance(source, Scope) and name not in outer_joined:
                if any(self.projection(source, c)[0] is not None for c in ("player", "player_id")):
                    yield source

    def member_scope(self, condition):
        if isinstance(condition, exp.In) and condition.args.get("query") and columns_in(condition.this) & {"player", "player_id"}:
            wanted = condition.args["query"].unnest()
        elif isinstance(condition, exp.Exists):
            wanted = condition.this.unnest()
        else:
            return None
        return next((s for s in self.scopes if s.expression is wanted), None)

    def filtered(self, scope, test):
        if isinstance(scope.expression, exp.SetOperation):
            return scope if all(self.filtered(s, test) for s in scope.set_operation_scopes) else None
        for condition in self.conditions(scope):
            members = self.member_scope(condition)
            found = self.filtered(members, test) if members else scope if test(self.expand(condition, scope)) else None
            if found:
                return found
        return scope if any(self.filtered(s, test) for s in self.inner_scopes(scope)) else None

    def names_players(self, scope):
        def names(e):
            return (columns_in(e) and columns_in(e) <= {"player", "player_id"} and e.find(exp.Literal)
                    and not e.find(exp.Not, exp.NEQ, exp.Select))
        return self.filtered(scope, names)

    def qualified_by(self, scope, flags):
        def qualifies(e):
            e = e.this if isinstance(e, exp.Coalesce) else e
            return (columns_in(e) & flags and not e.find(exp.Not, exp.NEQ, exp.Or, exp.Null)
                    and all(b.this for b in e.find_all(exp.Boolean)))
        return self.filtered(scope, qualifies)

    def scoping(self, scope):
        if isinstance(scope.expression, exp.SetOperation):
            return None
        found = []
        for condition in self.conditions(scope):
            if self.member_scope(condition):
                continue
            e = self.expand(condition, scope)
            names = columns_in(e)
            if names & SCOPING:
                if not names <= SCOPING or e.find(exp.Select):
                    return None
                found.append(e.transform(lambda n: exp.column(n.name) if isinstance(n, exp.Column) else n).sql("postgres"))
        for source in self.inner_scopes(scope):
            inner = self.scoping(source)
            if inner is None:
                return None
            found += inner
        return found

    def cutoff_scoping(self, scope, flag):
        anchor = self.qualified_by(scope, {flag})
        inside = self.scoping(anchor)
        if inside is None or anchor is scope:
            return inside
        member = anchor.expression.find_ancestor(exp.In)
        shared = columns_in(member.this) if member else set()
        shared |= {c for c in SCOPING if f"{c} = {c}" in inside}
        outside = self.scoping(scope) if shared & SCOPING else []
        return None if outside is None else inside + [w for w in outside if columns_in(sqlglot.parse_one(w, dialect="postgres")) <= shared]

    def seasons(self, covered):
        found, clear = set(), True
        for c in self.root.find_all(exp.EQ, exp.In, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between):
            column = c.this.find(exp.Column)
            others = c.expressions if isinstance(c, exp.In) else [c.args["low"], c.args["high"]] if isinstance(c, exp.Between) else [c.expression]
            if isinstance(c, exp.EQ) and isinstance(c.expression, exp.Column) and not column:
                column, others = c.expression, [c.this]
            if column is None or column.name != "season" or any(isinstance(o, exp.Column) and o.name == "season" for o in others):
                continue
            values = [simplify(o.copy()) for o in others]
            if not values or not all(isinstance(v, exp.Literal) and v.this.isdigit() for v in values):
                clear = False
                continue
            values = [int(v.this) for v in values]
            tests = {
                exp.GT: lambda s: s > values[0], exp.GTE: lambda s: s >= values[0],
                exp.LT: lambda s: s < values[0], exp.LTE: lambda s: s <= values[0],
                exp.Between: lambda s: values[0] <= s <= values[-1],
            }
            test = tests.get(type(c))
            found |= {s for s in covered if test(s)} if test else set(values)
        return found, clear

    def with_ties(self):
        changed = False
        for scope in self.scopes:
            if self.names_players(scope):
                continue
            select = scope.expression
            limit, order = select.args.get("limit"), select.args.get("order")
            count = limit_count(select)
            found = self.lead(order, scope)
            numbered = [(w, self.lead(w.args.get("order"), scope)) for w in self.windows(scope) if isinstance(w.this, exp.RowNumber)
                        and not set().union(*(columns_in(self.expand(p, scope)) for p in w.args.get("partition_by") or [])) & {"player", "player_id"}]
            if found and count and not select.args.get("offset") and "with ties" not in limit.sql("postgres").lower():
                order.set("expressions", order.expressions[:found[0] + 1])
                select.set("limit", sqlglot.parse_one(f"select 1 order by 1 fetch first {count} rows with ties", dialect="postgres").args["limit"])
                changed = True
            for window, key in numbered:
                if key:
                    window.args["order"].set("expressions", window.args["order"].expressions[:key[0] + 1])
                    window.set("this", exp.Rank())
                    changed = True
        return self.root.sql("postgres") if changed else None


def limit_count(select):
    limit = select.args.get("limit")
    count = limit and (limit.args.get("count") if isinstance(limit, exp.Fetch) else limit.expression)
    return int(count.this) if isinstance(count, exp.Literal) else None


def bare(e):
    while isinstance(e, (exp.Cast, exp.Round, exp.Coalesce, exp.Paren)):
        e = e.this
    return e


def is_sum_of(e, names):
    e = bare(e)
    e = bare(e.this) if isinstance(e, exp.Sum) else e
    return isinstance(e, exp.Column) and e.name in names


def numeric(value):
    return value is not None and not isinstance(value, (bool, str)) and hasattr(value, "__float__")


def season_problem(query, raw, question, previous, current, covered):
    asked = asked_seasons(question, previous, current, covered)
    used, clear = query.seasons(covered)
    if asked is None or not clear:
        return None
    used = used or {int(r["season"]) for r in raw if str(r.get("season")).isdigit()}
    if not used and "match_date" in columns_in(query.root):
        return None
    named = asked != {current} or re.search(r"\b(?:this|current) season\b", question, re.I)
    if used == asked or named and asked <= used:
        return None
    if len(asked) == 1:
        return f"The question is about one season. Filter with season = {min(asked)}."
    return f"The question is about the seasons {', '.join(map(str, sorted(asked)))}. Use all of them."


def rate_problems(query, rankings, shown, question):
    problems = []
    for scope, found in rankings:
        for flags, _ in found:
            if not query.qualified_by(scope, flags):
                flag = next(f for f in db.QUALIFIED if f in flags)
                problems.append(f"This ranks players by a rate, so rank only qualified players: add {flag} to the where clause of the query that "
                                f"ranks. From player_matches_ai, use player_id in (select player_id from player_seasons_ai where {flag} and the same season and competition).")
    if rankings and shown and query.level(query.outer) == "player":
        plain = [e for _, e in shown if not rates(e) and not isinstance(e, exp.Window)]
        have = set().union(*(columns_in(e) for e in plain))
        if have & GAMES or any(e.find(exp.Count) for e in plain):
            have.add("apps")
        inputs = set().union(*(i for _, found in rankings for _, i in found))
        missing = [c for c, ok in (
            ("rank (from rank() over (order by the rate))", any(n == "rank" and e.find(exp.Window) for n, e in shown)),
            ("player", any("player" in columns_in(e) and not is_measure(e) for _, e in shown)),
            *((c, c in have) for c in sorted(inputs)),
            ("the rate", any(rates(e) for _, e in shown)),
        ) if not ok]
        if missing:
            problems.append(f"A ranking by a rate returns rank, player, the numbers the rate comes from and the rate. Add: {', '.join(missing)}.")
    if not rankings and not OWN_CUTOFF.search(question) and query.level(query.outer) == "player":
        key = query.lead(query.outer.expression.args.get("order"), query.outer)
        if key and not rates(key[1]) and query.qualified_by(query.outer, set(db.QUALIFIED)):
            problems.append("A ranking by a total counts every player: remove the qualified filter.")
    return problems


def shape_problem(query, raw, shown, question):
    top = TOP_N.search(question)
    if top and not SPLIT.search(question):
        n = int(top[1]) if top[1].isdigit() else NUMBERS[top[1].lower()]
        limit = limit_count(query.outer.expression)
        if limit and limit < n:
            return f"The question asks for the top {n}, but the query returns only {limit}."
        if len(raw) > n:
            key = query.lead(query.outer.expression.args.get("order"), query.outer)
            column = key and next((name for name, e in shown if e == key[1]), None)
            if not key or column and raw[n - 1][column] != raw[-1][column]:
                return f"The question asks for the top {n}. Order by the number asked about and use fetch first {n} rows with ties."
    if SUPERLATIVE.search(question) and len(raw) > 1 and not query.names_players(query.outer):
        if not any(query.ranking_keys(s) or query.extremes(s) for s in query.scopes):
            return "The question asks who has the most or least of something. Order the rows by that number, best answer first."
    if BY_SEASON.search(question) and shown and "season" not in raw[0] and not any("season" in columns_in(e) for _, e in shown):
        return "The question asks for each season. Return one row per season, with a season column."
    return None


def duplicate_problem(query, raw, shown):
    outer = query.outer
    if len(raw) < 2 or not shown or query.level(outer) != "player":
        return None
    labels = [name for name, e in shown if not is_measure(e)]
    if not any(columns_in(e) & {"player", "player_id"} for name, e in shown if name in labels) and not query.names_players(outer):
        return None
    keys = [tuple(r[c] for c in labels) for r in raw]
    if len(set(keys)) == len(keys):
        return None
    return "A player is in more than one row. Add up his rows with group by player_id, player, or return the column that tells them apart (competition, season or team)."


def bounds_problem(query, raw, shown, covered):
    level = query.level(query.outer) if shown else "other"
    named = shown and query.names_players(query.outer)
    games = next((n for n, e in shown if is_sum_of(e, {"apps", "detailed_apps"}) or isinstance(bare(e), exp.Count) and query.rows_level(query.outer) == "match"), None)
    seasons = len(query.seasons(covered)[0]) or 5
    for name, e in shown:
        values = [(r[name], r) for r in raw if numeric(r[name])]
        if re.search(r"pct|percent", name, re.I) and not e.find(exp.Sub) and any(not 0 <= v <= 100 for v, _ in values):
            return f"{name} is outside 0 to 100, which is impossible. Check the joins and the sum."
        if is_sum_of(e, {"minutes"}):
            def most(r):
                if level == "match":
                    return MAX_MATCH_MINUTES if isinstance(bare(e), exp.Column) else float("inf")
                if (level == "player" or named) and games and numeric(r[games]):
                    return MAX_MATCH_MINUTES * r[games]
                return MAX_MATCH_MINUTES * MAX_SEASON_MATCHES * seasons if level == "player" or named else float("inf")
            if any(v > most(r) for v, r in values):
                return f"{name} is more than about 120 minutes a match, which is impossible. Check that a join does not repeat rows."
    return None


def check_query(sql, raw, question, previous, current, covered, probe):
    try:
        query = Query(sql)
        rankings = list(query.rate_rankings())
        shown = query.projections()
        if [n for n, _ in shown] != list(raw[0]):
            shown = list(zip(raw[0], (e for _, e in shown))) if len(shown) == len(raw[0]) else []
        problems = [
            season_problem(query, raw, question, previous, current, covered),
            *rate_problems(query, rankings, shown, question),
            shape_problem(query, raw, shown, question),
            duplicate_problem(query, raw, shown),
            bounds_problem(query, raw, shown, covered),
        ]
        note = None if any(problems) else cutoff_note(query, rankings, probe)
        tied = query.with_ties()
    except SqlglotError:
        return "The query could not be checked. Write a simpler SELECT.", None
    try:
        if tied and len(probe(tied)) > len(raw):
            problems.append("The limit drops players who are tied with the last row. Order by the ranked number only and use fetch first n rows with ties, or rank() instead of row_number().")
    except psycopg.Error:
        pass
    return " ".join(dict.fromkeys(p for p in problems if p)) or None, note


def cutoff_note(query, rankings, probe):
    notes = []
    for scope, found in rankings:
        for flags, _ in found:
            flag = next(f for f in db.QUALIFIED if f in flags and query.qualified_by(scope, {f}))
            stat, per_game = db.QUALIFIED[flag]
            unit = UNITS[stat]
            where = query.cutoff_scoping(scope, flag)
            row = None
            if where is not None:
                try:
                    row = probe(
                        f"select count(distinct player_id) as players, count(distinct player_id) filter (where {flag}) as qualified, "
                        f"ceil({per_game} * min(team_matches)) as low, ceil({per_game} * max(team_matches)) as high "
                        f"from {SEASONS} where {' and '.join(f'({w})' for w in where) or 'true'}")[0]
                except psycopg.Error:
                    pass
            if row and row["qualified"]:
                span = f"{row['low']:g}" if row["low"] == row["high"] else f"{row['low']:g} to {row['high']:g}"
                notes.append(f"Qualified: {span}+ {unit} ({per_game} per squad game). {row['qualified']} of {row['players']} players.")
            else:
                notes.append(f"Qualified: {per_game}+ {unit} per squad game.")
    return " ".join(dict.fromkeys(notes)) or None


def trimmed(rows):
    if len(rows) <= MAX_ROWS or not isinstance(rows[0].get("rank"), int):
        return rows
    return [r for r in rows if r["rank"] <= MAX_ROWS] or rows[:MAX_ROWS]
