import re
from dataclasses import dataclass
from decimal import Decimal

import psycopg
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.simplify import simplify
from sqlglot.optimizer.scope import Scope, traverse_scope

from app import db, names, rules
from app.verified.shared import COMPETITIONS, LEAGUES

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
COUNT_ONCE = ("Count matches with count(distinct match_id), players with count(distinct player_id), and single-match performances such as hat-tricks with "
              "count(distinct (match_id, player_id)). To add up goals_for or goals_against, first take one row per match and team in a subquery: "
              "select distinct match_id, team, goals_for, goals_against. Each match has two of those rows, so there too count matches with count(distinct match_id), "
              "and for the goals of both teams add up goals_for alone, never goals_for + goals_against.")
SHARED, SIDE = MATCH | {"competition", "season"}, {"team", "team_id", "opponent", "at_home"}
OTHER_SIDE = {"team": "opponent", "opponent": "team", "goals_for": "goals_against", "goals_against": "goals_for", **{c: c for c in SHARED}}
MAX_ROWS = 20
TOP_N = re.compile(r"^(?:show me |who are )?(?:the )?top (\d+)\b(?! (?:leagues|teams|clubs))(?!.*\b(?:each|every|(?:by|per) (?:season|league|competition|team|club))\b)", re.I)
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


def worked_out(condition, value):
    """A condition on one column when the column has this value: true, false, or an expression if that can't be worked out."""
    def filled_in(n):
        if isinstance(n, exp.Column):
            return exp.convert(value)
        if isinstance(n, exp.In) and n.expressions:
            return exp.or_(*(exp.EQ(this=filled_in(n.this), expression=v) for v in n.expressions))
        return n
    return simplify(condition.transform(filled_in))


def season_allowed(condition, season):
    """Whether a condition on nothing but the season lets this one through. One that can't be worked out does."""
    return worked_out(condition, season) != exp.false()


def in_order(e):
    """An expression as text, with what can be written either way round in one order."""
    e = e.copy()
    for n in reversed(list(e.walk())):
        if isinstance(n, (exp.Greatest, exp.Least)):
            first, *rest = sorted([n.this, *n.expressions], key=str)
            n.set("this", first)
            n.set("expressions", rest)
        elif isinstance(n, (exp.Add, exp.Mul, exp.EQ, exp.NEQ, exp.And, exp.Or)) or isinstance(n, exp.Sub) and isinstance(n.parent, exp.Abs):
            left, right = sorted([n.this, n.expression], key=str)
            n.set("this", left)
            n.set("expression", right)
    return str(e)


def same_for_both(e):
    """Whether an expression gives the same for both teams of a match, as goals_for + goals_against does. Not if it has a column that isn't about the match."""
    def swap(n):
        if isinstance(n, exp.Column):
            return exp.Not(this=n.copy()) if n.name == "at_home" else exp.column(OTHER_SIDE.get(n.name, f"other_{n.name}"), table=n.table)
        if isinstance(n, exp.In) and n.args.get("query"):
            return exp.In(this=n.this.transform(swap), query=n.args["query"].copy())
        return n
    return not any(s.find_ancestor(exp.In) is None for s in e.find_all(exp.Select)) and in_order(e) == in_order(e.transform(swap))


