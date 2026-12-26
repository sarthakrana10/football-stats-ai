import json

import pytest
from fastapi.testclient import TestClient

from app import answer, db
from app.main import app, get_client, get_conn, get_run_sql
from tests.stand_in import StandInAI

BLANK = {"player": None, "team": None, "opponent": None, "stat": None, "games": 1, "competition": None, "limit": None}


def form(player):
    return {**BLANK, "query": "player_recent_form", "player": player, "stat": "goals"}


def team(name):
    return {**BLANK, "query": "team_recent_form", "team": name}


def computed(where):
    return {**BLANK, "query": "none", "computed": [{"sql": f"select player, goals from player_seasons_ai where season = 2026 and {where}", "headline": "{1.player} has {1.goals} goals"}]}


def play(conn, number, season, day, home, away, players):
    match = {
        "id": f"9{number}", "competition": "eng.1", "season": season, "kickoff": f"{season}-10-{day}T15:00Z",
        "home_team_id": home[0], "away_team_id": away[0], "home_score": 1, "away_score": 0,
        "home_shootout": None, "away_shootout": None,
    }
    appearances = [
        {"player_id": pid, "player_name": name, "team_id": tid, "started": True, "stats": {"totalGoals": 1, "goalAssists": 0}}
        for pid, name, tid in players
    ]
    db.save_match(conn, match, [home, away], appearances)


def career(conn, number, player, games, season=2026, club=("905", "Al Nassr")):
    for i in range(games):
        play(conn, f"{number}{i:02}", season, 10 + i, club, ("906", "Al Hilal"), [(*player, club[0])])


@pytest.fixture
def ask(conn):
    """Asks once, as it was typed. The AI reads the question as the given request."""
    conn.execute("savepoint test_candidates")
    app.dependency_overrides[get_conn] = lambda: conn
    app.dependency_overrides[get_run_sql] = lambda: lambda sql, timeout_ms: [{"player": "Ann Bee", "goals": 3}]

    def post(question, request=None, **extra):
        post.ai = StandInAI(lambda _: request, extra.pop("rewrites", None))
        app.dependency_overrides[get_client] = lambda: post.ai
        return TestClient(app).post("/api/ask", json={"question": question, **extra}).json()

    yield post
    app.dependency_overrides.clear()
    conn.execute("rollback to savepoint test_candidates")


def logged(conn, body):
    row = conn.execute("select answer_status, answer_type, failed_step from questions where id = %s", (body["question_id"],)).fetchone()
    return tuple(row.values())


def offered(body):
    """Each name asked about, as typed, with the names offered for it."""
    return [(group["written"], [o["name"] for o in group["options"]]) for group in body.get("candidates", [])]


HAALAND = "253989"
STARS = {
    "Erling Haaland": "Manchester City", "Mohamed Salah": "Liverpool", "Kylian Mbappé": "Real Madrid", "Khvicha Kvaratskhelia": "Paris Saint-Germain", "Robert Lewandowski": "Barcelona",
    "Viktor Gyökeres": "Arsenal", "Jude Bellingham": "Real Madrid", "Vinícius Júnior": "Real Madrid", "Ousmane Dembélé": "Paris Saint-Germain", "Harry Kane": "Bayern Munich",
    "Harry Wilson": "Fulham", "Lautaro Martínez": "Internazionale", "Emiliano Martínez": "Aston Villa", "Ben White": "Arsenal", "Heung-Min Son": "Tottenham Hotspur",
    "Romano Schmid": "Werder Bremen", "Paulo Dybala": "AS Roma", "Rafael Leão": "AC Milan", "Milan Skriniar": "Paris Saint-Germain", "Kenan Yildiz": "Juventus", "Ashley Young": "Ipswich Town",
    "Bruno Fernandes": "Manchester United", "Kevin De Bruyne": "Napoli", "Thierry Correia": "Valencia", "Rico Henry": "Brentford", "Virgil van Dijk": "Liverpool", "Wayne Hennessey": "Nottingham Forest",
}


@pytest.fixture
def stars(conn):
    known = {row["name"]: row["id"] for table in ("teams", "players") for row in conn.execute(f"select id, name from {table}")}
    for i, (name, club) in enumerate(STARS.items()):
        team = known.setdefault(club, f"c{i}")
        play(conn, f"s{i}", 2026, 13 + i % 18, (team, club), ("906", "Al Hilal"), [(known.get(name, f"p{i}"), name, team)])


