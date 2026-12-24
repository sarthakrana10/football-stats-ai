import re
from decimal import Decimal

import psycopg
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.simplify import simplify
from sqlglot.optimizer.scope import Scope, traverse_scope

from app import db, rules

LABELS = {"player_id", "player", "team_id", "team", "match_id", "competition", "season", "match_date", "at_home", "opponent", "started"}
PLAYER, SCOPING, GAMES = {"player", "player_id"}, {"competition", "season", "team_id", "team"}, {"apps", "detailed_apps", "team_matches", "starts"}
MATCHES, SEASONS = "player_matches_ai", "player_seasons_ai"
FLAG_FOR = {**{stat: flag for flag, (stat, _) in db.QUALIFIED.items()}, "passes": "qualified_minutes"}
MATCH, TEAM_GOALS = {"match_id", "match_date"}, {"goals_for", "goals_against"}
RATES = {**{f"{c}_per90": ("qualified_minutes", {*expr.split(" + "), "minutes"}) for c, expr in db.PER90.items()},
         **{c: (FLAG_FOR[bottom], {top, bottom}) for c, (top, bottom, _) in db.RATIOS.items()}}
SCHEMA = {view: dict.fromkeys(columns, "text") for view, columns in {
    MATCHES: [*LABELS, "goals_for", "goals_against", *db.MATCH_STATS],
    SEASONS: [*LABELS - {"match_id", "match_date", "at_home", "opponent", "started"}, *GAMES, *db.MATCH_STATS, *RATES, *db.QUALIFIED]}.items()}
UNITS = {"minutes": "min", "shots": "shots", "shots_on_target": "shots on target"}
MAX_ROWS = 20
NAME_ALL_TIED = 5
TOP_N = re.compile(r"^(?:show me |who are )?(?:the )?top (\d+)\b(?! (?:leagues|teams|clubs))(?!.*\b(?:each|every|(?:by|per) (?:season|league|competition|team|club))\b)", re.I)
SUPERLATIVE = re.compile(r"\b(?:most|best|highest|top|fewest|least|lowest|worst|longest|shortest|biggest|largest|greatest)\b(?! recent)", re.I)
# A season filter that is more than "season = 2026".
OTHER_SEASONS = re.compile(r"\bseason\s*(?:<|>|!|(?:not\s+)?(?:in|between)\b|=(?!\s*\d{4}\b(?!\s*[-+])))", re.I)
WHO_MOST = re.compile(r"^(?:who|which player)\b.*\b(?:most|best|highest|fewest|lowest|worst)\b(?! recent)", re.I)


def is_measure(e):
    return e.find(exp.Count, exp.Window) is not None or not columns_in(e) <= LABELS


def columns_in(e):
    return {c.name for c in e.find_all(exp.Column)}


def is_member_test(e):
    return isinstance(e, exp.In) and e.args.get("query") is not None and bool(columns_in(e.this) & PLAYER)


def rates(e):
    found = []
    for n in e.walk(prune=lambda n: isinstance(n, (exp.Window, exp.Select))):
        if isinstance(n, exp.Column) and n.name in RATES:
            found.append(RATES[n.name])
        elif isinstance(n, exp.Avg) and any(c.table == MATCHES for c in n.find_all(exp.Column)):
            found.append(("qualified_minutes", columns_in(n) - LABELS | {"apps"}))
        elif isinstance(n, exp.Div):
            below = list(n.expression.walk(prune=lambda b: isinstance(b, (exp.Window, exp.Select))))
            names = {b.name for b in below if isinstance(b, exp.Column)} - LABELS
            counted = any(isinstance(b, exp.Count) for b in below)
            if names or counted:
                flag = next((FLAG_FOR[c] for c in ("shots", "shots_on_target") if c in names), "qualified_minutes")
                found.append((flag, columns_in(n) - LABELS - GAMES - set(RATES) | ({"apps"} if counted or names & GAMES else set())))
    return found


def season_allowed(condition, season):
    """Whether a condition on nothing but the season lets this one through. One that can't be worked out does."""
    def filled_in(n):
        if isinstance(n, exp.Column):
            return exp.Literal.number(season)
        if isinstance(n, exp.In) and n.expressions:
            return exp.or_(*(exp.EQ(this=filled_in(n.this), expression=v) for v in n.expressions))
        return n
    return simplify(condition.transform(filled_in)) != exp.false()


