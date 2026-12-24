"""The Verified queries. The rest of the app asks here, and never needs to know which one it has."""
from app.verified import competitions, players, teams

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

# The AI is sent them in this order. Once all 17 are in DEFINITIONS, its own order will do.
ORDER = (
    "player_recent_form", "player_season_stat", "team_recent_form", "team_season_record", "top_players", "competition_table", "head_to_head", "player_comparison",
    "team_ranking", "team_by_season", "biggest_results", "team_streak", "team_comparison", "player_by_season", "rate_ranking", "big_games", "favourite_opponents",
)


def in_order(parts):
    return {name: parts[name] for name in ORDER if name in parts}


def prompt(name):
    return f"{name}: {DEFINITIONS[name].prompt}"


def defaults(blank):
    return {name: d.defaults[blank] for name, d in DEFINITIONS.items() if blank in d.defaults}


def lacks_a_blank(request):
    return not all(getattr(request, blank) for blank in DEFINITIONS[request.query].needed)


def asks_for_a_stat(request):
    """Whether the stat is missing and the Verified query would ask for it."""
    definition = DEFINITIONS.get(request.query)
    return bool(definition and definition.without and "stat" in definition.needed and not request.stat)


def fits(request, question):
    """Whether the Verified query can answer the question, or ask for what is missing. If not, it gets a Computed Answer."""
    definition = DEFINITIONS[request.query]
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
    return DEFINITIONS[request["query"]].score(request, rows)


def any_columns(request):
    return request["query"] in DEFINITIONS and DEFINITIONS[request["query"]].any_columns


def ranked(request):
    return request["query"] in DEFINITIONS and DEFINITIONS[request["query"]].ranked
