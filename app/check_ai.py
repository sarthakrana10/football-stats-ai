import sys

from app import answer, db

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": None, "competition": None, "limit": None, "season": None, "venue": None, "against": None, "at_least": None}


def req(query, **fields):
    return {**BLANK, "query": query, **fields}


GOALS = req("player_recent_form", player="Erling Haaland", stat="goals", games=5)
SEASON_GOALS = req("player_season_stat", player="Erling Haaland", stat="goals", season="this")

CASES = [
    ("Erling Haaland's goals in his last 5 games", GOALS),
    ("How many goals did Levi Colwill score in his last game?", req("player_recent_form", player="Levi Colwill", stat="goals", games=1)),
    ("Pedro Neto's assists in his last game", req("player_recent_form", player="Pedro Neto", stat="assists", games=1)),
    ("Phil Foden's goals and assists in his last 3 games", req("player_recent_form", player="Phil Foden", stat="goals_and_assists", games=3)),
    ("Erling Haaland's xG in his last 5 games", req("player_recent_form", player="Erling Haaland", stat="xg", games=5)),
    ("How many minutes has Erling Haaland played in his last 5 games?", req("player_recent_form", player="Erling Haaland", stat="minutes", games=5)),
    ("Erling Haaland's chances created in his last 5 games", req("player_recent_form", player="Erling Haaland", stat="chances_created", games=5)),
    ("Erling Haaland's expected assists in his last 5 games", req("player_recent_form", player="Erling Haaland", stat="xa", games=5)),
    ("Enzo Fernández goals in his last 3 games", req("player_recent_form", player="Enzo Fernández", stat="goals", games=3)),
    ("Levi Colwill goals in his last 5 games", req("player_recent_form", player="Levi Colwill", stat="goals", games=5)),
    ("Daniel James goals in his last 5 games", req("player_recent_form", player="Daniel James", stat="goals", games=5)),
    ("Nobodyatall goals in his last 5 games", req("player_recent_form", player="Nobodyatall", stat="goals", games=5)),
    ("How many goals has Erling Haaland scored this season?", SEASON_GOALS),
    ("How many Champions League assists has Erling Haaland got this season?", req("player_season_stat", player="Erling Haaland", stat="assists", competition="uefa.champions", season="this")),
    ("Erling Haaland's xG this season", req("player_season_stat", player="Erling Haaland", stat="xg", season="this")),
    ("How many assists has Pedro Neto got this season?", req("player_season_stat", player="Pedro Neto", stat="assists", season="this")),
    ("How many goals and assists has Erling Haaland got this season?", req("player_season_stat", player="Erling Haaland", stat="goals_and_assists", season="this")),
    ("How has Manchester City performed in their last 5 games?", req("team_recent_form", team="Manchester City", games=5)),
    ("How have Manchester City done in their last 2 matches?", req("team_recent_form", team="Manchester City", games=2)),
    ("How has Arsenal performed in their last 5 games?", req("team_recent_form", team="Arsenal", games=5)),
    ("What's Manchester City's win/loss record this season?", req("team_season_record", team="Manchester City", season="this")),
    ("How many clean sheets has Arsenal kept this season?", req("team_season_record", team="Arsenal", season="this")),
    ("How many clean sheets have Manchester City kept in the Premier League?", req("team_season_record", team="Manchester City", competition="eng.1")),
    ("Top 5 scorers in the Premier League", req("top_players", stat="goals", competition="eng.1", limit=5)),
    ("Top 3 assist providers in the Premier League", req("top_players", stat="assists", competition="eng.1", limit=3)),
    ("Who has scored the most goals in La Liga?", req("top_players", stat="goals", competition="esp.1", limit=10)),
    ("Which five Premier League players create the most chances?", req("top_players", stat="chances_created", competition="eng.1", limit=5)),
    ("Most goals and assists combined in the Premier League this season", req("top_players", stat="goals_and_assists", competition="eng.1", limit=10, season="this")),
    ("Top 3 players by expected goals in the Premier League", req("top_players", stat="xg", competition="eng.1", limit=3)),
    ("Which Manchester City player has been booked the most this season?", req("top_players", team="Manchester City", stat="yellow_cards", limit=10, season="this")),
    ("Show me the Premier League table", req("competition_table", competition="eng.1")),
    ("Champions League standings", req("competition_table", competition="uefa.champions")),
    ("Show me the table", req("competition_table")),
    ("Show the last 5 Manchester City vs Barcelona results", req("head_to_head", team="Manchester City", opponent="Barcelona", games=5)),
    ("Arsenal vs Leeds United head to head", req("head_to_head", team="Arsenal", opponent="Leeds United", games=5)),
    ("How many times have Manchester City beaten Leeds United?", req("head_to_head", team="Manchester City", opponent="Leeds United")),
    ("Compare Erling Haaland and Phil Foden in goals and assists", req("player_comparison", player="Erling Haaland", opponent="Phil Foden", stat="goals_and_assists")),
    ("Who got more assists last season, Phil Foden or Erling Haaland?", req("player_comparison", player="Phil Foden", opponent="Erling Haaland", stat="assists", season="last")),
    ("Has Phil Foden or Erling Haaland had more yellow cards this season?", req("player_comparison", player="Phil Foden", opponent="Erling Haaland", stat="yellow_cards", season="this")),
    ("Compare Erling Haaland and Phil Foden by xG", req("player_comparison", player="Erling Haaland", opponent="Phil Foden", stat="xg")),
    ("How many yellow cards has Phil Foden picked up?", req("player_season_stat", player="Phil Foden", stat="yellow_cards")),
    ("Erling Haaland's away goals this season", req("player_season_stat", player="Erling Haaland", stat="goals", season="this", venue="away")),
    ("How many goals does Erling Haaland have against Chelsea?", req("player_season_stat", player="Erling Haaland", stat="goals", against="Chelsea")),
    ("How many goals has Erling Haaland scored for Manchester City this season?", req("player_season_stat", player="Erling Haaland", team="Manchester City", stat="goals", season="this")),
    ("How many goals did Erling Haaland manage during his whole time at Manchester City?", req("player_season_stat", player="Erling Haaland", team="Manchester City", stat="goals", season="every")),
    ("Erling Haaland goals for Manchester City", req("player_season_stat", player="Erling Haaland", team="Manchester City", stat="goals")),
    ("Erling Haaland minutes for Manchester City", req("player_season_stat", player="Erling Haaland", team="Manchester City", stat="minutes")),
    ("How is Phil Foden doing at Manchester City?", req("player_season_stat", player="Phil Foden", team="Manchester City", stat="goals_and_assists", season="this")),
    ("Is Erling Haaland scoring for Manchester City?", req("player_season_stat", player="Erling Haaland", team="Manchester City", stat="goals", season="this")),
    ("Phil Foden's assists, all added together", req("player_season_stat", player="Phil Foden", stat="assists", season="every")),
    ("Phil Foden assists", req("player_season_stat", player="Phil Foden", stat="assists")),
    ("Phil Foden stats", req("player_season_stat", player="Phil Foden", stat="goals_and_assists")),
    ("Erling Haaland stats this season", req("player_season_stat", player="Erling Haaland", stat="goals_and_assists", season="this")),
    ("How many has Erling Haaland got this season?", SEASON_GOALS),
    ("How many has Phil Foden scored?", req("player_season_stat", player="Phil Foden", stat="goals")),
    ("Erling Haaland tally", req("player_season_stat", player="Erling Haaland", stat="goals")),
    ("Phil Foden assist stats", req("player_season_stat", player="Phil Foden", stat="assists")),
    ("Phil Foden's assists since 2023/24", req("player_season_stat", player="Phil Foden", stat="assists", season=2023)),
    ("Manchester City's record last season", req("team_season_record", team="Manchester City", season="last")),
    ("Manchester City's top scorer", req("top_players", team="Manchester City", stat="goals", limit=10)),
    ("Manchester City's last 5 Champions League games", req("team_recent_form", team="Manchester City", games=5, competition="uefa.champions")),
    ("Which Premier League team has the most clean sheets?", req("team_ranking", stat="clean_sheets", competition="eng.1", limit=10)),
    ("Best defence in the Premier League this season", req("team_ranking", stat="goals_conceded", competition="eng.1", limit=10, season="this")),
    ("Manchester City goals in each season", req("team_by_season", team="Manchester City", stat="goals", season="every")),
    ("Manchester City's biggest win this season", req("biggest_results", team="Manchester City", stat="wins", limit=5, season="this")),
    ("Highest-scoring matches in the Premier League", req("biggest_results", stat="goals", competition="eng.1", limit=5)),
    ("Manchester City's longest unbeaten run this season", req("team_streak", team="Manchester City", stat="unbeaten", season="this")),
    ("Compare Manchester City and Arsenal this season", req("team_comparison", team="Manchester City", opponent="Arsenal", season="this")),
    ("Who has got more league points this season, Manchester City or Arsenal?", req("team_comparison", team="Manchester City", opponent="Arsenal", stat="points", competition="league", season="this")),
    ("Who has taken more points from matches they were losing at half-time, Manchester City or Arsenal?", req("not_in_data")),
    ("How many points have Manchester City picked up this season?", req("team_season_record", team="Manchester City", stat="points", competition="league", season="this")),
    ("Which club has won the most points at home this season?", req("team_ranking", stat="points", competition="league", limit=10, season="this", venue="home")),
    ("Which Premier League team has the most points?", req("competition_table", competition="eng.1")),
    ("Manchester City's points per game this season", req("none")),
    ("Who won the last Manchester City v Arsenal match?", req("head_to_head", team="Manchester City", opponent="Arsenal", games=1)),
    ("Manchester City vs Arsenal", req("head_to_head", team="Manchester City", opponent="Arsenal", games=5)),
    ("Erling Haaland's goals each season", req("player_by_season", player="Erling Haaland", stat="goals", season="every")),
    ("How many league goals has Erling Haaland scored this season?", req("player_season_stat", player="Erling Haaland", stat="goals", competition="league", season="this")),
    ("Show me the league table", req("competition_table")),
    ("Best goals per 90 in the Premier League", req("rate_ranking", stat="goals_per90", competition="eng.1", limit=10)),
    ("How many hat-tricks has Erling Haaland scored this season?", req("big_games", player="Erling Haaland", stat="goals", at_least=3, season="this")),
    ("In how many games has Erling Haaland scored this season?", req("big_games", player="Erling Haaland", stat="goals", at_least=1, season="this")),
    ("Who does Erling Haaland score against most?", req("favourite_opponents", player="Erling Haaland", stat="goals")),
    ("Has Erling Haaland won the Premier League?", req("titles", player="Erling Haaland", competition="eng.1")),
    ("Has Phil Foden ever won the league with Manchester City?", req("titles", player="Phil Foden", team="Manchester City", competition="league", season="every")),
    ("How many league titles do Arsenal have?", req("titles", team="Arsenal", competition="league")),
    ("Who won Serie A last season?", req("titles", competition="ita.1", season="last")),
    ("Who won the Premier League this season?", req("titles", competition="eng.1", season="this")),
    ("Which club has won the most Premier League titles?", req("titles", competition="eng.1")),
    ("Bundesliga winners in the last five seasons", req("titles", competition="ger.1", season="every")),
    ("Who won the last Champions League final?", req("titles", competition="uefa.champions", season="last")),
    ("Have Arsenal ever won the Champions League?", req("titles", team="Arsenal", competition="uefa.champions", season="every")),
    ("How many Champions Leagues have Arsenal won?", req("titles", team="Arsenal", competition="uefa.champions")),
    ("How many trophies have Arsenal won?", req("not_in_data")),
    ("Who will win the league?", req("none")),
    ("Fastest goal in the Premier League", req("not_in_data")),
    ("How many England goals has Phil Foden got?", req("not_in_data")),
    ("How many goals has Erling Haaland scored for Norway?", req("not_in_data")),
    ("Who is the oldest player to score in the Premier League this season?", req("not_in_data")),
    ("Which manager has won the most games with Arsenal?", req("not_in_data")),
    # Close to those, but in the data.
    ("How many minutes per goal does Erling Haaland need this season?", req("none")),
    ("How many goals has Erling Haaland scored in the English league this season?", req("player_season_stat", player="Erling Haaland", stat="goals", competition="eng.1", season="this")),
    ("Which player has won the most tackles in the Premier League this season?", req("none")),
    ("What position are Arsenal in the Premier League?", req("competition_table", competition="eng.1")),
    ("How many games have Arsenal won when Bukayo Saka didn't start?", req("none")),
    ("Who won the last Manchester City v Arsenal match on penalties?", req("head_to_head", team="Manchester City", opponent="Arsenal", games=1)),
    ("Erling Haaland's xG in 2023/24", req("player_season_stat", player="Erling Haaland", stat="xg", season=2023)),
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