class Query:
    def __init__(self, sql):
        self.root = qualify(sqlglot.parse_one(sql, dialect="postgres"), schema=SCHEMA, dialect="postgres",
                            quote_identifiers=False, validate_qualify_columns=False)
        if self.root.find(exp.SetOperation) or not isinstance(self.root, exp.Select):
            raise SqlglotError("not one SELECT")
        self.scopes = traverse_scope(self.root)
        self.outer = self.scopes[-1]
        self.shown = [self.expand(e.unalias(), self.outer) for e in self.outer.expression.selects]

    def expand(self, node, scope):
        def swap(c):
            source = isinstance(c, exp.Column) and (scope.sources.get(c.table) if c.table else scope)
            if isinstance(source, exp.Table):
                return exp.column(c.name, table=source.name)
            if not isinstance(source, Scope):
                return c
            inner = next((e.unalias() for e in source.expression.selects if e.alias_or_name == c.name), None)
            if inner is None or any(not i.table for i in inner.find_all(exp.Column)):
                return c
            inner = self.expand(inner, source)
            return exp.Literal.number(1) if c.table and is_measure(inner) and self.level(source) == "other" else inner
        return node.transform(swap)

    def rows_level(self, scope):
        levels = [self.level(s) if isinstance(s, Scope) else "match" if s.name == MATCHES else "player" for _, s in scope.selected_sources.values()]
        return "match" if "match" in levels else "player" if "player" in levels else "other"

    def level(self, scope):
        if group := scope.expression.args.get("group"):
            names = set().union(*(columns_in(self.expand(g, scope)) for g in group.expressions))
            return "match" if names & MATCH else "player" if names & PLAYER else "other"
        if any(a.find_ancestor(exp.Window, exp.Select) is scope.expression for e in scope.expression.selects for a in e.find_all(exp.AggFunc)):
            return "other"
        return self.rows_level(scope)

    def lead(self, order, scope):
        for i, o in enumerate(order.expressions if order else []):
            key = self.expand(o.this, scope)
            window = key.find(exp.Window)
            inside = window and self.lead(window.args.get("order"), scope)
            if inside or is_measure(key):
                return i, inside[1] if inside else key
        return None

    def ranking_keys(self, scope):
        found = [self.lead(e.args.get("order"), scope) for e in (scope.expression, *scope.find_all(exp.Window))]
        return [f[1] for f in found if f]

    def conditions(self, scope):
        where = scope.expression.args.get("where")
        return list(where.this.flatten()) if where and isinstance(where.this, exp.And) else [where.this] if where else []

    def filtered(self, scope, test):
        for condition in self.conditions(scope):
            if is_member_test(condition):
                members = next(s for s in self.scopes if s.expression is condition.args["query"].unnest())
                if found := self.filtered(members, test):
                    return found
            elif test(self.expand(condition, scope)):
                return scope
        inner = [s for _, s in scope.selected_sources.values() if isinstance(s, Scope) and {e.alias_or_name for e in s.expression.selects} & PLAYER]
        return next((found for s in inner if (found := self.filtered(s, test))), None)

    def names_players(self, scope):
        return self.filtered(scope, lambda e: columns_in(e) and columns_in(e) <= PLAYER and e.find(exp.Literal) and not e.find(exp.Not, exp.NEQ, exp.Select))

    def qualified_by(self, scope, flags):
        def test(e):
            e = e.this if isinstance(e, (exp.Is, exp.EQ)) and isinstance(e.expression, exp.Boolean) and e.expression.this else e
            return isinstance(e, exp.Column) and e.name in flags
        return self.filtered(scope, test)

    def rate_rankings(self):
        for scope in self.scopes:
            keys = self.ranking_keys(scope) if self.level(scope) == "player" else []
            if self.rows_level(scope) == "player":
                keys += [self.expand(a.this, scope) for a in scope.find_all(exp.Max, exp.Min)]
            for rate in [r for k in keys for r in rates(k)] if not self.names_players(scope) else []:
                yield scope, *rate

    def scoping(self, scope):
        found = [self.expand(c, scope) for c in self.conditions(scope) if not is_member_test(c)]
        return {e.transform(lambda n: exp.column(n.name) if isinstance(n, exp.Column) else n).sql("postgres") if columns_in(e) <= SCOPING and not e.find(exp.Select) else None
                for e in found if columns_in(e) & SCOPING}

    def limit(self, scope=None):
        limit = (scope or self.outer).expression.args.get("limit")
        count = limit and limit.args.get("count", limit.args.get("expression"))
        return int(count.this) if isinstance(count, exp.Literal) else None

    def labels(self, expressions, scope):
        return set().union(*(columns_in(self.expand(e, scope)) for e in expressions))

    def tests(self, scope):
        """The conditions of a scope, with those of its joins."""
        joins = [c for j in scope.expression.args.get("joins") or [] if (on := j.args.get("on")) for c in (on.flatten() if isinstance(on, exp.And) else [on])]
        return [c.unnest() for c in (*self.conditions(scope), *joins)]

    def seasons_read(self, scope, covered):
        """The seasons whose rows a scope can read. Two sources side by side count together, as when two seasons are compared."""
        read = set()
        tests = [t for t in self.tests(scope) if self.labels([t], scope) == {"season"} and not t.find(exp.Select)]
        for alias, (_, source) in scope.selected_sources.items():
            inside = self.seasons_read(source, covered) if isinstance(source, Scope) else covered if source.name in SCHEMA else ()
            own = [t for t in tests if {c.table for c in t.find_all(exp.Column)} == {alias}]
            read |= {s for s in inside if all(season_allowed(t, s) for t in own)}
        for inner in scope.subquery_scopes:
            if not inner.expression.find_ancestor(exp.Where, exp.Join, exp.Having):
                read |= self.seasons_read(inner, covered)
        return read

    def several_players(self, scope):
        """The sources of a scope that are not limited to one player."""
        loose = {a for a, (_, s) in scope.selected_sources.items() if not isinstance(s, Scope) or self.limit(s) != 1 and self.several_players(s)}
        tests = self.tests(scope)
        for _ in list(loose):
            for test in tests:
                if isinstance(test, (exp.EQ, exp.Like, exp.ILike)):
                    sides = [(test.this, test.expression), (test.expression, test.this)]
                elif isinstance(test, exp.In) and test.args.get("query"):
                    members = next(s for s in self.scopes if s.expression is test.args["query"].unnest())
                    sides = [] if self.limit(members) != 1 and self.several_players(members) else [(test.this, None)]
                else:
                    sides = [(test.this, None)] if isinstance(test, exp.In) and len(test.expressions) == 1 else []
                for side, other in sides:
                    tables = {c.table for c in side.find_all(exp.Column)}
                    others = {c.table for c in other.find_all(exp.Column)} if other and not other.find(exp.Select) else set()
                    if len(tables) == 1 and not side.find(exp.Select) and self.labels([side], scope) <= PLAYER and not others & loose:
                        loose -= tables
        return loose

    def repeats_matches(self, scope):
        """Whether a scope reads a row for each of several players in a match."""
        return any(isinstance(s, Scope) and self.gives_player_rows(s) or isinstance(s, exp.Table) and s.name == MATCHES
                   for s in (scope.selected_sources[a][1] for a in self.several_players(scope)))

    def gives_player_rows(self, scope):
        select, group, distinct = scope.expression, scope.expression.args.get("group"), scope.expression.args.get("distinct")
        if not self.repeats_matches(scope) or not group and self.totals(scope):
            return False
        if any(self.labels(w.args.get("partition_by") or [], scope) & MATCH and not self.labels(w.args.get("partition_by"), scope) & PLAYER
               for w in scope.find_all(exp.Window) if isinstance(w.this, exp.RowNumber)):
            return False
        on = distinct and distinct.args.get("on")
        keys = group.expressions if group else on.expressions if on else [e.unalias() for e in select.selects] if distinct else None
        return keys is None or bool((by := self.labels(keys, scope)) & MATCH and by & PLAYER)

    def totals(self, scope):
        return [a for e in scope.expression.selects for a in e.find_all(exp.AggFunc) if a.find_ancestor(exp.Window, exp.Select) is scope.expression]

    def counts_matches_twice(self):
        """Whether a count of rows, or a sum or average of team goals, takes a match once for each player in it."""
        for scope in self.scopes:
            if not self.repeats_matches(scope):
                continue
            group = scope.expression.args.get("group")
            for total in scope.find_all(exp.Count, exp.Sum, exp.Avg):
                holder = total.parent if isinstance(total.parent, exp.Filter) else total
                window = holder.parent if isinstance(holder.parent, exp.Window) and holder.arg_key == "this" else None
                if window and (group or self.totals(scope)):
                    continue
                by = self.labels((window.args.get("partition_by") or []) if window else group.expressions if group else [], scope)
                distinct = isinstance(total.this, exp.Distinct)
                if by & PLAYER or distinct and isinstance(total, exp.Count):
                    continue
                if isinstance(total, exp.Count):
                    wrong = not by & MATCH
                else:
                    value = self.expand(total.this, scope).copy()
                    for branch in value.find_all(exp.If):
                        branch.set("this", exp.true())
                    added = columns_in(value)
                    if by & MATCH:
                        wrong = isinstance(total, exp.Sum) and not distinct and added & TEAM_GOALS
                    else:
                        wrong = added & TEAM_GOALS or added <= LABELS - {"started"}
                if wrong:
                    return True
        return False

    def with_ties(self):
        select, order, limit = self.outer.expression, self.outer.expression.args.get("order"), self.limit()
        found = self.lead(order, self.outer)
        if not found or not limit or select.args.get("offset") or self.names_players(self.outer):
            return None
        order.set("expressions", order.expressions[:found[0] + 1])
        select.set("limit", None)
        return f"{self.root.sql('postgres')} fetch first {limit} rows with ties"