class Query:
    def __init__(self, sql):
        self.one_player = set()  # The ids of tests that several spellings of one player pass, once that is known.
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
            names = self.labels(group.expressions, scope)
            return "match" if names & MATCH else "player" if names & PLAYER else "other"
        if self.totals(scope):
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
        for alias, (_, source) in scope.selected_sources.items():
            inside = self.seasons_read(source, covered) if isinstance(source, Scope) else covered if source.name in SCHEMA else ()
            for test in self.tests(scope):
                if isinstance(test, exp.In) and test.args.get("query") and {c.name for c in test.this.find_all(exp.Column) if c.table == alias} & {"match_id", "season"}:
                    inside = self.seasons_read(self.scope_of(test.args["query"]), covered) & set(inside)
            read |= {s for s in inside if all(season_allowed(t, s) for t in self.season_tests(scope, alias, covered))}
        for inner in scope.subquery_scopes:
            if not inner.expression.find_ancestor(exp.Where, exp.Join, exp.Having):
                read |= self.seasons_read(inner, covered)
        return read

    def source_of(self, e, scope):
        """An expression followed through subqueries to where it is worked out, with that scope."""
        while True:
            e = e.unnest()
            if isinstance(e, exp.Coalesce):
                e = e.this
            elif isinstance(e, exp.Column) and isinstance(source := scope.sources.get(e.table), Scope):
                inner = next((i.unalias() for i in source.expression.selects if i.alias_or_name == e.name), None)
                if inner is None:
                    return e, scope
                e, scope = inner, source
            else:
                return e, scope

    def number_kept(self, test, scope, rows):
        """The number, the stat and what each number is of, if a condition takes one number of a stat only. "At least 4" does if every row shows 4."""
        if not isinstance(test, (exp.EQ, exp.GTE)) or not isinstance(test.expression, exp.Literal) or not test.expression.this.isdigit():
            return None
        number, (e, scope) = test.expression.this, self.source_of(test.this, scope)
        if isinstance(test, exp.GTE):
            shown = [s.alias_or_name for s in self.outer.expression.selects if (at := self.source_of(s.unalias(), self.outer))[0] == e and at[1] is scope]
            if not shown or any(r.get(shown[0]) != int(number) for r in rows):
                return None
        inner, at = self.source_of(e.this, scope) if isinstance(e, exp.Sum) else (e, scope)
        if isinstance(inner, exp.Column) and inner.name not in LABELS | set(RATES) and isinstance(table := at.sources.get(inner.table), exp.Table):
            stat = inner.name
        elif isinstance(e, exp.Count) and self.rows_level(scope) == "match" and (isinstance(e.this, exp.Star) or self.labels([e.this], scope) == {"match_id"}):
            stat = "games"
        else:
            return None
        if e is inner and stat != "games":
            return number, stat, {"match_id"} if table.name == MATCHES else {"season", "competition"}
        group = scope.expression.args.get("group")
        keys = [self.expand(k, scope) for k in group.expressions] if group else []
        by = {k.name for k in keys if isinstance(k, exp.Column)}
        whose = PLAYER if by & PLAYER else {"team", "team_id"}
        if by & PLAYER or not self.several_players(scope):
            if stat != "games" and "match_id" in by:
                return number, stat, {"match_id"}
            whose = PLAYER
        elif not by & whose or stat != "games" and stat not in TEAM_GOALS:
            return None
        if len(by) < len(keys) or not by <= whose | {"season", "competition"} or not self.takes_all(scope, whose):
            return None
        return number, stat, by - whose

    def takes_all(self, scope, whose):
        """Whether a total leaves out no games but by the season, the competition and whose they are."""
        if any(not (by := self.labels([t], scope)) or not by <= whose and by not in ({"season"}, {"competition"}) for t in self.conditions(scope)):
            return False
        source = next(s for _, s in scope.selected_sources.values())
        # A club's goals are added up from one row a match.
        return not isinstance(source, Scope) or whose != PLAYER and not any(source.expression.args.get(k) for k in ("limit", "offset", "group", "having")) and self.takes_all(source, whose)

    def competitions_read(self, tests):
        """The competitions these conditions let through, or None if that can't be told."""
        found = set(COMPETITIONS)
        for test in tests:
            results = {code: worked_out(test, code) for code in COMPETITIONS}
            if test.find(exp.Select) or not set(results.values()) <= {exp.true(), exp.false()}:
                return None
            found -= {code for code, result in results.items() if result == exp.false()}
        return found

    def table_tests(self, scope, above=()):
        """For each table a scope reads, the conditions on its rows in that scope and in those above and below it."""
        for alias, (_, source) in scope.selected_sources.items():
            tests = [*above, *(self.expand(t, scope) for t in self.tests(scope) if {c.table for c in t.find_all(exp.Column)} == {alias})]
            if isinstance(source, Scope):
                yield from self.table_tests(source, tests)
            else:
                yield tests

    def scope_of(self, query):
        return next(s for s in self.scopes if s.expression is query.unnest())

    def season_tests(self, scope, alias, covered):
        """The tests on nothing but the season of one source, with the first or last season a subquery looks up worked out."""
        found = []
        for test in self.tests(scope):
            looked_up = {}
            for select in test.find_all(exp.Select):
                value = select.selects[0].unalias()
                if isinstance(value, (exp.Max, exp.Min)) and isinstance(value.this, exp.Column) and value.this.name == "season":
                    if seasons := self.seasons_read(self.scope_of(select), covered):
                        looked_up[str(select)] = (max if isinstance(value, exp.Max) else min)(seasons)
            test = test.transform(lambda n: exp.Literal.number(looked_up[str(n.this)]) if isinstance(n, exp.Subquery) and str(n.this) in looked_up else n)
            if not test.find(exp.Select) and self.labels([test], scope) == {"season"} and {c.table for c in test.find_all(exp.Column)} == {alias}:
                found.append(test)
        return found

    def lets_in(self, season, covered):
        """Whether a season filter lets this season through."""
        return any(tests and all(season_allowed(t, season) for t in tests) for s in self.scopes for alias in s.selected_sources if (tests := self.season_tests(s, alias, covered)))

    def spellings(self):
        """The tests that take one of several names, which may be one player's or several players'."""
        return [t for s in self.scopes for t in self.tests(s) if isinstance(t, (exp.Or, exp.In)) and not t.find(exp.Select) and self.labels([t], s) <= PLAYER]

    def several_players(self, scope):
        """The sources of a scope that are not limited to one player."""
        loose = {a for a, (_, s) in scope.selected_sources.items() if not isinstance(s, Scope) or self.limit(s) != 1 and self.several_players(s)}
        tests = self.tests(scope)
        for _ in list(loose):
            for test in tests:
                if isinstance(test, (exp.EQ, exp.Like, exp.ILike)):
                    sides = [(test.this, test.expression), (test.expression, test.this)]
                elif isinstance(test, exp.In) and test.args.get("query"):
                    members = self.scope_of(test.args["query"])
                    sides = [] if self.limit(members) != 1 and self.several_players(members) else [(test.this, None)]
                else:
                    sides = [(test, None)] if id(test) in self.one_player else [(test.this, None)] if isinstance(test, exp.In) and len(test.expressions) == 1 else []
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
        if any((by := self.labels(w.args.get("partition_by") or [], scope)) & MATCH and not by & PLAYER
               for w in scope.find_all(exp.Window) if isinstance(w.this, exp.RowNumber)):
            return False
        on = distinct and distinct.args.get("on")
        keys = group.expressions if group else on.expressions if on else [e.unalias() for e in select.selects] if distinct else None
        return keys is None or bool((by := self.labels(keys, scope)) & MATCH and by & PLAYER)

    def totals(self, scope):
        return [a for e in scope.expression.selects for a in e.find_all(exp.AggFunc) if a.find_ancestor(exp.Window, exp.Select) is scope.expression]

    def team_rows(self, scope):
        """What the rows a scope reads are, after one is taken for all players: "two" for one for each team in a match, "draws merged" if those of a draw are one row,
        "merged" if any that are alike are. None for one a match, or if that can't be told."""
        if len(scope.selected_sources) != 1:
            return None
        source = next(s for _, s in scope.selected_sources.values())
        rows = self.rows_given(source) if isinstance(source, Scope) else "two" if source.name == MATCHES and self.several_players(scope) else None
        having = scope.expression.args.get("having")
        tests = [*self.tests(scope), *([having.this] if having else [])]
        return rows if rows == "merged" or all(same_for_both(self.expand(t, scope)) for t in tests) else None

    def rows_given(self, scope):
        group, distinct = scope.expression.args.get("group"), scope.expression.args.get("distinct")
        if not group and self.totals(scope):
            return None
        rows, on = self.team_rows(scope), distinct and distinct.args.get("on")
        if rows == "merged" or not group and not distinct:
            return rows
        keys = [self.expand(e, scope) for e in (group.expressions if group else on.expressions if on else [e.unalias() for e in scope.expression.selects])]
        names = set().union(*map(columns_in, keys))
        if names & PLAYER:
            return None
        if not names & MATCH:
            return "merged" if distinct and names & TEAM_GOALS else None
        return rows if names & SIDE else "draws merged" if rows and not all(map(same_for_both, keys)) else None

    def counts_teams(self, total, holder, by, rows, scope):
        """Whether a total over one row for each team in a match takes a match or a goal twice, or leaves out a row that was merged with another."""
        value, distinct = self.expand(holder, scope), isinstance(total.this, exp.Distinct)
        goals, both, count = columns_in(value) & TEAM_GOALS, same_for_both(value), isinstance(total, exp.Count)
        if rows == "merged":
            return bool(goals) and not count
        if not rows or by & (SIDE | PLAYER) or count and (distinct or by & MATCH):
            return False
        if rows == "draws merged":
            return both or bool(goals) and not count
        if distinct:
            return bool(goals) and not (both and by & MATCH)
        ratio = total.find_ancestor(exp.Div, exp.Select)
        halved = isinstance(ratio, exp.Div) and any(not isinstance(t.this, exp.Distinct) for t in ratio.expression.find_all(exp.Count, exp.Sum))
        return both and not isinstance(total, exp.Avg) and not halved

    def counts_matches_twice(self):
        """Whether a count of rows, or a sum or average of team goals, takes a match once for each player or each team in it."""
        for scope in self.scopes:
            repeats, rows = self.repeats_matches(scope), self.team_rows(scope)
            if not repeats and not rows:
                continue
            group = scope.expression.args.get("group")
            for total in scope.find_all(exp.Count, exp.Sum, exp.Avg):
                holder = total.parent if isinstance(total.parent, exp.Filter) else total
                window = holder.parent if isinstance(holder.parent, exp.Window) and holder.arg_key == "this" else None
                if window and (group or self.totals(scope)):
                    continue
                by = self.labels((window.args.get("partition_by") or []) if window else group.expressions if group else [], scope)
                if not repeats:
                    if self.counts_teams(total, holder, by, rows, scope):
                        return True
                    continue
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

    def one_each(self, scope):
        """What each row of a scope is about, "match" or "season", or None if it is neither or can't be told."""
        if group := scope.expression.args.get("group"):
            names = self.labels(group.expressions, scope)
            return "match" if names & MATCH else "season" if "season" in names else None
        if self.totals(scope):
            return None
        # A leaderboard of one season reads the season table too, so its rows count only if they say which season they are.
        shown = "season" in self.labels([e.unalias() for e in scope.expression.selects], scope)
        kinds = {self.one_each(s) if isinstance(s, Scope) else "match" if s.name == MATCHES else "season" if shown else None for _, s in scope.selected_sources.values()}
        return next((k for k in ("match", "season") if k in kinds), None)

    def most_in_one(self, value, scope):
        """What a highest or lowest value is taken from, "match" or "season", or None if the value is something else, such as a total."""
        value = value.unnest()
        # "expand" puts a number in place of a season's total.
        if not isinstance(value, (exp.Max, exp.Min)) or not is_measure(value) and not isinstance(value.this, exp.Literal):
            return None
        for _, source in scope.selected_sources.values():
            if isinstance(source, Scope) and (found := self.one_each(source) or not value.this.find(exp.AggFunc) and columns_in(value) and self.most_in_one(value, source)):
                return found
            if isinstance(source, exp.Table) and source.name == MATCHES:
                return "match"
        return None

    def ranks(self):
        """What the query ranks, or takes the highest or lowest of: "match", "season", both or neither."""
        found = set()
        for scope in self.scopes:
            orders = [scope.expression.args.get("order"), *(w.args.get("order") for w in scope.find_all(exp.Window) if not w.args.get("partition_by"))]
            keys = [self.expand(o.expressions[0].this, scope) for o in orders if o]
            keys = [k for k in keys if is_measure(k)]
            if keys:
                found |= {self.one_each(scope), *(self.most_in_one(k, scope) for k in keys)}
            elif not scope.expression.args.get("group"):
                found |= {self.most_in_one(self.expand(a, scope), scope) for a in self.totals(scope)}
        return found - {None}

    def takes_games_by_date(self):
        """Whether it reads only a number of games by date, such as the latest one."""
        return any(s.expression.args.get("limit") and (order := s.expression.args.get("order")) and columns_in(key := self.expand(order.expressions[0].this, s)) & MATCH
                   and not is_measure(key) for s in self.scopes)

    def one_match(self, scope):
        """Whether a scope reads one match only: one that it names, that another query picks out, or the latest."""
        order = scope.expression.args.get("order")
        if self.limit(scope) == 1 and order and columns_in(key := self.expand(order.expressions[0].this, scope)) & MATCH and not is_measure(key):
            return True
        for test in self.tests(scope):
            if isinstance(test, (exp.EQ, exp.In)) and not test.this.find(exp.Select) and self.labels([test.this], scope) and self.labels([test.this], scope) <= MATCH:
                picked = test.args.get("query") or test.args.get("expression")
                if isinstance(picked, exp.Subquery):
                    members = self.scope_of(picked)
                    if self.limit(members) == 1 or isinstance(members.expression.selects[0].unalias(), (exp.Max, exp.Min)) or self.one_match(members):
                        return True
                elif test.find(exp.Literal) and len(test.expressions) < 2:
                    return True
        return any(isinstance(s, Scope) and self.one_match(s) for _, s in scope.selected_sources.values())

    def with_ties(self):
        select, order, limit = self.outer.expression, self.outer.expression.args.get("order"), self.limit()
        found = self.lead(order, self.outer)
        if not found or not limit or select.args.get("offset") or self.names_players(self.outer):
            return None
        order.set("expressions", order.expressions[:found[0] + 1])
        select.set("limit", None)
        return f"{self.root.sql('postgres')} fetch first {limit} rows with ties"