@pytest.mark.parametrize("typed, first", [
    ("Haaland", "Erling Haaland"), ("ERLING", "Erling Haaland"), ("tottenham", "Tottenham Hotspur"), ("Son", "Heung-Min Son"), ("skriniar", "Milan Skriniar"), ("Vini\u0301cius", "Vinícius Júnior"),
])
def test_part_of_a_name_has_to_be_picked_with_the_likeliest_first(ask, stars, conn, typed, first):
    body = ask(f"{typed} last 5")
    [(_, options)] = offered(body)
    assert options[0] == first and len(options) <= 5
    assert "headline" not in body
    assert ask.ai.sent == []


def test_a_held_question_is_not_logged_and_does_not_count(ask, stars, conn):
    before = [conn.execute(f"select count(*) as n from {t}").fetchone()["n"] for t in ("questions", "asks")]
    body = ask("haaland goals")
    assert body["message"] == "Who did you mean by “haaland”?" and "question_id" not in body
    assert [conn.execute(f"select count(*) as n from {t}").fetchone()["n"] for t in ("questions", "asks")] == before


def test_a_choice_has_an_id_a_name_and_a_club_and_says_where_it_was_typed(ask, stars):
    [group] = ask("goals by haaland, HAALAND")["candidates"]
    assert (group["written"], group["at"]) == ("haaland", [[9, 16], [18, 25]])
    assert group["options"][0] == {"id": HAALAND, "name": "Erling Haaland", "club": "Manchester City"}
    assert "club" not in ask("tottenham")["candidates"][0]["options"][0]


@pytest.mark.parametrize("question, ids", [("Erling Haaland last 1", {"Erling Haaland": HAALAND}), ("erling haaland last 1", {"Erling Haaland": HAALAND})])
def test_a_picked_name_is_answered(ask, stars, question, ids):
    body = ask(question, form("Erling Haaland"), chosen=ids)
    assert body["headline"] == "Erling Haaland (Manchester City): 1 goal in his last 1 game"
    assert body["request"]["player"] == "Erling Haaland"


@pytest.mark.parametrize("ids", [{"Erling Haaland": "p1"}, {"Erling Haaland": "nobody"}, {"Haaland": HAALAND}, {"Mohamed Salah": "p1"}])
def test_an_id_that_does_not_match_a_full_name_in_the_question_is_no_pick(ask, stars, ids):
    assert offered(ask("Haaland last 1", chosen=ids))[0][0] == "Haaland"
    body = ask("Erling Haaland last 1", form("Erling Haaland"), chosen=ids)
    assert body["names"]["Erling Haaland"] == HAALAND


@pytest.mark.parametrize("question", ["Top scorers in La Liga", "Best young players this season", "How many goals were scored in the Champions League this season?", "premier leauge top scorers", "who scored most goals"])
def test_a_question_with_no_name_is_not_held(ask, stars, question):
    body = ask(question, computed("competition = 'uefa.champions'" if "Champions" in question else "competition = 'esp.1'" if "La Liga" in question else "competition = 'eng.1'"))
    assert body["headline"] == "Ann Bee has 3 goals"


@pytest.mark.parametrize("word", ["united", "City", "madrid"])
def test_a_word_shared_by_several_clubs_lists_them(ask, conn, word):
    for i, club in enumerate(["Leeds United", "Manchester United", "Manchester City", "Hull City", "Real Madrid", "Atlético Madrid"]):
        play(conn, f"u{i}", 2026, 11 + i, (f"u{i}", club), ("906", "Al Hilal"), [(f"u{i}", f"Player {i}", f"u{i}")])
    [(_, options)] = offered(ask(word))
    assert len(options) > 1 and all(word.lower() in o.lower() for o in options)


@pytest.mark.usefixtures("read_by_ai")
def test_two_players_with_the_same_full_name_are_both_listed_and_the_pick_is_the_one_answered(ask, conn):
    career(conn, "v", ("v1", "Vitinha"), 3, club=("c1", "Paris Saint-Germain"))
    career(conn, "w", ("v2", "Vitinha"), 1, club=("c2", "Genoa"))
    [group] = ask("vitinha goals")["candidates"]
    assert [(o["id"], o["club"]) for o in group["options"]] == [("v1", "Paris Saint-Germain"), ("v2", "Genoa")]
    assert ask("Vitinha goals", form("Vitinha"), chosen={"Vitinha": "v2"})["headline"].startswith("Vitinha (Genoa): ")
    sent = json.loads(ask.ai.sent[0][1])
    assert sent["found"]["players"] == {"Vitinha": ["Vitinha (Genoa, player_id v2)"]}