def seasons_read(sql, covered):
    """The Covered seasons a query reads, or None if that can't be told, such as when it filters on dates."""
    try:
        query = Query(sql)
        if any("match_date" in query.labels([t], s) for s in query.scopes for t in query.tests(s)):
            return None
        return query.seasons_read(query.outer, covered) or None
    except SqlglotError:
        if not re.search(r"\bseason\b|match_date", sql, re.I):
            return set(covered)
        return None if OTHER_SEASONS.search(sql) else {int(s) for s in re.findall(r"\bseason\s*=\s*(\d{4})\b", sql, re.I)} or None


def season_problem(sql, seasons, question, meant, named, current, covered):
    """What is wrong with the seasons a query covers. "meant" is None if the question doesn't say which it means in a way code can check,
    and "named" is false if it names none."""
    first = first_season(sql)
    if meant is None:
        narrowed = rules.ALL_TIME.search(question) and seasons == {current} and first < current
        return "The question covers every season. Remove the season filter." if narrowed else None
    if not meant <= set(covered):
        return None
    wanted = {max(s, first) for s in meant}
    read = seasons_read(sql, covered)
    left_out = sorted(wanted - read) if read else []
    if meant == set(covered):
        return f"The question covers every season, and the query leaves out {', '.join(map(str, left_out))}. Remove the season filter." if left_out else None
    wrong = seasons and (not wanted <= seasons if named else seasons != wanted)
    missing = not seasons and not re.search(r"season\b|match_date", sql.replace(SEASONS, ""), re.I)
    if wrong or missing or left_out:
        return (f"The question is about season {' and '.join(map(str, sorted(wanted)))}. Filter on {'those seasons' if len(wanted) > 1 else 'that season'}."
                + ("" if named else ' If the fan meant every season, set "seasons" to "every" instead.'))
    return None