def seasons_read(sql, covered):
    """The Covered seasons a query reads, or None if that can't be told, such as when it filters on dates or on "(competition, season)"."""
    try:
        query = Query(sql)
        if any("match_date" in (by := query.labels([t], s)) or "season" in by and t.find(exp.Tuple) for s in query.scopes for t in query.tests(s)):
            return None
        return query.seasons_read(query.outer, covered) or None
    except SqlglotError:
        if not re.search(r"\bseason\b|match_date", sql, re.I):
            return set(covered)
        return None if OTHER_SEASONS.search(sql) else {int(s) for s in re.findall(r"\bseason\s*=\s*(\d{4})\b", sql, re.I)} or None


def ranks_a_record(sql, covered):
    """Whether a query ranks single matches, runs of them or whole seasons, as one for a record does. The totals of only one season are a leaderboard."""
    try:
        query = Query(sql)
        ranked = query.ranks()
        return not query.takes_games_by_date() and ("match" in ranked or "season" in ranked and len(query.seasons_read(query.outer, covered)) > 1)
    except SqlglotError:
        return False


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
        if read and min(read) < first and adds_up_uneven(sql):
            return f"{', '.join(rules.limited_stats(sql))} has values only from season {first} on, and the other totals beside it count earlier seasons too. Filter on season >= {first}."
        return f"The question covers every season, and the query leaves out {', '.join(map(str, left_out))}. Remove the season filter." if left_out else None
    wrong = seasons and (not wanted <= seasons if named else seasons != wanted) or not named and read and lets_in_more(sql, read - wanted, covered)
    missing = not seasons and (not re.search(r"season\b|match_date", sql.replace(SEASONS, ""), re.I) or read and read - wanted and ranks_a_record(sql, covered))
    if wrong or missing or left_out:
        return (f"The question is about season {' and '.join(map(str, sorted(wanted)))}. Filter on {'those seasons' if len(wanted) > 1 else 'that season'}."
                + ("" if named else ' If the fan meant every season, set "seasons" to "every" instead.'))
    return None