def test_the_best_known_player_is_listed_first(ask, conn):
    career(conn, "a", ("p1", "Aaron Ronaldo"), 2)
    career(conn, "b", ("p2", "Ronaldo Lima"), 1)
    career(conn, "c", ("p3", "Bo Ronaldo"), 9, 2024)
    career(conn, "d", ("p4", "Cy Ronaldo"), 5, 2024)
    assert offered(ask("ronaldo")) == [("ronaldo", ["Bo Ronaldo", "Aaron Ronaldo", "Cy Ronaldo", "Ronaldo Lima"])]


# Full names and Nicknames typed exactly

def club_id(conn, club):
    return conn.execute("select id from teams where name = %s", (club,)).fetchone()["id"]


@pytest.mark.parametrize("typed, club", [
    ("Arsenal", "Arsenal"), ("ARSENAL", "Arsenal"), ("real madrid", "Real Madrid"), ("atletico madrid", "Atlético Madrid"), ("Spurs", "Tottenham Hotspur"), ("man utd", "Manchester United"),
    ("Man-Utd", "Manchester United"), ("Man U", "Manchester United"), ("psg", "Paris Saint-Germain"), ("Barça", "Barcelona"), ("roma", "AS Roma"), ("milan", "AC Milan"),
])
def test_a_club_typed_by_its_full_name_or_nickname_is_answered_without_a_pick(ask, clubs, conn, typed, club):
    body = ask(f"{typed} last 5 games", team(club))
    assert body["headline"].startswith(club) and body["names"][club] == club_id(conn, club)
    assert "rewritten" not in body and len(ask.ai.sent) == 1


@pytest.mark.parametrize("typed, player", [
    ("Erling Haaland", "Erling Haaland"), ("ERLING HAALAND", "Erling Haaland"), ("kylian mbappe", "Kylian Mbappé"), ("vinicius jr", "Vinícius Júnior"), ("heung min son", "Heung-Min Son"),
    ("milan skriniar", "Milan Skriniar"), ("ashley young", "Ashley Young"),
])
def test_a_player_typed_by_his_full_name_is_answered_without_a_pick(ask, stars, conn, typed, player):
    body = ask(f"{typed} goals last 1", form(player))
    assert body["headline"].startswith(f"{player} (") and player in body["names"]
    assert list(json.loads(ask.ai.sent[0][1])["found"]["players"]) == [player]


@pytest.mark.parametrize("ai_writes", ["Tottenham Hotspur", "Tottenham"])
def test_the_ai_reads_a_nickname_as_the_full_name(ask, stars, ai_writes):
    assert ask("spurs last 5 games", team(ai_writes))["headline"].startswith("Tottenham Hotspur")
    sent = json.loads(ask.ai.sent[0][1])
    assert sent["question"] == "Tottenham Hotspur last 5 games" and sent["found"]["teams"] == {"Tottenham Hotspur": ["Tottenham Hotspur"]}


def test_an_answer_about_another_club_than_the_one_typed_is_never_shown(ask, clubs):
    assert "headline" not in ask("Spurs last 5 games", WRONG)


def test_a_club_whose_name_is_part_of_a_players_is_settled_and_a_longer_name_wins(ask, conn):
    play(conn, "e1", 2026, 11, ("e1", "Everton"), ("906", "Al Hilal"), [("e2", "Everton Pereira", "e1")])
    assert ask("everton last 5 games", team("Everton"))["headline"].startswith("Everton")
    assert ask("everton pereira goals last 1", form("Everton Pereira"))["headline"].startswith("Everton Pereira (Everton)")
    assert not json.loads(ask.ai.sent[0][1])["found"]["teams"]


@pytest.mark.parametrize("question, written", [("everton periera goals", "everton"), ("Everton Zzyzx goals", "Everton"), ("Inter Zzyzx goals", "Inter"), ("bayern leverkusen goals", "bayern")])
def test_a_club_beside_a_word_that_may_belong_to_a_longer_name_is_still_asked_about(ask, clubs, conn, question, written):
    play(conn, "e1", 2026, 11, ("e1", "Everton"), ("906", "Al Hilal"), [("e2", "Everton Pereira", "e1")])
    assert written in [w for w, _ in offered(ask(question))]
    assert ask.ai.sent == []