def first_season(sql):
    try:
        query = Query(sql)
        keys = [k for s in query.scopes for k in query.ranking_keys(s)]
    except SqlglotError:
        keys = []
    return max((rules.COVERAGE.get(c, 0) for k in keys for c in columns_in(k)), default=rules.first_season(sql))


def reads_stat(sql, stat):
    try:
        query = Query(sql)
        for e in [k for s in query.scopes for k in query.ranking_keys(s)] or query.shown:
            if RATES.get(stat) in rates(e) or any(stat in {c, *RATES.get(c, (0, ()))[1]} for c in columns_in(e)):
                return True
    except SqlglotError:
        pass
    return False


def rate_problems(query, rankings, names, question):
    for scope, flag, _ in rankings:
        if not query.qualified_by(scope, {flag}):
            yield (f"This ranks players by a rate, so rank only qualified players: add {flag} to the where clause of the query that ranks. From player_matches_ai, "
                   f"use player_id in (select player_id from player_seasons_ai where {flag} and the same season and competition).")
    if rankings and query.level(query.outer) == "player":
        plain = [e for e in query.shown if not rates(e) and not isinstance(e, exp.Window)]
        have = set().union(*map(columns_in, plain))
        have |= {"apps"} if have & GAMES or any(e.find(exp.Count) for e in plain) else set()
        wanted = {"rank": "rank" in names, "player": "player" in have, "the rate": any(map(rates, query.shown)),
                  **{c: c in have for _, _, inputs in rankings for c in sorted(inputs)}}
        if missing := [c for c, ok in wanted.items() if not ok]:
            yield f"A ranking by a rate returns rank, player, the numbers the rate comes from and the rate. Add: {', '.join(missing)}."
    if not rankings and "qualif" not in question.lower() and query.ranking_keys(query.outer) and query.level(query.outer) == "player" \
            and not any(map(rates, query.ranking_keys(query.outer))) and query.qualified_by(query.outer, set(db.QUALIFIED)):
        yield "A ranking by a total counts every player: remove the qualified filter."