def adds_up_uneven(sql):
    """Whether a query shows totals of a stat that starts later beside those of a stat or games of every season, as in minutes per goal. With its season shown, a row has only one."""
    try:
        shown = Query(sql).shown
    except SqlglotError:
        return False
    columns = set().union(*map(columns_in, shown))
    others = columns & (set(db.MATCH_STATS) - set(rules.COVERAGE) | GAMES) or any(e.find(exp.Count) for e in shown)
    return bool(columns & set(rules.COVERAGE) and others and "season" not in columns and any(e.find(exp.AggFunc) for e in shown))


def lets_in_more(sql, more, covered):
    """Whether a season filter lets through one of these seasons, which the query reads but shouldn't. One read only to look up a name has no filter."""
    try:
        query = Query(sql)
        return any(query.lets_in(season, covered) for season in more)
    except SqlglotError:
        return False


def unused(sql, raw, read, question):
    """What a question names that its query doesn't use, each with what to do about it. What can't be told counts as used."""
    try:
        used = Used(sqlglot.parse_one(sql, dialect="postgres"), raw)
    except SqlglotError:
        return []
    ids = {row["id"] for kind, rows in read.named.items() for row in rows.values() if used.name(row, kind, names.named_after("against", row, question))}
    found = [f"The question names {row['name']}, and the query doesn't filter on that name. Filter on {'player' if kind == 'players' else 'team or opponent'} = '{row['name'].replace("'", "''")}'."
             for kind, row in read.unused(question, ids)]
    only, venue = read.only_competitions(), rules.venue(question)
    if read.excluded:
        if not used.leaves_out(read.excluded):
            found.append(f"The question leaves out {' and '.join(COMPETITIONS[c] for c in COMPETITIONS if c in read.excluded)}, and the query doesn't. "
                         f"Filter on competition not in ({', '.join(repr(c) for c in COMPETITIONS if c in read.excluded)}).")
    elif only and not used.competitions(only, set(read.competitions.values())):
        listed = f"= '{next(iter(only))}'" if len(only) == 1 else f"in ({', '.join(repr(c) for c in COMPETITIONS if c in only)})"
        found.append(f"The question is about {'the league' if read.league and not read.competitions else ' and '.join(COMPETITIONS[c] for c in COMPETITIONS if c in only)} only, and the query counts "
                     f"other competitions such as {next(c for c in reversed(COMPETITIONS) if c not in only)}. Filter on competition {listed}.")
    if venue and not used.venue(venue == "home"):
        found.append(f"The question is about {venue} matches only. Filter on {'at_home' if venue == 'home' else 'not at_home'} in {MATCHES}.")
    return found


