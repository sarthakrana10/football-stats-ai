"""What a Verified query's definition is, and the wording and rows that several of them share."""
import re
from collections.abc import Callable
from dataclasses import dataclass

COMPETITIONS = {
    "eng.1": "Premier League",
    "esp.1": "La Liga",
    "ger.1": "Bundesliga",
    "ita.1": "Serie A",
    "fra.1": "Ligue 1",
    "uefa.champions": "Champions League",
}


@dataclass(frozen=True, kw_only=True)
class Definition:
    """Everything about one Verified query. No part has a default, so one that is left out stops the app from starting.

    `find` returns {"message"} if there is nothing to show, or else "proof", "seasons" (those it covers, oldest first), "facts",
    and "coverage_note", "cutoff_note" or "names" if it has them. The headline, Summary and Card are written from that, never from
    each other. "facts" goes no further than the library.
    """
    label: str
    blanks: tuple[str, ...]
    stats: tuple[str, ...]  # Empty if it takes no stat.
    defaults: dict  # Its own "stat" or "limit" for an empty blank, where that isn't the usual one.
    needed: tuple[str, ...]  # The blanks it can't do without.
    without: str | None  # What to ask if one of those is empty, or None for a Computed Answer.
    prompt: str  # Its paragraph in the prompt, after its name.
    rules_out: Callable  # (request, question): whether the question wants something else than what it finds.
    find: Callable  # (conn, request)
    headline: Callable  # (request, found)
    summary: Callable  # (request, found), called only if there is Proof.
    card: Callable  # (request, found, question)
    score: Callable  # (request as a dict, Proof without links): the rows a Test run compares.


LEAST = r"\b(?:fewest|(?<!at )least|lowest|smallest|narrowest|shortest)\b"
WORST = rf"{LEAST}|\b(?:worst|weakest|bottom)\b"
AVERAGES = r"\b(?:per|a|each|every) (?:game|match)\b|\baverag|percent|%|\bratio\b|\bpoints?\b"
# "Who was it against?" is about the match that was found.
AGAINST = r"\b(?:against|versus|vs?)\b(?!\W*$)"


def wants_else(request, question, words):
    """Whether a question has words for something else, or a number of games, which only a query with a blank for it can count."""
    return bool(request.games or re.search(words, question, re.I))


def every_row(request, rows):
    return rows


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}{'es' if word.endswith('ch') else 's'}"


def nothing(request, current, text):
    return {"message": f"{text}{request._scope}{' yet' if request._seasons == [current] else ''}."}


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
