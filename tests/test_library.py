"""Each Verified query has one complete definition."""
import dataclasses

import pytest

from app.accuracy_set import questions
from app.check_ai import CASES
from app.verified import library


def lacking(name, definition):
    """What a definition still needs, by name."""
    parts = [f.name for f in dataclasses.fields(definition) if (value := getattr(definition, f.name)) is None and f.name != "without" or value == ""]
    prompt = [f"prompt for {blank}" for blank in definition.blanks if blank not in definition.prompt]
    free = [] if name in {pick["query"] for _, pick in CASES} else ["a case in the free pick check"]
    asked = {c["reference"]["query"] for c in questions(2026) if c["answer_type"] == "verified" and isinstance(c["reference"], dict)}
    return parts + prompt + free + ([] if name in asked else ["a Verified case in the paid test set"])


@pytest.mark.parametrize("name", library.DEFINITIONS)
def test_a_definition_lacks_nothing(name):
    assert lacking(name, library.DEFINITIONS[name]) == []


def test_what_is_missing_is_named():
    definition = library.DEFINITIONS["team_streak"]
    assert lacking("team_streak", dataclasses.replace(definition, card=None)) == ["card"]
    assert lacking("new_query", definition) == ["a case in the free pick check", "a Verified case in the paid test set"]


@pytest.mark.parametrize("part", [f.name for f in dataclasses.fields(library.Definition)])
def test_a_definition_cannot_be_written_without_a_part(part):
    parts = {**vars(library.DEFINITIONS["team_streak"])}
    del parts[part]
    with pytest.raises(TypeError, match=f"'{part}'"):
        library.Definition(**parts)