class Used:
    """What the conditions of a query test, wherever they are: in a where, a join, a filter or a case."""
    TESTS = (exp.Predicate, exp.RegexpLike, exp.RegexpILike)

    def __init__(self, tree, raw):
        self.tree, self.raw, self.renamed = tree, raw, {}
        self.competitions_shown = {r.get("competition") for r in raw}
        for alias in tree.find_all(exp.Alias):
            self.renamed.setdefault(alias.alias.lower(), set()).update(c.lower() for c in columns_in(alias.this))

    def columns(self, e):
        """The columns of the views an expression reads, also under another name."""
        return set().union(*({c.lower()} if c.lower() in SCHEMA[MATCHES] else self.renamed.get(c.lower()) or {c.lower()} for c in columns_in(e)))

    def name(self, row, kind, against):
        """Whether a condition or a list holds the player's or team's id, or words of the name, or the rows are for each player or team. A name the query only types as a label isn't used."""
        typed = False
        for literal in self.tree.find_all(exp.Literal):
            if literal.this == row["id"] or literal.is_string and spells(literal, row["words"]):
                select = literal.find_ancestor(exp.Select)
                if literal.find_ancestor(*self.TESTS, exp.Case, exp.Values, exp.Unnest, exp.Select) is not select or not select or not select.args.get("from_"):
                    return True
                typed = True
        # Next to a player, a team is only his label.
        shown = PLAYER if kind == "players" else set() if any("player" in r for r in self.raw) else {"opponent"} if against else {"team", "team_id", "opponent"}
        rows = [{str(v) for c, v in r.items() if c in shown} for r in self.raw]
        return not typed and any(rows) and (bool({row["name"], row["id"]} & set().union(*rows)) or self.ranks_all(shown))

    def ranks_all(self, columns):
        """Whether it orders rows without a condition that picks out some of these players or teams, so that one it doesn't return is counted too."""
        return bool(self.tree.find(exp.Order)) and not any(self.columns(t) & columns and t.find(exp.Literal) for t in self.tree.find_all(*self.TESTS))

    def limits(self, test):
        """Whether a condition limits the rows that are counted, and not only which players or matches they are of."""
        return test.find_ancestor(exp.Not, exp.In, exp.Exists, exp.Filter, exp.Case) is None

    def on_competitions(self):
        """Each condition on nothing but the competition, with what it gives for each of them: true, false, or an expression if that can't be worked out."""
        for test in self.tree.find_all(*self.TESTS):
            if self.columns(test) == {"competition"} and test.find(exp.Literal) and not test.find(exp.Select):
                while isinstance(test.parent, (exp.Connector, exp.Not, exp.Paren)) and self.columns(test.parent) == {"competition"}:
                    test = test.parent
                yield test, {code: worked_out(test, code) for code in COMPETITIONS}

    def leaves_out(self, excluded):
        """Whether it has a condition on the competition, and none that limits it to one the question leaves out."""
        return "competition" in {c for t in self.tree.find_all(*self.TESTS, exp.Case) for c in self.columns(t)} and not any(
            self.limits(test) and any(results[code] == exp.true() for code in excluded) for test, results in self.on_competitions())

    def competitions(self, only, named):
        """Whether conditions take only these competitions, or all but these, and every named one is in one of them."""
        if len(named) > 1 and named <= self.competitions_shown or self.competitions_shown and named <= self.competitions_shown <= only:
            return True
        for test in self.tree.find_all(exp.Case, *self.TESTS):
            compared = test.this.unnest() if test.this else None
            # "Case competition when 'eng.1'", "(competition, season) = ('eng.1', 2026)", or compared with what another query or column gives: that can't be told.
            if compared and "competition" in self.columns(compared) and (isinstance(test, exp.Case) or isinstance(compared, exp.Tuple) or test.find(exp.Select) or self.columns(test) != {"competition"}):
                return True
        taken = []
        for _, results in self.on_competitions():
            if not set(results.values()) <= {exp.true(), exp.false()}:
                return True
            taken.append({code for code, result in results.items() if result == exp.true()})
        sides = [side for t in taken for side in (t, set(COMPETITIONS) - t if named else set()) if side and side <= only]
        return bool(sides) and named <= set().union(*sides)

    def venue(self, home):
        """Whether a condition takes home matches, or away ones if "home" is false. Only the other ones is wrong, unless they may be the opponent's."""
        used = False
        for column in self.tree.find_all(exp.Column):
            if "at_home" not in self.columns(column) or column.find_ancestor(exp.Where, exp.Having, exp.Join, exp.Filter, exp.If, exp.Case, exp.Select) is column.find_ancestor(exp.Select):
                continue
            used, takes, test = True, True, column
            while isinstance(test.parent, (exp.Not, exp.Paren, exp.EQ, exp.NEQ, exp.Is)):
                side, test = test, test.parent
                if isinstance(test, exp.Binary):
                    value = test.expression if side is test.this else test.this
                    if not isinstance(value, exp.Boolean):
                        return True
                    takes = takes == value.this
                takes = takes != isinstance(test, (exp.Not, exp.NEQ))
            if column.name.lower() != "at_home" or takes == home or not self.limits(test):
                return True
        tested = set().union(*(self.columns(t) for t in self.tree.find_all(*self.TESTS)))
        return used and "opponent" in tested and not tested & PLAYER


