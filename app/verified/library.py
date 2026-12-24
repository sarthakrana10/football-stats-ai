"""The Verified queries. The rest of the app asks here, and never needs to know which one it has."""
from app.verified import competitions, players, teams

# The AI is sent them in this order.
DEFINITIONS = {
    "player_recent_form": players.PLAYER_RECENT_FORM,
    "player_season_stat": players.PLAYER_SEASON_STAT,
    "team_recent_form": teams.TEAM_RECENT_FORM,
    "team_season_record": teams.TEAM_SEASON_RECORD,
    "top_players": competitions.TOP_PLAYERS,
    "competition_table": competitions.COMPETITION_TABLE,
    "head_to_head": teams.HEAD_TO_HEAD,
    "player_comparison": players.PLAYER_COMPARISON,
    "team_ranking": teams.TEAM_RANKING,
    "team_by_season": teams.TEAM_BY_SEASON,
    "biggest_results": teams.BIGGEST_RESULTS,
    "team_streak": teams.TEAM_STREAK,
    "team_comparison": teams.TEAM_COMPARISON,
    "player_by_season": players.PLAYER_BY_SEASON,
    "rate_ranking": competitions.RATE_RANKING,
    "big_games": players.BIG_GAMES,
    "favourite_opponents": players.FAVOURITE_OPPONENTS,
}


def prompt():
    """The part of the prompt that lists the Verified queries."""
    return "\n\n".join(f"{name}: {d.prompt}" for name, d in DEFINITIONS.items())


def blanks(query):
    return DEFINITIONS[query].blanks if query in DEFINITIONS else ()


def takes_a_player(query):
    return "player" in blanks(query)


def with_opponent(player):
    """The names of the queries whose opponent is a player, or of those where it is a team, as the prompt lists them."""
    return " and ".join(name for name, d in DEFINITIONS.items() if "opponent" in d.blanks and takes_a_player(name) == player)


def default(query, blank, usual=None):
    """What an empty blank counts as: the Verified query's own default, or else the usual one."""
    return DEFINITIONS[query].defaults.get(blank, usual) if query in DEFINITIONS else usual


def stat_scored(request):
    """The stat a request is scored by. One that names none counts goals, unless its Verified query has its own default."""
    return request["stat"] or default(request["query"], "stat", "goals")


def lacks_a_blank(request):
    return not all(getattr(request, blank) for blank in DEFINITIONS[request.query].needed)


def asks_for_a_stat(request):
    """Whether the stat is missing and the Verified query would ask for it."""
    definition = DEFINITIONS[request.query]
    return bool(definition.without and "stat" in definition.needed and not request.stat)


def fits(request, question):
    """Whether the Verified query can answer the question, or ask for what is missing. If not, it gets a Computed Answer."""
    definition = DEFINITIONS[request.query]
    if definition.stats and request.stat not in (None, *definition.stats):
        return False
    return not (definition.without is None and lacks_a_blank(request) or definition.rules_out(request, question))


def answer(conn, request, question):
    """The Answer to a request whose names and seasons are settled, or a message."""
    definition = DEFINITIONS[request.query]
    if lacks_a_blank(request):
        return {"message": definition.without}
    found = definition.find(conn, request)
    if "message" in found:
        return found
    return {
        "headline": definition.headline(request, found),
        **{k: v for k, v in found.items() if k != "facts"},
        "summary": definition.summary(request, found) if found["proof"] else None,
        "card": definition.card(request, found, question),
    }


def score(request, rows):
    return DEFINITIONS[request["query"]].score({**request, "stat": stat_scored(request)}, rows)


def any_columns(request):
    return DEFINITIONS[request["query"]].any_columns


def ranked(request):
    return DEFINITIONS[request["query"]].ranked
