from app.answer import COMPETITIONS
from app.rules import season_name

PLAYERS = (
    "Erling Haaland, Bukayo Saka, Kylian Mbappé, Harry Kane, Lautaro Martínez, Ousmane Dembélé, Cole Palmer, Lamine Yamal, "
    "Michael Olise, Rafael Leão, Bradley Barcola, Phil Foden, Vinícius Júnior, Jamal Musiala, Christian Pulisic, Désiré Doué, "
    "Alexander Isak, Raphinha, Serhou Guirassy, Marcus Thuram, Khvicha Kvaratskhelia, Bruno Fernandes, Jude Bellingham, "
    "Florian Wirtz, Kenan Yildiz, Viktor Gyökeres, Julián Álvarez, Luis Díaz, Scott McTominay, Declan Rice"
).split(", ")
TEAMS = (
    "Arsenal, Barcelona, Bayern Munich, Inter, Paris Saint-Germain, Liverpool, Real Madrid, Borussia Dortmund, Juventus, Marseille, "
    "Manchester City, Atlético Madrid, Bayer Leverkusen, Napoli, Chelsea, Manchester United, Aston Villa, AC Milan"
).split(", ")
LEAGUES = list(COMPETITIONS)[:5]
IN_LEAGUE = [
    ("Erling Haaland", "eng.1"), ("Kylian Mbappé", "esp.1"), ("Harry Kane", "ger.1"), ("Lautaro Martínez", "ita.1"), ("Ousmane Dembélé", "fra.1"),
    ("Bukayo Saka", "eng.1"), ("Lamine Yamal", "esp.1"), ("Michael Olise", "ger.1"), ("Christian Pulisic", "ita.1"), ("Bradley Barcola", "fra.1"),
]


def some(kind, values, start, count):
    return [{kind: values[(start + i) % len(values)]} for i in range(count)]


def players(start, count):
    return some("player", PLAYERS, start, count)


def teams(start, count):
    return some("team", TEAMS, start, count)


def pairs(first, second, *found):
    return [{first: a, second: b} for a, b in found]


EVERYWHERE = [{"competition": c} for c in COMPETITIONS]
EACH_LEAGUE = [{"competition": c} for c in LEAGUES]

THIS = "season = %(season)s"
HIS = f"from player_matches_ai where player_id = %(player)s and {THIS}"
IN = "competition = %(competition)s"


def most(value, column, where, n=1):
    return (f"select player, {value} as {column} from player_matches_ai where {where} group by player_id, player "
            f"having {value} is not null order by {column} desc fetch first {n} rows with ties")


def best_rate(column, flag):
    return (f"select player, {column} from player_seasons_ai where {IN} and {THIS} and {flag} and {column} is not null "
            f"order by {column} desc fetch first 1 rows with ties")


def his_total(column):
    return f"select sum({column}) as {column} {HIS}"