@dataclass(frozen=True)
class Kept:
    """A number that every row of a query stands for, such as 4 for "goals = 4"."""
    number: str
    stat: str  # A column of the views, or "games" for a count of them.
    by: set  # Empty for a total, {"match_id"} for one game's number, or what splits it: "season", "competition" or both.
    seasons: set
    competitions: set


def numbers_kept(sql, rows, covered):
    """The numbers a query keeps its rows or groups to. One that may not hold for all it returns is left out."""
    try:
        query = Query(sql)
    except SqlglotError:
        return []
    found, scope, used = [], query.outer, columns_in(query.root)
    # A player's goals are not his team's.
    of_team = used & {"team", "team_id"} and not used & PLAYER
    while isinstance(scope, Scope):
        select, group, having = scope.expression, scope.expression.args.get("group"), scope.expression.args.get("having")
        if len(scope.selected_sources) != 1 or select.args.get("joins") or select.args.get("laterals") or group and any(v for k, v in group.args.items() if k != "expressions"):
            return []
        tests = list(having.this.flatten() if isinstance(having.this, exp.And) else [having.this]) if having else []
        # A total of nothing is still a row, so a count or sum has to show that it found something.
        some = group or not having and not query.totals(scope) or scope is query.outer and any(
            isinstance(e.unalias(), exp.AggFunc) and isinstance(v := rows[0].get(e.alias_or_name), (int, float)) and v for e in select.selects)
        found += [kept for t in tests + (query.conditions(scope) if some else []) if (kept := query.number_kept(t.unnest(), scope, rows))]
        if not some:
            break
        scope = next(s for _, s in scope.selected_sources.values())
    tests = [t for tests in query.table_tests(query.outer) for t in tests]
    competitions, seasons = query.competitions_read([t for t in tests if columns_in(t) == {"competition"}]), seasons_read(sql, covered)
    if not competitions or not seasons:
        return []
    return [Kept(number, stat, by, seasons, competitions) for number, stat, by in found if not (used & PLAYER if stat in TEAM_GOALS else of_team and stat != "games")]


