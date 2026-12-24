"""Each Verified query has one complete definition."""
import dataclasses

import pytest

from app.accuracy_set import questions
from app.answer import PICK
from app.check_ai import CASES
from app.verified import library
from app.verified.shared import Definition


def lacking(name, definition):
    """What a definition still needs, by name."""
    parts = [f.name for f in dataclasses.fields(definition) if (value := getattr(definition, f.name)) is None and f.name != "without" or value == "" or f.name == "blanks" and value == ()]
    if "stat" in definition.blanks and not definition.stats:
        parts.append("stats")
    parts += [f"blank for needed {blank}" for blank in definition.needed if blank not in definition.blanks]
    # The app only looks up a default stat, limit or season.
    parts += [f"{'use' if blank in definition.blanks else 'blank'} for default {blank}" for blank in definition.defaults if blank not in {"stat", "limit", "season"}.intersection(definition.blanks)]
    prompt = [f"prompt for {blank}" for blank in definition.blanks if blank not in definition.prompt]
    if f"\n{name}: {definition.prompt}\n" not in PICK:
        prompt.append("its paragraph in PICK")
    if name not in library.ORDER:
        prompt.append("a place in ORDER")
    free = [] if name in {pick["query"] for _, pick in CASES} else ["a case in the free pick check"]
    asked = {c["reference"]["query"] for c in questions(2026) if c["answer_type"] == "verified" and isinstance(c["reference"], dict)}
    return parts + prompt + free + ([] if name in asked else ["a Verified case in the paid test set"])


@pytest.mark.parametrize("name", library.DEFINITIONS)
def test_a_definition_lacks_nothing(name):
    assert lacking(name, library.DEFINITIONS[name]) == []


def test_what_is_missing_is_named():
    definition = library.DEFINITIONS["team_streak"]
    assert lacking("team_streak", dataclasses.replace(definition, card=None)) == ["card"]
    assert lacking("new_query", definition) == ["its paragraph in PICK", "a place in ORDER", "a case in the free pick check", "a Verified case in the paid test set"]


@pytest.mark.parametrize("name, change, missing", [
    ("team_streak", {"needed": ("team", "player")}, ["blank for needed player"]),
    ("team_streak", {"defaults": {"limit": 5}}, ["blank for default limit"]),
    ("team_recent_form", {"defaults": {"games": 5}}, ["use for default games"]),
    ("team_streak", {"blanks": (), "needed": ()}, ["blanks"]),
    ("team_streak", {"stats": ()}, ["stats"]),
    ("team_streak", {"prompt": library.DEFINITIONS["team_streak"].prompt + " More."}, ["its paragraph in PICK"]),
])
def test_parts_that_do_not_fit_together_are_named(name, change, missing):
    assert lacking(name, dataclasses.replace(library.DEFINITIONS[name], **change)) == missing


def test_a_definition_left_out_of_the_order_is_named(monkeypatch):
    monkeypatch.setattr(library, "ORDER", tuple(name for name in library.ORDER if name != "team_streak"))
    assert lacking("team_streak", library.DEFINITIONS["team_streak"]) == ["a place in ORDER"]


def test_no_part_has_a_default():
    assert all(f.default is f.default_factory is dataclasses.MISSING for f in dataclasses.fields(Definition))