FORM = {"query": "player_recent_form", "player": "{player}"}
SEASON = {"query": "player_season_stat", "player": "{player}"}
RANKED = {"query": "team_ranking", "competition": "{competition}", "limit": 5}
EACH_SEASON = {"query": "team_by_season", "team": "{team}", "season": "every"}
HIS_SEASONS = {"query": "player_by_season", "player": "{player}", "season": "every"}
RATED = {"query": "rate_ranking", "competition": "{competition}", "limit": 5}
GAMES = {"query": "big_games", "player": "{player}"}
TITLES = {"query": "titles"}
VERIFIED = [
    (["{player}'s goals in his last 5 games", "How many goals has {player} scored in his last 5 games?"], {**FORM, "stat": "goals", "games": 5}, players(0, 7)),
    (["How many assists does {player} have in his last 10 games?", "{player} assists, last 10 games"], {**FORM, "stat": "assists", "games": 10}, players(7, 5)),
    (["{player}'s goals and assists in his last 8 games"], {**FORM, "stat": "goals_and_assists", "games": 8}, players(12, 4)),
    (["What is {player}'s xG over his last 5 games?", "{player} expected goals in his last 5 games"], {**FORM, "stat": "xg", "games": 5}, players(16, 4)),
    (["How many shots has {player} had in his last 3 games?"], {**FORM, "stat": "shots", "games": 3}, players(20, 4)),
    (["How many minutes has {player} played in his last 6 games?"], {**FORM, "stat": "minutes", "games": 6}, players(24, 4)),
    (["How many goals has {player} scored this season?", "{player} goals this season"], {**SEASON, "stat": "goals"}, players(3, 7)),
    (["How many assists does {player} have this season?", "{player}'s assists this season"], {**SEASON, "stat": "assists"}, players(10, 5)),
    (["How many minutes has {player} played this season?"], {**SEASON, "stat": "minutes"}, players(15, 3)),
    (["What's {player}'s xA this season?"], {**SEASON, "stat": "xa"}, players(18, 2)),
    (["How many chances has {player} created this season?"], {**SEASON, "stat": "chances_created"}, players(20, 3)),
    (["How many shots on target does {player} have this season?"], {**SEASON, "stat": "shots_on_target"}, players(23, 3)),
    (["How many {competition} goals has {player} scored this season?", "{player}'s goals in the {competition} this season"],
     {**SEASON, "stat": "goals", "competition": "{competition}"}, pairs("player", "competition", *IN_LEAGUE[:6])),
    (["How many league goals has {player} scored this season?"], {**SEASON, "stat": "goals", "competition": "league"}, players(5, 2)),
    (["How many goals has {player} scored for {team} in the last five seasons?"], {**SEASON, "team": "{team}", "stat": "goals", "season": "every"},
     pairs("player", "team", ("Kylian Mbappé", "Paris Saint-Germain"), ("Florian Wirtz", "Bayer Leverkusen"))),
    (["How has {team} performed in their last 5 games?", "{team}'s last 5 results"], {"query": "team_recent_form", "team": "{team}", "games": 5}, teams(0, 6)),
    (["How have {team} done in their last 10 matches?"], {"query": "team_recent_form", "team": "{team}", "games": 10}, teams(6, 4)),
    (["What's {team}'s win/loss record this season?", "{team}'s record this season"], {"query": "team_season_record", "team": "{team}"}, teams(10, 5)),
    (["How many clean sheets has {team} kept this season?", "How many goals has {team} conceded this season?"], {"query": "team_season_record", "team": "{team}"}, teams(15, 5)),
    (["Top 5 scorers in the {competition}", "Who are the top 5 goalscorers in the {competition} this season?"],
     {"query": "top_players", "stat": "goals", "competition": "{competition}", "limit": 5}, EVERYWHERE),
    (["Top 10 assist providers in the {competition}"], {"query": "top_players", "stat": "assists", "competition": "{competition}", "limit": 10}, EVERYWHERE),
    (["Show me the {competition} table", "{competition} standings"], {"query": "competition_table", "competition": "{competition}"}, EVERYWHERE),
    (["Show the last 5 {team} vs {opponent} results", "{team} against {opponent}: last 5 meetings"],
     {"query": "head_to_head", "team": "{team}", "opponent": "{opponent}", "games": 5},
     pairs("team", "opponent", ("Arsenal", "Chelsea"), ("Real Madrid", "Barcelona"), ("Bayern Munich", "Borussia Dortmund"), ("Inter", "Juventus"),
           ("Paris Saint-Germain", "Marseille"), ("Liverpool", "Manchester City"), ("Napoli", "AC Milan"))),
    (["What is {team}'s record against {opponent}?", "How many times have {team} beaten {opponent}?"],
     {"query": "head_to_head", "team": "{team}", "opponent": "{opponent}"},
     pairs("team", "opponent", ("Aston Villa", "Manchester United"), ("Atlético Madrid", "Real Madrid"))),
    (["Compare {player} and {opponent} in goals and assists", "{player} vs {opponent}: goals and assists this season"],
     {"query": "player_comparison", "player": "{player}", "opponent": "{opponent}", "stat": "goals_and_assists"},
     pairs("player", "opponent", ("Erling Haaland", "Harry Kane"), ("Bukayo Saka", "Lamine Yamal"), ("Kylian Mbappé", "Vinícius Júnior"),
           ("Phil Foden", "Cole Palmer"), ("Lautaro Martínez", "Marcus Thuram"), ("Florian Wirtz", "Jamal Musiala"), ("Raphinha", "Rafael Leão"))),
    (["Who has more yellow cards this season, {player} or {opponent}?"], {"query": "player_comparison", "player": "{player}", "opponent": "{opponent}", "stat": "yellow_cards"},
     pairs("player", "opponent", ("Declan Rice", "Bruno Fernandes"))),
    (["Compare {player} and {opponent} by xG this season"], {"query": "player_comparison", "player": "{player}", "opponent": "{opponent}", "stat": "xg"},
     pairs("player", "opponent", ("Viktor Gyökeres", "Alexander Isak"))),
    (["Top 5 teams by clean sheets in the {competition} this season"], {**RANKED, "stat": "clean_sheets"}, EACH_LEAGUE[:2]),
    (["Top 5 best defences in the {competition} last season"], {**RANKED, "stat": "goals_conceded", "season": "last"}, EACH_LEAGUE[2:3]),
    (["Top 5 teams by away wins in the {competition} this season"], {**RANKED, "stat": "wins", "venue": "away"}, EACH_LEAGUE[3:4]),
    (["{team}'s goals in each season"], {**EACH_SEASON, "stat": "goals"}, teams(2, 2)),
    (["How many clean sheets has {team} kept in each season?"], {**EACH_SEASON, "stat": "clean_sheets"}, teams(4, 2)),
    (["{team}'s 3 biggest wins this season"], {"query": "biggest_results", "team": "{team}", "stat": "wins", "limit": 3}, teams(0, 2)),
    (["Top 3 biggest defeats for {team} last season"], {"query": "biggest_results", "team": "{team}", "stat": "losses", "limit": 3, "season": "last"}, teams(14, 1)),
    (["Top 5 highest-scoring matches in the {competition} this season"], {"query": "biggest_results", "stat": "goals", "competition": "{competition}", "limit": 5}, EACH_LEAGUE[4:]),
    (["What is {team}'s longest unbeaten run this season?"], {"query": "team_streak", "team": "{team}", "stat": "unbeaten"}, teams(2, 2)),
    (["{team}'s longest winning run last season"], {"query": "team_streak", "team": "{team}", "stat": "wins", "season": "last"}, teams(10, 2)),
    (["Compare {team} and {opponent} this season"], {"query": "team_comparison", "team": "{team}", "opponent": "{opponent}"},
     pairs("team", "opponent", ("Arsenal", "Liverpool"), ("Real Madrid", "Atlético Madrid"))),
    (["Who won more games last season, {team} or {opponent}?"], {"query": "team_comparison", "team": "{team}", "opponent": "{opponent}", "season": "last"},
     pairs("team", "opponent", ("Inter", "Napoli"), ("Chelsea", "Aston Villa"))),
    (["Who got more league points last season, {team} or {opponent}?"],
     {"query": "team_comparison", "team": "{team}", "opponent": "{opponent}", "stat": "points", "competition": "league", "season": "last"},
     pairs("team", "opponent", ("AC Milan", "Juventus"), ("Arsenal", "Real Madrid"))),
    (["How many points did {team} get last season?"], {"query": "team_season_record", "team": "{team}", "stat": "points", "competition": "league", "season": "last"}, teams(5, 2)),
    (["Top 5 teams by away points in the {competition} this season"], {**RANKED, "stat": "points", "venue": "away"}, EACH_LEAGUE[1:2]),
    (["{player}'s assists in each season"], {**HIS_SEASONS, "stat": "assists"}, players(6, 2)),
    (["How many goals and assists has {player} got in each season?"], {**HIS_SEASONS, "stat": "goals_and_assists"}, players(12, 2)),
    (["Top 5 players by xG per 90 in the {competition} this season"], {**RATED, "stat": "xg_per90"}, EACH_LEAGUE[:2]),
    (["Top 5 best finishers in the {competition} this season"], {**RATED, "stat": "goals_per_shot"}, EACH_LEAGUE[2:3]),
    (["Top 5 players by assists per 90 in the {competition} this season"], {**RATED, "stat": "assists_per90"}, EACH_LEAGUE[3:4]),
    (["How many hat-tricks has {player} scored in the last five seasons?"], {**GAMES, "stat": "goals", "at_least": 3, "season": "every"}, [{"player": "Erling Haaland"}, {"player": "Harry Kane"}]),
    (["In how many games has {player} had at least 3 shots this season?"], {**GAMES, "stat": "shots", "at_least": 3}, players(2, 1)),
    (["In how many games has {player} got an assist this season?"], {**GAMES, "stat": "assists", "at_least": 1}, players(8, 1)),
    (["Who does {player} score against most?"], {"query": "favourite_opponents", "player": "{player}", "stat": "goals"}, players(0, 2)),
    (["Which teams has {player} got the most assists against?"], {"query": "favourite_opponents", "player": "{player}", "stat": "assists"}, players(21, 2)),
    (["Has {player} won the {competition}?"], {**TITLES, "player": "{player}", "competition": "{competition}"}, pairs("player", "competition", ("Harry Kane", "ger.1"), ("Cole Palmer", "eng.1"), ("Bukayo Saka", "uefa.champions"))),
    (["How many league titles do {team} have?", "How many times have {team} won the league?"], {**TITLES, "team": "{team}", "competition": "league"}, [{"team": "Juventus"}, {"team": "Bayern Munich"}]),
    (["Who won the {competition} last season?"], {**TITLES, "competition": "{competition}", "season": "last"}, EACH_LEAGUE),
    (["Who won the last Champions League final?"], {**TITLES, "competition": "uefa.champions", "season": "last"}, [{}]),
    (["How many times have {team} won the Champions League?"], {**TITLES, "team": "{team}", "competition": "uefa.champions"}, [{"team": "Real Madrid"}]),
    (["Which club has won the most {competition} titles?"], {**TITLES, "competition": "{competition}"}, EACH_LEAGUE[:1]),
    # The cases below have hand-written SQL, which checks the Answer without the app's own code.
    (["How many goals has {player} scored away from home this season?", "{player}'s away goals this season"], f"select sum(goals) as goals {HIS} and not at_home", players(0, 10)),
    (["How many assists has {player} got in home games this season?"], f"select sum(assists) as assists {HIS} and at_home", players(10, 6)),
    (["How many goals did {player} score last season?", "{player} goals last season"],
     "select sum(goals) as goals from player_matches_ai where player_id = %(player)s and season = %(season)s - 1", players(16, 9)),
    (["How many assists did {player} get in {two_seasons_ago}?"],
     "select sum(assists) as assists from player_matches_ai where player_id = %(player)s and season = %(season)s - 2", players(0, 7)),
    (["How many goals has {player} scored against {opponent} over the last five seasons?", "{player}'s goals against {opponent} in the last five seasons"],
     "select sum(goals) as goals from player_matches_ai where player_id = %(player)s and opponent = %(opponent)s",
     pairs("player", "opponent", ("Erling Haaland", "Arsenal"), ("Bukayo Saka", "Chelsea"), ("Harry Kane", "Borussia Dortmund"), ("Lautaro Martínez", "Juventus"),
           ("Ousmane Dembélé", "Marseille"), ("Vinícius Júnior", "Barcelona"), ("Lamine Yamal", "Real Madrid"), ("Phil Foden", "Manchester United"),
           ("Rafael Leão", "Inter"))),
    (["In how many games has {player} scored this season?", "How many matches has {player} scored in this season?"],
     f"select count(*) filter (where goals > 0) as games_scored_in {HIS} having count(*) > 0", players(13, 8)),
    (["How many times has {player} scored two or more goals in a game this season?"],
     f"select count(*) filter (where goals >= 2) as games_with_two {HIS} having count(*) > 0", players(0, 6)),
    (["Who has the highest goals per 90 in the {competition} this season?"], best_rate("goals_per90", "qualified_minutes"), EACH_LEAGUE),
    (["Who is the best finisher in the {competition} this season?", "Who is the most clinical player in the {competition} this season?"],
     best_rate("goals_per_shot", "qualified_shots"), EACH_LEAGUE),
    (["Which player has the highest pass completion percentage in the {competition} this season?"], best_rate("pass_completion_pct", "qualified_minutes"), EACH_LEAGUE),
    (["Who has scored the most goals for {team} this season in all competitions?"], most("sum(goals)", "goals", f"team_id = %(team)s and {THIS}"), teams(0, 9)),
    (["Who has the most assists for {team} this season in all competitions?"], most("sum(assists)", "assists", f"team_id = %(team)s and {THIS}"), teams(9, 7)),
    (["Who scored the most goals in the {competition} last season?", "Which player had the most {competition} goals last season?"],
     most("sum(goals)", "goals", f"{IN} and season = %(season)s - 1"), EVERYWHERE),
    (["Top 3 scorers in the {competition} in {two_seasons_ago}"], most("sum(goals)", "goals", f"{IN} and season = %(season)s - 2", 3), EACH_LEAGUE),
    (["Who has scored the most goals across all competitions this season?"], most("sum(goals)", "goals", THIS), [{}]),
    (["Who scored the most goals across all competitions last season?"], most("sum(goals)", "goals", "season = %(season)s - 1"), [{}]),
    (["Show {player}'s goals by season", "How many goals has {player} scored in each season?"],
     "select season, sum(goals) as goals from player_matches_ai where player_id = %(player)s group by season", players(0, 6)),
    (["How many goals has {team} scored away from home this season in all competitions?"],
     f"select sum(away_score) as away_goals from matches where away_team_id = %(team)s and {THIS}", teams(2, 4)),
    (["How many away games has {team} won this season in all competitions?"],
     f"select count(*) filter (where away_score > home_score) as away_wins from matches where away_team_id = %(team)s and {THIS} having count(*) > 0", teams(8, 4)),
    (["How many yellow cards has {player} picked up this season?"], his_total("yellow_cards"), players(20, 4)),
    (["Top 5 players by chances created in the {competition} this season"], most("sum(chances_created)", "chances_created", f"{IN} and {THIS}", 5), EVERYWHERE),
    (["Top 10 players by xG in the {competition} this season"], most("sum(xg)", "xg", f"{IN} and {THIS}", 10), EVERYWHERE),
    (["Who has the most yellow cards in the {competition} this season?"], most("sum(yellow_cards)", "yellow_cards", f"{IN} and {THIS}"), EVERYWHERE),
    (["Who has the most goals and assists combined in the {competition} this season?"], most("sum(goals + assists)", "goals_and_assists", f"{IN} and {THIS}"), EVERYWHERE),
]