def team_problem(query):
    for scope in query.scopes:
        if any(isinstance(s, exp.Table) and s.name == SEASONS for _, s in scope.selected_sources.values()):
            group = scope.expression.args.get("group")
            if any(columns_in(e) & {"team", "team_id"} for e in (*query.conditions(scope), *(group.expressions if group else ()))):
                return (f"{SEASONS} counts a player's whole season under his latest team, so it cannot give a total for one team. "
                        f"Use {MATCHES} for totals by team.")
    return None


def match_problem(query):
    if query.counts_matches_twice():
        return (f"{MATCHES} has a row for every player in a match, so this counts each match many times. Count matches with count(distinct match_id), players with "
                "count(distinct player_id), and single-match performances such as hat-tricks with count(distinct (match_id, player_id)). To add up or average team goals, "
                "first take one row per match and team: select distinct match_id, team, goals_for, goals_against in a subquery.")
    return None


def ranked_column(query, names):
    key = query.lead(query.outer.expression.args.get("order"), query.outer)
    return key, next((name for name, e in zip(names, query.shown) if key and e == key[1]), "rank" if "rank" in names else None)


def row_problems(query, raw, names, question):
    key, column = ranked_column(query, names)
    if any(e.args.get("desc") and raw[0].get(e.this.name, 0) is None for e in (query.outer.expression.args.get("order") or exp.Order(expressions=[])).expressions):
        yield "The first row has no value for the number it is ranked by. Leave out rows where it is null."
        return
    if top := TOP_N.search(question):
        n = int(top[1])
        if (query.limit() or n) < n or len(raw) > n and (not key or column and raw[n - 1][column] != raw[-1][column]):
            yield f"The question asks for the top {n}. Order by the number asked about and use fetch first {n} rows with ties."
    if WHO_MOST.search(question) and len(raw) > 1 and not query.names_players(query.outer) and not any(map(query.ranking_keys, query.scopes)) and not query.root.find(exp.Max, exp.Min):
        yield "The question asks who has the most or least of something. Order the rows by that number, best answer first."
    if re.search(r"\b(?:by|each|every) season\b", question, re.I) and "season" not in set(names).union(*map(columns_in, query.shown)):
        yield "The question asks for each season. Return one row per season, with a season column."
    level = query.level(query.outer)
    labels = [name for name, e in zip(names, query.shown) if not is_measure(e)]
    group = query.outer.expression.args.get("group")
    one_each = group and "player_id" in (by := set().union(*map(columns_in, group.expressions))) and by <= PLAYER
    if level == "player" and not one_each and PLAYER & set(labels) and len({str([r[c] for c in labels]) for r in raw}) < len(raw):
        yield "A player is in more than one row. Add up the rows with group by player_id, player, or return the column that tells them apart (competition, season or team)."
    for r in raw:
        known = {c: v for c, v in r.items() if isinstance(v, (int, float, Decimal))}
        games = known.get("apps") or (1 if level == "match" and not group else 350)
        if "player" in r and known.get("minutes", 0) > 130 * games or any(known.get(c, 0) > 100 for c in db.RATIOS if c.endswith("_pct")):
            yield "A value is impossible: more than about 120 minutes a match, or over 100%. Check that a join does not repeat rows."
            break


