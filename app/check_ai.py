import sys

from app import answer, db

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None}


def req(query, **fields):
    return {**BLANK, "query": query, **fields}


GOALS = req("player_recent_form", player="Haaland", stat="goals", games=5)
SEASON_GOALS = req("player_season_stat", player="Haaland", stat="goals")

CASES = [
    ("Haaland's goals in his last 5 games", GOALS),
    ("How many goals did Levi Colwill score in his last game?", req("player_recent_form", player="Levi Colwill", stat="goals", games=1)),
    ("Pedro Neto's assists in his last game", req("player_recent_form", player="Pedro Neto", stat="assists", games=1)),
    ("Foden's goals and assists in his last 3 games", req("player_recent_form", player="Foden", stat="goals_and_assists", games=3)),
    ("Haaland's xG in his last 5 games", req("player_recent_form", player="Haaland", stat="xg", games=5)),
    ("How many minutes has Haaland played in his last 5 games?", req("player_recent_form", player="Haaland", stat="minutes", games=5)),
    ("Haaland's chances created in his last 5 games", req("player_recent_form", player="Haaland", stat="chances_created", games=5)),
    ("Haaland's expected assists in his last 5 games", req("player_recent_form", player="Haaland", stat="xa", games=5)),
    ("Enzo Fernandez goals in his last 3 games", req("player_recent_form", player="Enzo Fernandez", stat="goals", games=3)),
    ("Levi Colwill goals in his last 5 games", req("player_recent_form", player="Levi Colwill", stat="goals", games=5)),
    ("James goals in his last 5 games", req("player_recent_form", player="James", stat="goals", games=5)),
    ("Nobodyatall goals in his last 5 games", req("player_recent_form", player="Nobodyatall", stat="goals", games=5)),
    ("How many goals has Haaland scored this season?", SEASON_GOALS),
    ("How many Champions League assists has Haaland got this season?", req("player_season_stat", player="Haaland", stat="assists", competition="uefa.champions")),
    ("Haaland's xG this season", req("player_season_stat", player="Haaland", stat="xg")),
    ("How many assists has Pedro Neto got this season?", req("player_season_stat", player="Pedro Neto", stat="assists")),
    ("How many goals and assists has Haaland got this season?", req("player_season_stat", player="Haaland", stat="goals_and_assists")),
    ("How has Manchester City performed in their last 5 games?", req("team_recent_form", team="Manchester City", games=5)),
    ("How have Manchester City done in their last 2 matches?", req("team_recent_form", team="Manchester City", games=2)),
    ("How has Arsenal performed in their last 5 games?", req("team_recent_form", team="Arsenal", games=5)),
    ("What's Manchester City's win/loss record this season?", req("team_season_record", team="Manchester City")),
    ("How many clean sheets has Arsenal kept this season?", req("team_season_record", team="Arsenal")),
    ("How many clean sheets have Manchester City kept in the Premier League?", req("team_season_record", team="Manchester City", competition="eng.1")),
    ("Top 5 scorers in the Premier League", req("top_players", stat="goals", competition="eng.1", limit=5)),
    ("Top 3 assist providers in the Premier League", req("top_players", stat="assists", competition="eng.1", limit=3)),
    ("Who has scored the most goals in La Liga?", req("top_players", stat="goals", competition="esp.1", limit=10)),
    ("Show me the Premier League table", req("competition_table", competition="eng.1")),
    ("Champions League standings", req("competition_table", competition="uefa.champions")),
    ("Show me the table", req("competition_table")),
    ("Show the last 5 Manchester City vs Barcelona results", req("head_to_head", team="Manchester City", opponent="Barcelona", games=5)),
    ("Arsenal vs Leeds United head to head", req("head_to_head", team="Arsenal", opponent="Leeds United", games=5)),
    ("Compare Haaland and Foden in goals and assists", req("player_comparison", player="Haaland", opponent="Foden", stat="goals_and_assists")),
    ("Who will win the league?", req("none")),
]


def main():
    client = answer.ai_client().with_options(max_retries=2)
    misread = 0
    with db.connect() as conn:
        found = [(q, e, answer.interpret(conn, q, client).model_dump()) for q, e in CASES]
    for question, expected, got in found:
        if got != expected:
            misread += 1
            print(repr(question))
            print(f"  expected: {expected}")
            print(f"  got:      {got}")
    print(f"{misread} misread out of {len(CASES)}")
    return 1 if misread else 0


if __name__ == "__main__":
    sys.exit(main())