COMPUTED = [
    (["How many goals has {player} scored in games he started this season?"], f"select sum(goals) as goals {HIS} and started", players(7, 6)),
    (["What is {player}'s goals per 90 this season across all competitions?"],
     f"select 90 * sum(goals) / sum(minutes) as goals_per90 {HIS} and minutes is not null", players(4, 7)),
    (["What is {player}'s xG per 90 in the {competition} this season?"],
     f"select 90 * sum(xg) / sum(minutes) as xg_per90 {HIS} and {IN} and xg is not null and minutes is not null", pairs("player", "competition", *IN_LEAGUE[:8])),
    (["What percentage of {player}'s shots have been on target this season across all competitions?"],
     f"select 100 * sum(shots_on_target) / nullif(sum(shots), 0) as shots_on_target_pct {HIS} and shots is not null and shots_on_target is not null", players(18, 7)),
    (["What is {player}'s pass completion percentage this season across all competitions?"],
     f"select 100 * sum(accurate_passes) / nullif(sum(passes), 0) as pass_completion_pct {HIS} and passes is not null and accurate_passes is not null", players(21, 7)),
    (["How many tackles has {player} won this season?"], his_total("tackles_won"), players(26, 4)),
    (["How many interceptions has {player} made this season?"], his_total("interceptions"), players(21, 3)),
    (["How many fouls has {player} committed this season?"], his_total("fouls_committed"), players(5, 3)),
    (["How many times has {player} been fouled this season?"], his_total("fouls_suffered"), players(11, 4)),
    (["How many big chances has {player} created this season?"], his_total("big_chances_created"), players(6, 4)),
    (["Which player has had the most shots on target in the {competition} this season?"], most("sum(shots_on_target)", "shots_on_target", f"{IN} and {THIS}"), EVERYWHERE),
    (["Who has scored the most goals this season: {player}, {second} or {third}?"],
     most("sum(goals)", "goals", f"player_id in (%(player)s, %(second)s, %(third)s) and {THIS}"),
     [{"player": a, "second": b, "third": c} for a, b, c in (
         ("Erling Haaland", "Harry Kane", "Kylian Mbappé"), ("Bukayo Saka", "Cole Palmer", "Phil Foden"), ("Lamine Yamal", "Raphinha", "Vinícius Júnior"))]),
    (["How many goals has {player} scored since 1 October {year}?"], f"select sum(goals) as goals {HIS} and match_date >= make_date(%(season)s, 10, 1)", players(1, 4)),
    # Close to what is declined below.
    (["In how many games has {player} played the full 90 minutes this season?"], f"select count(*) filter (where minutes >= 90) as full_games {HIS} having count(*) > 0", players(2, 1)),
    (["How many goals has {player} scored in the Spanish league this season?"], f"{his_total('goals')} and competition = 'esp.1'", players(2, 1)),
]

# The data doesn't have these, so the only right reply is the refusal.
DECLINED = [
    (["Who scored the fastest goal in the {competition} this season?"], None, EACH_LEAGUE[:1]),
    (["How many goals has {player} scored for his national team?"], None, players(3, 1)),
    (["How many {country} goals has {player} got?"], None, [{"country": "France", "player": "Ousmane Dembélé"}]),
    (["How old is {player}?"], None, players(8, 1)),
    (["How many trophies have {team} won?"], None, teams(0, 1)),
    (["Which manager has won the most games with {team}?"], None, teams(5, 1)),
]


def questions(season):
    for answer_type, templates in (("verified", VERIFIED), ("computed", COMPUTED), ("declined", DECLINED)):
        for wordings, reference, fills in templates:
            for i, fill in enumerate(fills):
                words = {**fill, "two_seasons_ago": season_name(season - 2), "year": season}
                if "competition" in fill:
                    words["competition"] = COMPETITIONS[fill["competition"]]
                yield {"answer_type": answer_type, "question": wordings[i % len(wordings)].format(**words), "reference": reference, "names": fill}