def keeps_player_to(sql, competitions):
    """Whether a query reads only games in these competitions for the players it names. False if that can't be told."""
    try:
        query = Query(sql)
    except SqlglotError:
        return False
    his = [tests for scope in query.scopes if scope is query.outer or not any(scope is s for q in query.scopes for _, s in q.selected_sources.values())
           for tests in query.table_tests(scope) if any(columns_in(t) and columns_in(t) <= PLAYER and t.find(exp.Literal) for t in tests)]
    return bool(his) and all((query.competitions_read([t for t in tests if columns_in(t) == {"competition"}]) or set(COMPETITIONS)) <= competitions for tests in his)


def counts_both_kinds(sql):
    """Whether a query counts League and Champions League matches alike. False if that can't be told."""
    try:
        used = Used(sqlglot.parse_one(sql, dialect="postgres"), [])
    except SqlglotError:
        return not re.search(r"\bcompetition\b", sql, re.I)
    for test in used.tree.find_all(*used.TESTS):
        compared = used.columns(test.this) if test.this else set()
        if "competition" in compared and used.limits(test) and (compared != {"competition"} and test.find(exp.Literal) or test.find(exp.Select)):
            return False
    taken = [{code for code, result in results.items() if result != exp.false()} for test, results in used.on_competitions() if used.limits(test) and not test.find_ancestor(exp.Or)]
    counted = set().union(*taken) if taken else set(COMPETITIONS)
    return "uefa.champions" in counted and bool(counted & set(LEAGUES))


def spells(literal, name):
    """Whether a text in a query is made of words of a name, or is a pattern that has them, such as '%ajax%' or '^(psv|ajax)$'."""
    regex = isinstance(literal.parent, (exp.RegexpLike, exp.RegexpILike))
    text = re.sub(r"\\\w", " ", literal.this) if regex else literal.this.replace("_", " ")
    part = lambda word: word in name or (regex or "%" in text) and len(word) > 2 and word in " ".join(name)
    choices = [names.word_list(choice) for choice in (text.split("|") if regex else [text])]
    return any(words and all(map(part, words)) for words in choices) or regex and set(name) <= set().union(*choices)


def seasons_by_date(sql, probe):
    """The seasons of the matches a query takes by date, such as his last 3. None if it takes none that way, and empty if they can't be told."""
    try:
        selects = list(sqlglot.parse_one(sql, dialect="postgres").find_all(exp.Select))
    except SqlglotError:
        return None
    for select in selects:
        order = select.args.get("order")
        if select.args.get("limit") and order and "match_date" in (by := columns_in(order)) and by <= {"match_date", "match_id", "season"}:
            taken = select.copy().select("season as its_season", copy=False)
            if group := taken.args.get("group"):
                group.append("expressions", exp.column("season"))
            try:
                return {r["its_season"] for r in probe(f"select distinct its_season from ({taken.sql('postgres')}) m")}
            except psycopg.Error:
                return set()
    return None


