"""What a Verified query's definition is, and the wording and rows that several of them share."""
import re
from collections.abc import Callable
from dataclasses import dataclass

from app.card import names_list
from app.rules import season_name

COMPETITIONS = {
    "eng.1": "Premier League",
    "esp.1": "La Liga",
    "ger.1": "Bundesliga",
    "ita.1": "Serie A",
    "fra.1": "Ligue 1",
    "uefa.champions": "Champions League",
}
# "league" in the competition blank: every domestic League, and never the Champions League.
LEAGUES = [code for code in COMPETITIONS if code != "uefa.champions"]
COMPETITION_BLANK = {**COMPETITIONS, "league": "the league"}
ACROSS_LEAGUES = "across the five leagues"
# How many of those tied for first an Answer names.
MOST_NAMED = 3
STAT_KEYS = {"goals": "totalGoals", "assists": "goalAssists", "yellow_cards": "yellowCards"}


@dataclass(frozen=True, kw_only=True)
class Definition:
    """Everything about one Verified query. No part has a default, so one that is left out stops the app from starting.

    `find` returns {"message"} if there is nothing to show, or else "proof", "seasons" (those it covers, oldest first), "facts",
    and "coverage_note", "cutoff_note" or "names" if it has them. The headline, Summary and Card are written from that, never from
    each other. "facts" goes no further than the library.
    `find` may also set `request._scope`, the words for which matches count, which the headline and Card then use,
    and take out of `request._seasons` those it can't count, such as one that isn't finished.
    """
    label: str
    blanks: tuple[str, ...]
    stats: tuple[str, ...]  # Empty if it takes no stat.
    defaults: dict  # Its own "stat", "games", "limit", "competition" or "season" for an empty blank, where that isn't the usual one.
    every_season: bool  # Whether it always covers every season, whatever the question names.
    needed: tuple[str, ...]  # The blanks it can't do without.
    without: str | None  # What to ask for if one of those is empty. None if the AI should try, with a Computed Answer.
    prompt: str  # Its paragraph in the prompt, after its name.
    rules_out: Callable  # (request, question): whether the question wants something else than what it finds.
    find: Callable  # (conn, request)
    headline: Callable  # (request, found)
    summary: Callable  # (request, found), called only if there is Proof.
    card: Callable  # (request, found, question)
    score: Callable  # (request as a dict, Proof without links): the rows a Test run compares.
    any_columns: bool  # Whether a Computed Answer with only some of those columns can be right.
    ranked: bool  # Whether a Test run judges it as a ranking: its leader must be right, and extra rows are ignored.


LEAST = r"\b(?:fewest|(?<!at )least|lowest|smallest|narrowest|shortest)\b"
WORST = rf"{LEAST}|\b(?:worst|weakest|bottom)\b"
RATES = r"\b(?:per|a|each|every) (?:game|match)\b|\baverag|percent|%|\bratio\b"
AVERAGES = rf"{RATES}|\b(?:points?|pts)\b"
# "Who was it against?" is about the match that was found.
AGAINST = r"\b(?:against|versus|vs?)\b(?!\W*$)"


def wants_else(request, question, words):
    """Whether a question has words for something else, or a number of games, which only a query with a blank for it can count."""
    return bool(request.games or re.search(words, question, re.I))


def every_row(request, rows):
    return rows


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}{'es' if word.endswith(('ch', 'ss')) else 's'}"


def names_or_count(names, word, end=","):
    """All the names, or how many there are and the first three. That ends in a comma if the sentence goes on."""
    return names_list(names) if len(names) <= MOST_NAMED else f"{len(names)} {word}, including {names_list(names[:MOST_NAMED])}{end}"


def nothing(request, current, text):
    return {"message": f"{text}{request._scope}{' yet' if request._seasons == [current] else ''}."}


def only_found(n):
    return f"only {n} in the last five seasons"


def number(value):
    value = round(value, 2)
    return int(value) if value == int(value) else value


def player_label(player):
    return f'{player["name"]} ({player["club"]})'


def player_url(player_id):
    return f"https://www.espn.com/soccer/player/_/id/{player_id}"


def match_url(r):
    return f'https://www.espn.com/soccer/match/_/gameId/{r["match_id"]}'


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


def split(request, rows):
    """The rows by competition, or by season when every season counts, with the name of that column."""
    if len(request._seasons) > 1:
        column, order, name = "season", map(season_name, request._seasons), lambda r: season_name(r["season"])
    else:
        column, order, name = "competition", COMPETITIONS.values(), lambda r: COMPETITIONS[r["competition"]]
    groups = {part: [r for r in rows if name(r) == part] for part in order}
    return column, {part: found for part, found in groups.items() if found}


def results_url(team_id, current, season=None, competition=None):
    return f"https://www.espn.com/soccer/team/results/_/id/{team_id}" + (f"/league/{competition}" if competition in COMPETITIONS else "") + (f"/season/{season}" if season not in (None, current) else "")


def season_lines(request, played, columns, url):
    """One row for each Covered season, with n/a for a season that isn't in the data."""
    return [{"season": season_name(season), **(played.get(season_name(season)) or dict.fromkeys(columns, "n/a")), "url": url(season)} for season in request._seasons]