@pytest.mark.parametrize("question, written", [
    ("Milan Baros goals", ["Milan", "Baros"]), ("David Villa goals", ["David", "Villa"]), ("Everton Ribeiro goals", ["Everton", "Ribeiro"]), ("goals by Milan Reus", ["Milan", "Reus"]),
])
def test_a_club_inside_the_name_of_a_player_we_do_not_have_is_never_settled(ask, clubs, conn, question, written):
    play(conn, "e1", 2026, 11, ("e1", "Everton"), ("906", "Al Hilal"), [("e3", "Tiago Barros", "e1"), ("e4", "David Raya", "e1"), ("e5", "Rafael Ribeiro", "e1"), ("e6", "Bo Reus", "e1")])
    play(conn, "e2", 2026, 12, ("e7", "Aston Villa"), ("906", "Al Hilal"), [("e8", "Ed Foe", "e7")])
    assert [w for w, _ in offered(ask(question, team("Everton")))] == written
    assert ask.ai.sent == []


def test_a_club_stays_settled_beside_a_misspelled_ordinary_word_that_is_also_like_a_name(ask, stars, conn):
    play(conn, "e1", 2026, 11, ("e1", "Everton"), ("906", "Al Hilal"), [("e3", "Erwan Colas", "e1")])
    assert offered(ask("arsenal golas")) == [("golas", ["Erwan Colas"])]


@pytest.mark.parametrize("question, settled", [
    ("spurs erling haaland goals", {"Tottenham Hotspur", "Erling Haaland"}), ("Erling Haaland Arsenal goals", {"Arsenal", "Erling Haaland"}), ("arsenal spurs goals", {"Arsenal", "Tottenham Hotspur"}),
    ("arsenal assits", {"Arsenal"}), ("Erling Haaland assits", {"Erling Haaland"}),
])
def test_a_full_name_beside_another_or_beside_a_misspelled_ordinary_word_is_settled(ask, stars, question, settled):
    ask(question, computed("true"))
    found = json.loads(ask.ai.sent[0][1])["found"]
    assert {*found["players"], *found["teams"]} == settled


def test_a_players_full_name_that_is_part_of_anothers_is_still_asked_about(ask, conn):
    play(conn, "g1", 2026, 11, ("c1", "Chelsea B"), ("906", "Al Hilal"), [("g1", "Pedrinho", "c1"), ("g2", "João Pedrinho", "c1")])
    assert offered(ask("Pedrinho goals")) == [("Pedrinho", ["Pedrinho", "João Pedrinho"])]
    assert "candidates" not in ask("João Pedrinho goals last 1", form("João Pedrinho"))


def test_a_full_name_that_is_also_an_ordinary_word_is_still_asked_about(ask, conn):
    play(conn, "n1", 2026, 11, ("n1", "Nice"), ("906", "Al Hilal"), [("n2", "Best", "n1")])
    assert offered(ask("nice goals")) == [("nice", ["Nice"])]
    assert offered(ask("best goals last 5", form("Best"))) == [("best", ["Best"])]


def test_a_settled_name_is_not_asked_about_beside_one_that_is(ask, stars):
    assert [w for w, _ in offered(ask("Spurs or Arsenal or salah"))] == ["salah"]


def test_none_of_these_for_a_full_name_still_holds(ask, stars):
    assert ask("Arsenal last 5", team("Arsenal"), chosen={"Arsenal": None})["message"] == answer.nobody("Arsenal")


def test_a_name_only_the_ai_read_is_placed_in_the_question_the_page_gets_with_it(ask, stars):
    """The nickname was written out, so the places are in the longer question."""
    request = {**BLANK, "query": "player_recent_form", "player": "White", "stat": "goals"}
    body = ask("Spurs and white goals", request)
    [group] = body["candidates"]
    [[start, end]] = group["at"]
    assert body["rewritten"][start:end] == group["written"] == "white"
    again = ask("Spurs and white goals", form("Ben White"), rewritten="Tottenham Hotspur and Ben White goals", chosen={"Ben White": group["options"][0]["id"]})
    assert "candidates" not in again and [system for system, _ in ask.ai.sent][0] == answer.PICK


def test_buttons_about_a_name_typed_in_full_keep_its_id(ask, stars, conn):
    body = ask("spurs last 5 games", team("Tottenham Hotspur"))
    for chip in body["card"]["chips"]:
        assert "candidates" not in ask(chip, team("Tottenham Hotspur"), chosen=body["names"]), chip


# Two names and "None of these"

@pytest.mark.parametrize("question, written", [
    ("halland or mbape", ["halland", "mbape"]), ("salah, kane and mbappe", ["salah", "kane", "mbappe"]), ("Haaland, Kane and Son goals", ["Haaland", "Kane", "Son"]),
    ("haaland vs man utd", ["haaland"]), ("harry cane goals", ["harry cane"]), ("thierry henry goals", ["thierry henry"]), ("real madird form", ["real madird"]),
    ("kevin de bruyn assists", ["kevin de bruyn"]), ("arsenal halland", ["arsenal", "halland"]), ("mbappe haaland comparison", ["mbappe", "haaland"]), ("halland mbape", ["halland", "mbape"]),
])
def test_every_name_is_asked_about_once_in_the_order_written(ask, stars, question, written):
    assert [w for w, _ in offered(ask(question))] == written