def one_date(sql, probe):
    """The day a query limits its matches to, however it is written, or None if there isn't just one or that can't be told."""
    try:
        query = Query(sql)
    except SqlglotError:
        return None
    limits = []
    for scope in query.scopes:
        for test in query.tests(scope):
            if test.find(exp.Select):
                # The conditions inside "in (select ...)" are read as those of its own scope.
                if "match_date" in columns_in(test) and not (isinstance(test, exp.In) and test.args.get("query")):
                    return None
                continue
            test = query.expand(test, scope).transform(lambda n: exp.true() if isinstance(n, (exp.Predicate, exp.Column)) and "match_date" not in columns_in(n) else n)
            if "match_date" in columns_in(test):
                limits.append(f"({test.transform(lambda n: exp.column(n.name) if isinstance(n, exp.Column) else n).sql('postgres')})")
    if not limits:
        return None
    try:
        days = probe("select match_date from (select d::date as match_date from generate_series(date '2000-01-01', date '2100-12-31', interval '1 day') d) days "
                     f"where {' and '.join(limits)} fetch first 2 rows only")
    except psycopg.Error:
        return None
    return days[0]["match_date"] if len(days) == 1 else None


def about_one_match(sql, probe):
    """Whether a query is about one date or one match, so that it can't add up competitions."""
    try:
        query = Query(sql)
        return query.one_match(query.outer) or one_date(sql, probe) is not None
    except SqlglotError:
        return False


def counts_games_for(sql, players, teams):
    """Whether a query takes the games of one of these players for one of these teams, each given by name and id."""
    try:
        query = Query(sql)
    except SqlglotError:
        return False

    def named(scope, columns):
        return {e.name.strip("%") for t in query.tests(scope) if query.labels([t], scope) <= columns and not t.find(exp.Not, exp.NEQ, exp.Select) for e in t.find_all(exp.Literal)}
    return any(named(s, PLAYER) & players and named(s, {"team", "team_id"}) & teams for s in query.scopes)


def first_season(sql):
    try:
        query = Query(sql)
        keys = [k for s in query.scopes for k in query.ranking_keys(s)]
    except SqlglotError:
        keys = []
    return max((rules.COVERAGE.get(c, 0) for k in keys for c in columns_in(k)), default=rules.first_covered(sql))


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


def match_problem(query, probe):
    if query.counts_matches_twice():
        query.one_player = {id(t) for t in query.spellings() if is_one_player(t, probe)}
        if not query.one_player or query.counts_matches_twice():
            return f"{MATCHES} has a row for every player of both teams in a match, so this doesn't count each match or goal once. {COUNT_ONCE}"
    return None


def is_one_player(test, probe):
    where = test.transform(lambda n: exp.column(n.name) if isinstance(n, exp.Column) else n).sql("postgres")
    try:
        return any(r["n"] == 1 for r in probe(f"select count(distinct player_id) as n from {SEASONS} where {where}"))
    except psycopg.Error:
        return False


def union_problem(sql, probe):
    """The match counting of each part of a plain UNION, which the other checks can't read."""
    union = sqlglot.parse_one(sql, dialect="postgres")
    parts = [s for s in union.find_all(exp.Select) if isinstance(s.parent, exp.SetOperation)] if isinstance(union, exp.SetOperation) and not union.ctes else []
    return next((found for s in parts if (found := match_problem(Query(s.sql("postgres")), probe))), None)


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


def check_query(sql, raw, question, probe):
    """What is wrong with a query, and the note on its cutoff. If it found nothing, only what can be told without rows."""
    problems = []
    try:
        query = Query(sql)
        rankings, names = list(query.rate_rankings()), list(raw[0]) if raw else query.outer.expression.named_selects
        if "competition" in names and not rankings and not re.search(r"\bcompetition\s*(?:=|in\b)", sql, re.I) \
                and not any(map(rates, query.shown)) and query.level(query.outer) != "match" and not re.search(r"competition|league", question, re.I):
            problems.append("The question names no competition, so add up every competition with group by player_id, player, and leave out the competition column.")
        if not rankings:
            problems.append(team_problem(query))
        problems += [match_problem(query, probe), *rate_problems(query, rankings, names, question), *(row_problems(query, raw, names, question) if raw else ())]
        note = None if any(problems) else cutoff_note(query, rankings, probe)
        tied = query.with_ties()
    except SqlglotError:
        rate = "qualified_" not in sql and re.search(r"_per90|_per_shot|_pct|/|\bavg\b", sql, re.I) and re.search(r"\border by\b|\bmax\b", sql, re.I)
        if rate:
            return "The query could not be checked for the qualified filter. Write a simpler SELECT.", None
        try:
            return next(iter(problems), None) or union_problem(sql, probe), None
        except SqlglotError:
            return None, None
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