def leaves_out_a_tie(sql, raw, headline, question):
    """Whether the headline names some of the rows tied for first but not all. When many are tied, saying so is enough."""
    try:
        query = Query(sql)
    except SqlglotError:
        return False
    column = ranked_column(query, list(raw[0]))[1]
    split = any(w.args.get("partition_by") for e in query.shown for w in e.find_all(exp.Window))
    if not column or split or not SUPERLATIVE.search(question):
        return False
    who = next((c for c in ("player", "team") if c in raw[0]), None)
    tied = [i for i, r in enumerate(raw, 1) if r[column] == raw[0][column]]
    named = [i for i in tied if f"{{{i}." in headline or who and str(raw[i - 1][who]) in headline]
    says_so = len(tied) > NAME_ALL_TIED and re.search(r"\b(?:tied|joint|level|shares?)\b", headline, re.I)
    return bool(named) and len(named) < len(tied) and not says_so


def check_query(sql, raw, question, probe):
    problems = []
    try:
        query = Query(sql)
        rankings, names = list(query.rate_rankings()), list(raw[0])
        if "competition" in names and not rankings and not re.search(r"\bcompetition\s*(?:=|in\b)", sql, re.I) \
                and not any(map(rates, query.shown)) and query.level(query.outer) != "match" and not re.search(r"competition|league", question, re.I):
            problems.append("The question names no competition, so add up every competition with group by player_id, player, and leave out the competition column.")
        if not rankings:
            problems.append(team_problem(query))
        problems += [match_problem(query), *rate_problems(query, rankings, names, question), *row_problems(query, raw, names, question)]
        note = None if any(problems) else cutoff_note(query, rankings, probe)
        tied = query.with_ties()
    except SqlglotError:
        rate = "qualified_" not in sql and re.search(r"_per90|_per_shot|_pct|/|\bavg\b", sql, re.I) and re.search(r"\border by\b|\bmax\b", sql, re.I)
        return "The query could not be checked for the qualified filter. Write a simpler SELECT." if rate else next(iter(problems), None), None
    try:
        if tied and len(probe(tied)) > len(raw):
            problems.append("The limit drops players who are tied with the last row. Order by the ranked number only and use fetch first n rows with ties.")
    except psycopg.Error:
        pass
    return " ".join(dict.fromkeys(filter(None, problems))) or None, note


def cutoff_note(query, rankings, probe):
    if not rankings:
        return None
    scope, flag, _ = rankings[0]
    stat, per_game = db.QUALIFIED[flag]
    fallback = f"Qualified: {per_game}+ {UNITS[stat]} per squad game."
    source = query.qualified_by(scope, {flag})
    where = query.scoping(source)
    tables = [s.name if isinstance(s, exp.Table) else None for _, s in source.selected_sources.values()]
    if tables == [SEASONS] and where and None not in where and all(query.scoping(s) in (set(), where) for s in query.scopes):
        try:
            row = probe(f"select count(distinct player_id) as players, count(distinct player_id) filter (where {flag}) as qualified, ceil({per_game} * min(team_matches)) as low, "
                        f"ceil({per_game} * max(team_matches)) as high from {SEASONS} where {' and '.join(f'({w})' for w in where)}")[0]
        except psycopg.Error:
            return fallback
        span = " to ".join(f"{v:g}" for v in sorted({row["low"], row["high"]}))
        return f"Qualified: {span}+ {UNITS[stat]} ({per_game} per squad game). {row['qualified']} of {row['players']} players."
    return fallback


def trimmed(rows):
    if len(rows) <= MAX_ROWS or not isinstance(rows[0].get("rank"), int):
        return rows
    return [r for r in rows if r["rank"] <= MAX_ROWS] or rows[:MAX_ROWS]