def test_a_picked_name_is_not_asked_about_beside_one_that_was_not(ask, stars):
    assert [w for w, _ in offered(ask("Erling Haaland or salah", chosen={"Erling Haaland": HAALAND}))] == ["salah"]


def test_none_of_these_for_a_player_outside_the_data_says_so(ask, stars):
    assert offered(ask("Wayne Rooney goals")) == [("Wayne Rooney", ["Wayne Hennessey"])]
    body = ask("Wayne Rooney goals", form("Wayne Rooney"), chosen={"Wayne Rooney": None})
    assert body["message"] == answer.nobody("Wayne Rooney")
    assert json.loads(ask.ai.sent[0][1])["unknown"] == ["Wayne Rooney"]


def test_none_of_these_for_an_ordinary_word_still_gets_an_answer(ask, stars):
    assert offered(ask("goals by a sonn")) != []
    assert ask("goals by a sonn", computed("true"), chosen={"sonn": None})["headline"] == "Ann Bee has 3 goals"


def test_a_word_like_no_name_is_not_asked_about(ask, stars):
    assert ask("zzyzx goals", form("zzyzx"))["message"] == answer.nobody("zzyzx")


@pytest.mark.parametrize("sql, reply", [("", ""), ("select player, goals from player_seasons_ai where season = 2026 and player ilike '%rooney%'", "{1.player} has {1.goals} goals")])
def test_a_computed_answer_never_uses_a_player_outside_the_data(ask, stars, conn, sql, reply):
    request = {**computed("true"), "computed": [{"sql": sql, "headline": reply}]}
    body = ask("Wayne Rooney away goals", request, chosen={"Wayne Rooney": None})
    assert body["message"] == answer.nobody("Wayne Rooney")
    assert logged(conn, body) == ("no data", None, None)


def test_a_pick_does_not_settle_part_of_a_longer_name(ask, conn):
    play(conn, "g1", 2026, 11, ("c1", "Chelsea B"), ("906", "Al Hilal"), [("g1", "Pedro", "c1"), ("g2", "João Pedro", "c1")])
    ask("Pedro and João Pedro goals", computed("true"), chosen={"Pedro": "g1"})
    assert set(json.loads(ask.ai.sent[0][1])["found"]["players"]) == {"Pedro", "João Pedro"}


def test_names_with_a_comma_between_them_are_never_one_longer_name(ask, conn):
    play(conn, "g1", 2026, 11, ("c1", "Internazionale"), ("c2", "AC Milan"), [("g1", "Pedro", "c1"), ("g2", "João Pedro", "c1"), ("g3", "João", "c1")])
    assert "candidates" not in ask("Inter, Milan goals", computed("true"), chosen={"Inter": None, "Milan": None})
    assert "candidates" not in ask("João, Pedro goals", computed("true"), chosen={"João": "g3", "Pedro": "g1"})


def test_a_pick_may_take_a_question_a_little_over_the_limit(ask, stars):
    question = "Erling Haaland goals " + "x" * 285
    assert "headline" in ask(question, computed("player = 'Erling Haaland'"), chosen={"Erling Haaland": HAALAND})
    assert "too long" in ask(question)["message"]
    assert "too long" in ask("y" * 700, chosen={"y" * 700: None})["message"]


# Misspelled names

@pytest.mark.parametrize("typed, meant", [
    ("halland", "Erling Haaland"), ("salha", "Mohamed Salah"), ("mbape", "Kylian Mbappé"), ("kvaratskelia", "Khvicha Kvaratskhelia"), ("lewandoski", "Robert Lewandowski"), ("gyokores", "Viktor Gyökeres"),
    ("belingham", "Jude Bellingham"), ("vinicus", "Vinícius Júnior"), ("dembelle", "Ousmane Dembélé"), ("totenham", "Tottenham Hotspur"), ("barcalona", "Barcelona"), ("liverpol", "Liverpool"),
    ("harry cane", "Harry Kane"), ("lautaro martines", "Lautaro Martínez"),
])
def test_a_misspelled_name_lists_the_right_one_without_an_ai_call(ask, stars, typed, meant):
    [(written, options)] = offered(ask(f"{typed} goals"))
    assert written == typed and meant in options
    assert ask.ai.sent == []


