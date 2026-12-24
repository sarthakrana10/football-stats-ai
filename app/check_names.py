"""How often "Who did you mean?" offers the right name for a misspelled one. Free: it makes no AI call and only reads the database.

It prints the score and no question, so the people building the app can read it."""
import json
import re
import sys
from pathlib import Path

from app import names
from app.compare import ROOT, read_only

QUESTIONS = ROOT / ".scratch/done/quicker-answers/questions/misspelled-names.json"


def place(conn, case):
    """Where in the choices the right name is, from 1, or None if it isn't offered. The right name is the one the reference query filters on."""
    everyone = {row["name"] for row in names.names_index(conn).rows}
    right = {text.replace("''", "'") for text in re.findall(r"'((?:[^']|'')*)'", case["sql"])} & everyone
    if not right:
        raise ValueError(f"The query of {case['id']} filters on no full name in the data")
    found = [at for asked in names.read(conn, case["question"]).asked for at, option in enumerate(asked["options"], 1) if option["name"] in right]
    return min(found, default=None)


def main(path=QUESTIONS):
    cases = json.loads(Path(path).read_text())
    with read_only() as conn:
        places = [place(conn, case) for case in cases]
    print(f"The right name was offered for {sum(p is not None for p in places)} of {len(places)} misspelled names, and came first for {places.count(1)}.")


if __name__ == "__main__":
    main(*sys.argv[1:])
