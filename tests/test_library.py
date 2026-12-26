"""Each Verified query has one complete definition."""
import dataclasses

import pytest

from app.accuracy_set import questions
from app.answer import PICK
from app.check_ai import CASES
from app.verified import competitions, library, players, teams
from app.verified.shared import Definition


def lacking(name, definition):
    """What a definition still needs, by name."""
    parts = [f.name for f in dataclasses.fields(definition) if (value := getattr(definition, f.name)) is None and f.name != "without" or value == "" or f.name == "blanks" and value == ()]
    if "stat" in definition.blanks and not definition.stats:
        parts.append("stats")
    parts += [f"blank for needed {blank}" for blank in definition.needed if blank not in definition.blanks]
    # The app only looks up a default stat, number of games, limit, competition or season.
    parts += [f"{'use' if blank in definition.blanks else 'blank'} for default {blank}" for blank in definition.defaults if blank not in {"stat", "games", "limit", "competition", "season"}.intersection(definition.blanks)]
    prompt = [f"prompt for {blank}" for blank in definition.blanks if blank not in definition.prompt]
    if f"\n{name}: {definition.prompt}\n" not in PICK:
        prompt.append("its paragraph in PICK")
    free = [] if name in {pick["query"] for _, pick in CASES} else ["a case in the free pick check"]
    asked = {c["reference"]["query"] for c in questions(2026) if c["answer_type"] == "verified" and isinstance(c["reference"], dict)}
    return parts + prompt + free + ([] if name in asked else ["a Verified case in the paid test set"])


@pytest.mark.parametrize("name", library.DEFINITIONS)
def test_a_definition_lacks_nothing(name):
    assert lacking(name, library.DEFINITIONS[name]) == []


def test_what_is_missing_is_named():
    definition = library.DEFINITIONS["team_streak"]
    assert lacking("team_streak", dataclasses.replace(definition, card=None)) == ["card"]
    assert lacking("new_query", definition) == ["its paragraph in PICK", "a case in the free pick check", "a Verified case in the paid test set"]


@pytest.mark.parametrize("name, change, missing", [
    ("team_streak", {"needed": ("team", "player")}, ["blank for needed player"]),
    ("team_streak", {"defaults": {"limit": 5}}, ["blank for default limit"]),
    ("team_recent_form", {"defaults": {"venue": "home"}}, ["use for default venue"]),
    ("team_streak", {"blanks": (), "defaults": {}, "needed": ()}, ["blanks"]),
    ("team_streak", {"stats": ()}, ["stats"]),
    ("team_streak", {"prompt": library.DEFINITIONS["team_streak"].prompt + " More."}, ["its paragraph in PICK"]),
])
def test_parts_that_do_not_fit_together_are_named(name, change, missing):
    assert lacking(name, dataclasses.replace(library.DEFINITIONS[name], **change)) == missing


def test_the_ai_is_sent_all_18_in_their_order():
    assert list(library.DEFINITIONS) == [
        "player_recent_form", "player_season_stat", "team_recent_form", "team_season_record", "top_players", "competition_table",
        "head_to_head", "player_comparison", "team_ranking", "team_by_season", "biggest_results", "team_streak", "team_comparison",
        "player_by_season", "rate_ranking", "big_games", "favourite_opponents", "titles",
    ]
    places = [PICK.index(f"\n{name}: ") for name in library.DEFINITIONS]
    assert places == sorted(places)


def test_every_definition_is_in_the_library():
    written = {name.lower() for module in (competitions, players, teams) for name, value in vars(module).items() if isinstance(value, Definition)}
    assert written == set(library.DEFINITIONS)


@pytest.mark.parametrize("part", [f.name for f in dataclasses.fields(Definition)])
def test_a_part_left_out_is_named(part):
    parts = dict(vars(library.DEFINITIONS["team_streak"]))
    del parts[part]
    with pytest.raises(TypeError, match=f"'{part}'"):
        Definition(**parts)