# Misspelled clubs

@pytest.fixture
def clubs(conn, stars):
    known = {row["name"]: row["id"] for row in conn.execute("select id, name from teams")}
    people = {
        "Atlético Madrid": "Julián Alvarez", "Bayer Leverkusen": "Patrik Schick", "Newcastle United": "Anthony Gordon", "Leeds United": "Brenden Aaronson", "Celtic": "James Forrest",
        "Real Betis": "Isco Alarcón", "Nottingham Forest": "Chris Wood", "Stade Rennais": "Ludovic Blas", "Stade de Reims": "Keito Nakamura", "Brighton & Hove Albion": "Kaoru Mitoma",
    }
    for i, (club, player) in enumerate(people.items()):
        play(conn, f"m{i}", 2026, 11 + i, (known.get(club, f"m{i}"), club), ("906", "Al Hilal"), [(f"m{i}", player, known.get(club, f"m{i}"))])


# The AI is wrong here: it always reads another club.
WRONG = {**BLANK, "query": "team_recent_form", "team": "Real Madrid"}


@pytest.mark.parametrize("typed, club", [
    ("atletico madird", "Atlético Madrid"), ("atletico de madird", "Atlético Madrid"), ("athletico madrid", "Atlético Madrid"), ("inter miln", "Internazionale"), ("real madird", "Real Madrid"),
    ("nottingham forrest", "Nottingham Forest"), ("notingham forrest", "Nottingham Forest"), ("manchester untied", "Manchester United"), ("bayer munich", "Bayern Munich"),
    ("newcaslte untied", "Newcastle United"), ("werder bremmen", "Werder Bremen"), ("stade rennes", "Stade Rennais"),
])
def test_a_misspelled_club_is_asked_about_as_one_name(ask, clubs, typed, club):
    [(written, options)] = offered(ask(f"{typed} last 5", WRONG))
    assert (written, options[0]) == (typed, club)
    assert ask.ai.sent == []


@pytest.mark.parametrize("question, names", [
    ("arsenal atletico madird", {"atletico madird": "Atlético Madrid"}), ("atletico real madird", {"real madird": "Real Madrid"}),
    ("inter juventsu", {"juventsu": "Juventus"}), ("atletico, madird", {"madird": "Atlético Madrid"}), ("atletico / madird", {"madird": "Atlético Madrid"}),
    ("bayern leverkusen", {"bayern": "Bayern Munich", "leverkusen": "Bayer Leverkusen"}), ("bayern leverkussen", {"bayern": "Bayern Munich", "leverkussen": "Bayer Leverkusen"}),
    ("leeds newcastel", {"leeds": "Leeds United", "newcastel": "Newcastle United"}), ("newcastel brighton", {"newcastel": "Newcastle United", "brighton": "Brighton & Hove Albion"}),
    ("manchester untied leeds untied", {"manchester untied": "Manchester United", "leeds untied": "Leeds United"}),
    ("gordon newcastel", {"gordon": "Anthony Gordon", "newcastel": "Newcastle United"}), ("anthony gordon newcastel untied", {"newcastel untied": "Newcastle United"}),
    ("james forrest celtc", {"celtc": "Celtic"}), ("chris wood nottingham forrest", {"nottingham forrest": "Nottingham Forest"}),
    ("forrest notingham", {"forrest": "James Forrest", "notingham": "Nottingham Forest"}), ("julian alvares atletico madird", {"julian alvares": "Julián Alvarez", "atletico madird": "Atlético Madrid"}),
])
def test_two_names_side_by_side_stay_two(ask, clubs, question, names):
    assert {written: options[0] for written, options in offered(ask(f"{question} goals", WRONG))} == names


def test_a_club_written_in_two_ways_is_asked_about_once(ask, clubs):
    question = "atletico madird goals and athletico madrid assists"
    [group] = ask(question, WRONG)["candidates"]
    assert [question[start:end] for start, end in group["at"]] == ["atletico madird", "athletico madrid"]
    assert [o["name"] for o in group["options"]] == ["Atlético Madrid"]


def test_a_word_several_clubs_share_is_still_asked_about_beside_one_of_them(ask, clubs):
    assert [w for w, _ in offered(ask("real madird v madrid", WRONG))] == ["real madird", "madrid"]


def test_a_misspelled_club_is_answered_only_with_the_one_picked(ask, clubs, conn):
    picked = conn.execute("select id from teams where name = 'Atlético Madrid'").fetchone()["id"]
    assert "headline" not in ask("Atlético Madrid last 5", WRONG, chosen={"Atlético Madrid": picked})
    assert ask("Atlético Madrid last 5", team("Atlético Madrid"), chosen={"Atlético Madrid": picked})["headline"].startswith("Atlético Madrid")


# Names nobody picked that the AI still reads

@pytest.mark.parametrize("question", ["who leads the golden boot race", "golden glove winner", "who should win the ballon d'or", "stoppage time winners", "Vinícius Júnior clasico goals", "Vinícius Júnior goals for brazil"])
def test_awards_places_and_occasions_are_not_taken_for_names(ask, conn, question):
    play(conn, 74, 2026, 12, ("cf", "Clermont Foot"), ("906", "Al Hilal"), [("b1", "Kenji-Van Boto", "cf"), ("b2", "Anthony Gordon", "cf"), ("b3", "Vinícius Júnior", "cf")])
    assert "candidates" not in ask(question, computed("true"), chosen={"Vinícius Júnior": "b3"})
    assert "unknown" not in json.loads(ask.ai.sent[0][1])


@pytest.mark.parametrize("question", [
    "who did england lose to at euro 2024", "Who won the golden boot at Euro 2024?", "How many caps does Luka Modrić have for Croatia?", "Who did Newcastle United sign last summer?",
    "north london derby top scorer", "who won the women's euro 2025", "goals at the last two euros", "best signs of the last three summers",
])
def test_words_about_other_football_are_not_taken_for_names(ask, conn, question):
    play(conn, 74, 2026, 12, ("361", "Newcastle United"), ("906", "Al Hilal"), [
        ("b1", "Luka Modrić", "361"), ("b2", "Hugo Duro", "361"), ("b3", "Ridgeciano Haps", "361"), ("b4", "Sion Oppong", "361"), ("b5", "Yann Sommer", "361"), ("b6", "Domen Crnigoj", "361"), ("b7", "Salomón Rondón", "361"),
    ])
    assert "candidates" not in ask(question, computed("true"), chosen={"Luka Modrić": "b1"})
    assert "unknown" not in json.loads(ask.ai.sent[0][1])


@pytest.mark.parametrize("question, written, meant", [
    ("yann summer goals", "yann", "Yann Sommer"), ("jack london goals", "jack london", "Jack London"), ("somer goals", "somer", "Yann Sommer"), ("duroo goals", "duroo", "Hugo Duro"),
    ("Inter Miami goals", "Inter", "Internazionale"),
])
def test_such_a_word_beside_part_of_a_name_and_a_misspelled_name_are_still_asked_about(ask, conn, question, written, meant):
    play(conn, 74, 2026, 12, ("110", "Internazionale"), ("906", "Al Hilal"), [("b1", "Yann Sommer", "110"), ("b2", "Hugo Duro", "110"), ("b3", "Jack London Smith", "110")])
    [(typed, options)] = offered(ask(question))
    assert typed == written and any(option.startswith(meant) for option in options)


def test_an_ordinary_word_the_ai_reads_as_a_player_is_asked_about_and_never_guessed(ask, stars):
    body = ask("white goals last 5", form("White"))
    assert offered(body) == [("white", ["Ben White"])]
    assert ask("Ben White goals last 5", form("Ben White"), chosen={"Ben White": "p13"})["headline"].startswith("Ben White (Arsenal)")


def test_an_ordinary_word_in_a_computed_query_is_asked_about_too(ask, stars):
    assert offered(ask("white goals", computed("player ilike '%white%'"))) == [("white", ["Ben White"])]
    assert "headline" in ask("Ben White goals", computed("player = 'Ben White'"), chosen={"Ben White": "p13"})


@pytest.mark.parametrize("where", ["'Ben White' = player", "player ilike any(array['%white%'])", "player ~* 'white'", "lower(trim(player)) = 'ben white'"])
def test_a_name_is_found_in_a_query_however_it_is_written(ask, stars, where):
    assert offered(ask("goals by white", computed(where))) == [("white", ["Ben White"])]


def test_other_text_in_a_query_is_not_taken_for_a_name(ask, stars):
    assert "headline" in ask("home and away goals", computed("case when at_home then 'home' else 'away' end = 'home' and competition = 'eng.1'"))


def test_names_the_ai_read_are_asked_about_in_the_order_written(ask, stars):
    body = ask("young v white", {**BLANK, "query": "player_comparison", "player": "white", "opponent": "young", "stat": "goals"})
    assert [w for w, _ in offered(body)] == ["young", "white"]


def test_a_short_name_only_the_ai_knows_is_offered(ask, stars):
    assert offered(ask("KDB goals", form("Kevin De Bruyne"))) == [("KDB", ["Kevin De Bruyne"])]
    assert offered(ask("KDB stoppage goals", computed("player = 'Kevin De Bruyne'"))) == [("KDB", ["Kevin De Bruyne"])]


def test_a_name_from_nowhere_in_the_question_is_never_answered(ask, stars, conn):
    body = ask("goals by the best striker", form("Erling Haaland"))
    assert body["message"] == answer.COULDNT_VERIFY
    assert logged(conn, body) == ("couldn't verify", None, "pick")
    assert body["question_id"] in [q["id"] for q in db.admin_questions(conn, "needs review", None, None, None, None)]


@pytest.mark.parametrize("where", ["player = 'Mohamed Salah'", "player ilike '%salah%'"])
def test_a_player_the_ai_chose_itself_is_never_answered(ask, stars, where):
    assert ask("goals by the best striker", computed(where))["message"] == answer.COULDNT_VERIFY


@pytest.mark.usefixtures("read_by_ai")
def test_a_query_that_also_fits_someone_who_was_not_picked_is_never_answered(ask, stars, conn):
    lautaro = conn.execute("select id from players where name = 'Lautaro Martínez'").fetchone()["id"]
    for where, answered in [("player ilike '%Martínez%'", False), ("player = 'Lautaro Martínez'", True), ("player ilike '%Lautaro%'", True)]:
        assert ("headline" in ask("Lautaro Martínez goals", computed(where), chosen={"Lautaro Martínez": lautaro})) == answered
    career(conn, "v", ("v1", "Vitinha"), 3, club=("c1", "Paris Saint-Germain"))
    career(conn, "w", ("v2", "Vitinha"), 1, club=("c2", "Genoa"))
    for where, answered in [("player = 'Vitinha'", False), ("player = 'Vitinha' and player_id = 'v2'", True), ("player_id = 'v2'", True)]:
        assert ("headline" in ask("Vitinha goals", computed(where), chosen={"Vitinha": "v2"})) == answered


# What the page is given to send back

def test_a_button_about_a_top_scorer_two_players_share_a_name_with_asks_nothing(ask, conn):
    career(conn, "v", ("v1", "Vitinha"), 9, club=("c1", "Paris Saint-Germain"))
    career(conn, "w", ("v2", "Vitinha"), 1, club=("c2", "Genoa"))
    body = ask("Top scorers in the Premier League", {**BLANK, "query": "top_players", "stat": "goals", "competition": "eng.1", "limit": 1})
    assert "Vitinha last 5 games" in body["card"]["chips"] and body["names"]["Vitinha"] == "v1"


def test_an_answer_gives_the_id_of_every_name_the_app_wrote(ask, stars, conn):
    body = ask("Top scorers", {**BLANK, "query": "player_comparison", "player": "Erling Haaland", "opponent": "Mohamed Salah", "stat": "goals"})
    assert body["message"] == answer.COULDNT_VERIFY
    body = ask("Erling Haaland v Mohamed Salah", {**BLANK, "query": "player_comparison", "player": "Erling Haaland", "opponent": "Mohamed Salah", "stat": "goals"},
               chosen={"Erling Haaland": HAALAND, "Mohamed Salah": "p1"})
    assert body["names"] == {"Erling Haaland": HAALAND, "Mohamed Salah": "p1", "Manchester City": "382", "Liverpool": "c1"}
    assert all("candidates" not in ask(chip, form(chip.split(" last")[0]), chosen=body["names"]) for chip in body["card"]["chips"] if "last" in chip)


def test_a_player_with_no_appearances_this_season(ask, conn):
    play(conn, 7, 2026, 15, ("905", "Al Nassr"), ("906", "Al Hilal"), [("p7", "Someone Else", "905")])
    play(conn, 8, 2025, 15, ("907", "Real Madrid"), ("906", "Al Hilal"), [("p5", "Ronaldo Nazario", "907")])
    body = ask("Ronaldo Nazario goals this season", {**form("Ronaldo Nazario"), "query": "player_season_stat"}, chosen={"Ronaldo Nazario": "p5"})
    assert body["message"] == "Ronaldo Nazario hasn't played this season."


def test_the_page_gets_the_nicknames_with_the_names(conn, ask, stars):
    listed = {n[1]: n[3:] for n in TestClient(app).get("/api/names").json()}
    assert listed["Tottenham Hotspur"] == [["spurs"]]
    assert "man utd" in listed["Manchester United"][0]
    assert listed["Brentford"] == []
