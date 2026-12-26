"""Finds the players and clubs a question names by comparing its words with the names in the database."""
import re
import threading
import time

from app import db, rules, times
from app.verified.shared import COMPETITIONS, LEAGUES, MOST_NAMED

RELOAD_SECONDS = 600
WORDS_REMEMBERED = 100  # More than one question has.
WORDS_IN_A_NAME = 5
PARTICLES = set("al ben da de del della den der di dos du el la le mac mc saint san st ten ter van von".split())
CHOICES = 5
READING_SECONDS = 2  # How long the others leave it to the one request that reads the names.
# Fixed short names of the Tracked competitions, as word_list gives them, so "Champion's League" is "champion s league".
SHORT_NAMES = {
    "eng.1": ("prem", "prem league", "pl", "epl"),
    "esp.1": ("liga", "laliga"),
    "ger.1": ("bundes", "bundes liga"),
    "ita.1": ("seria a", "seriea"),
    "fra.1": ("ligue", "ligue1", "ligue un", "ligue one"),
    "uefa.champions": ("cl", "ucl", "champs league", "champion league", "champion s league"),
}
# Competitions the app doesn't hold. Their names are no player, team or Tracked competition.
NOT_HELD = ("europa league", "europa conference league", "conference league", "world cup", "fa cup", "carabao cup", "copa del rey", "liga portugal", "liga mx", "ligue 2", "2nd bundesliga", "second bundesliga",
            "ligue des champions")
# Beside a Tracked competition's name these make it another one, as in "Scottish Premier League" or "Women's Champions League", unless it is the competition's own country.
PLACES = set("""
african algeria american arabia argentina argentine argentinian asian australia australian austria austrian belgian belgium brazil brazilian bulgarian cameroon canada canadian chile
chinese colombia colombian croatia croatian czech danish denmark dutch ecuador egypt egyptian england english finnish france french gambia georgia georgian german germany ghana greece greek
hungarian hungary iceland india indian iran iranian iraq iraqi ireland irish israeli italian italy jamaica japan japanese korea korean mali mexican mexico moroccan morocco netherlands
nigeria nigerian norway norwegian paraguay poland polish portugal portuguese qatar romania romanian russia russian saudi scotland scottish senegal serbia serbian slovak slovakia slovenia
slovenian spain spanish sweden swedish swiss switzerland thai tunisia tunisian turkey turkish ukraine ukrainian uruguay usa venezuela wales welsh
""".split())
LEVELS = set("afc caf concacaf ofc women womens female ladies youth u17 u18 u19 u20 u21 u23".split())
OWN_PLACES = {"eng.1": {"england", "english"}, "esp.1": {"spain", "spanish"}, "ger.1": {"german", "germany"}, "ita.1": {"italian", "italy"}, "fra.1": {"france", "french"},
              "uefa.champions": PLACES - {"african", "american", "asian"}}
# Ordinary and football words, without a plural "s" and none under 3 letters. One that is also a name ("Young", "White") counts as a name only next to another part of it.
ORDINARY = PLACES | set("""
ballon boot fame glove golden kings nicest race stoppage
anfield bernabeu cap capped clasico coast derbies euro fantasy fpl ivory london sign summer transfermarkt wembley women
able about above accuracy accurate accurately across action active actually add added adding aerial after again against aggregate ago ahead all almost along already also
although always among and another any anybody anyone anything appear appearance appeared april are around ask assist assisted assister assisting attack attacker attacking
attempt attempted august average averaged averaging award away back bad bag bagged ball baller bang banged beat beaten beating because become been before began begin beginning
behind being below bench best better between beyond big bigger biggest bin black block blocked blue booked booking born boss both bottle bottled bottom bought box brace bring
but calculate calendar came can cannot card career carried carries carry carrying case center central centre champion championship chance change check choke choked christmas
clean clear clearance clinical close club coach collect collected collecting combined come comeback coming commit committed committing common comp compare compared comparison
competition competitive complete completed completion concede conceded conceding consecutive considering continental contract contribute contributed contribution conversion
convert converted corner correct cost could couple count counted counting countries country create created creating creation creative creator cross crosses crossing cup current
currently daily dangerous data date day deadliest deadly debut december decide decided decimal defeat defeated defence defend defended defender defending defense defensive
defensively del den der derby despite did didn didnt difference different dirtiest discipline distance divide divided division does doesn doesnt doing domestic dominant
dominate dominated don done dont double down draw drawing drawn drew dribble dribbled dribbler dribbling drop dropped dropping duel during each earlier early earn earned
earning efficiency efficient eight eighteen eighty either eleven elite else end ended ending enough entire equal europe european event ever every everybody
everyone exact exactly example except expected explain extra face faced fact fail failed failing fair fan far fast faster favorite favourite february few fewer fewest fifa
fifteen fifth fifty figure final find finish finished finisher finishes finishing first fit five fixture flight focus follow following football footballer footy for form former
forty forward foul fouled four fourteen fourth free freekick friday from full fulltime fun game gameweek gap gave general get getting giant give
given goal goalie goalkeeper goalless goalscorer goalscoring goat goes going gone good got grab grabbed great greatest green group grown guess guy had half hammered happen
happened hard has hasn hasnt hat hattrick have haven having head header heard heaviest heavy height hello her here hey high higher highest him himself his history hit hitting
hold home hot hour how however hundred ibn ignore ignoring impact important impressive improve improved improving include included including individual information injured
injury inside instead interception international into involved involvement isn isnt its itself january join joined joint july june just keep keeper keeping kept
key kick kind knockout know known large largest last lately later latest lead leader leading league leakiest leaky learn least leave led left leg legend let lethal level like
line list listed little live local long longer longest look looking lose loser losing loss losses lost lot low lower lowest luckiest lucky made magic main major make making man
manager many march margin mark match matchday matches matchup matter max maximum may maybe mean medal meet meeting men met mid middle midfield midfielder midtable midweek min
mine minimum minus minute miss missed misses missing moment monday month more most mostly much multiple must myself name named nation national near nearly need needed net
netted never new newcomer newest newly next nine nineteen ninety nobody none nor not notch notched nothing november now number nutmeg obviously october oddly odds off offensive
offensively offside often okay old older oldest once one only onwards open opponent opposition order other our out outfield outside over overall overperform overperformed
overperforming overrated own pace page paid panenka part particular pass passed passer passes passing past pay penalties penalty pens people per percent percentage perform
performance performed performing period person physical pick picked picking pitch place placed play played player playing playmaker playmaking please pls plus point position
possession possible post predict prediction premier premiership pressed presser pressing previous previously price produce produced producing productive prolific prolifically
promoted proper provide provided provider pure put qualified qualify qualifying quarter question quick quickest quickly quite rack racked range rank ranked ranking rate rated
rather ratio reach reached read real reality really rearranged recent recently record recorded red register registered registering regular related relegate relegated relegation
reliable remain remaining remind respectively rest result return right rise rising rival round row run running sack sacked salary same san saturday save saved saving say score
scored scoreless scoreline scorer scoresheet scoring screamer season seasonal second see seen semi send sent separate seperate september sequence series set seven seventeen
seventy share shared she sheet shoot shooter shooting shootout short shot should show showing shown side signed signing similar simple since single sitters six sixteen sixty
slowest smash smashed soccer sold some somebody someone something soon speed split spot sprint squad stage standing star starlet start started starter starting
stat statistic status stay still stop straight streak striker strong stronger strongest stuff style sub substitute substituted such suffer suffered suffering sum summary sunday
super sure suspended table tackle tackled tackler tackling take taken talent talented tall tally target team teammate tell ten test than that the their them themselves then
there these they thing think third thirteen thirty this those though threat three through throughout thursday tie tied time title today together tomorrow tonight too took top
total touch touched touches tournament toward transfer treble trick trophies trophy true try tuesday turn twelve twenty twice two type typical uefa ultimate unbeaten und
undefeated under underperform underperformed underperforming underrated unique unluckiest unlucky until unused upon use used using usually van versus very via view volley von
wage wait want wanted was wasn way wednesday week weekend well went were weren what when where whether which while white who whole whom whose why will win window wing wingback
winger winless winner winning winrate with within without won wonder wondering world worse worst worth would wouldn write wrong xgi year yellow yes yesterday yet you young
younger youngest your yourself zero
annual breakdown concedes drubbing hammering haul invincible meanest progression solid stingiest streaky thrashed thrashing tightest trend victories victory yearly
""".split())

# Full names in the data that a fan also types as ordinary words, as in "nice goals". They are still asked about.
ALSO_WORDS = {"angers", "lens", "nice"}

BREAK = re.compile(r"[,;:!?()]")
GAP = re.compile(r"\s+|[-'’.]\s?")  # What may be between two words of one name.


class Index:
    """Every player and team in the Covered seasons, best known first."""
    def __init__(self, conn):
        self.at = time.monotonic()
        self.rows = [{**row, "kind": "players" if row["club"] else "teams", "words": word_list(row["name"])} for row in db.names(conn, everyone=True)]
        self.by_id = {(row["id"], row["name"]): row for row in self.rows}
        self.with_word, self.with_nickname_word, self.nicknames = {}, {}, {}
        self.spellings = {row["id"]: [row["words"]] for row in self.rows if row["kind"] == "teams"}  # Each club's name and nicknames, as words, by its id.
        self.first_words = {row["words"][0] for row in self.rows if len(row["words"]) > 1}
        for i, row in enumerate(self.rows):
            for word in row["words"]:
                self.with_word.setdefault(word, set()).add(i)
        team = {row["name"]: i for i, row in enumerate(self.rows) if row["kind"] == "teams"}
        for nickname, club in db.NICKNAMES.items():
            if club in team:
                self.nicknames[nickname] = team[club]
                self.spellings[self.rows[team[club]]["id"]].append(word_list(nickname))
                for word in nickname.split():
                    self.with_nickname_word.setdefault(word, set()).add(team[club])
        # The only words "distance" can find close to another: those with the same first letter, and those with the same letters after it.
        self.starting, self.after_first = {}, {}
        for word in self.with_word.keys() | self.with_nickname_word.keys():
            self.starting.setdefault(word[0], []).append(word)
            self.after_first.setdefault(word[1:], []).append(word)
        self.found_near = {}

    def containing(self, run):
        return set.intersection(*(self.with_word.get(word, set()) for word in run))

    def full(self, run):
        """Whoever has exactly these words as a full name, or as a nickname."""
        exact = sorted(i for i in self.containing(run) if self.rows[i]["words"] == run)
        nicknamed = self.nicknames.get(" ".join(run))
        return exact + ([nicknamed] if nicknamed is not None and nicknamed not in exact else [])

    def typed_in_full(self, run):
        """The one player or club these words settle as typed: a club's full name or nickname, or a player's full name that isn't part of another's."""
        name, full = " ".join(run), self.full(run)
        clubs = [i for i in full if self.rows[i]["kind"] == "teams"]
        if name in ALSO_WORDS or name not in self.nicknames and all(map(is_ordinary, run)):
            return None
        if not clubs and any(f" {name} " in f" {' '.join(self.rows[i]['words'])} " for i in self.containing(run) - set(full)):
            return None
        meant = clubs or full
        return self.rows[meant[0]] if len(meant) == 1 else None

    def may_belong_to(self, run, beside):
        """Whether these words may be part of a longer name with the ones beside them: a misspelled one, as in "bayern leverkusen", or one we don't know, as in "Inter Miami" or "Milan Baros"."""
        options = self.options(beside)
        if not options:
            return True
        # A club may be a word of a player's name. "Arsenal golas" is only a misspelled "goals".
        if self.typed_in_full(run)["kind"] == "teams" and options[0]["kind"] == "players" and not self.typed_in_full(beside) and not all(map(self.is_nearly_ordinary, beside)):
            return True
        return any(all(any(distance(word, w) is not None for w in row["words"]) for word in run) for row in options)

    def is_nearly_ordinary(self, word):
        """Whether a word that is in no name is one letter off an ordinary word, such as "golas" or "tabel"."""
        return word not in self.with_word and any(distance(word, w) == 1 for ordinary in ORDINARY for w in (ordinary, f"{ordinary}s"))

    def near(self, word):
        """Everyone with a word like this one, and how far off it is."""
        if (found := self.found_near.get(word)) is not None:  # One question asks about the same word many times.
            return found
        found = {}
        # Without its first letter, with its first two swapped, with another first letter, or with one more before it.
        others = {word[1:], word[1:2] + word[:1] + word[2:], *self.starting.get(word[0], ()), *self.after_first.get(word[1:], ()), *self.after_first.get(word, ())}
        for other in others:
            rows = self.with_word.get(other, set()) | self.with_nickname_word.get(other, set())
            if rows and (d := distance(word, other)) is not None:
                for i in rows:
                    found[i] = min(d, found.get(i, d))
        if len(self.found_near) >= WORDS_REMEMBERED:
            self.found_near.clear()
        self.found_near[word] = found
        return found

    def spells(self, run, club):
        """Whether every word is one of this club's, in order and maybe misspelled."""
        fits = lambda typed, word: typed == word or not is_ordinary(typed) and distance(typed, word) is not None and not self.another_club(typed, word, club)
        # Each typed word is looked for after the one before it, as "left" never goes back.
        in_order = lambda left: all(any(fits(typed, word) for word in left) for typed in run)
        return any(in_order(iter(spelling)) for spelling in self.spellings[club])

    def another_club(self, typed, word, club):
        """Whether a typed word is at least as close to the one-word name of another club as to this word, so "bayern leverkusen" is two clubs."""
        return any(len(name) == 1 and name != (word,) and (d := distance(typed, name[0])) is not None and d <= distance(typed, word)
                   for other, spellings in self.spellings.items() if other != club for name in spellings)

    def one_club(self, run):
        """Whether neighbouring words are together one club's name, such as "atletico madird"."""
        core = [word for word in run if word not in PARTICLES]
        return len(core) > 1 and run[0] == core[0] and run[-1] == core[-1] and not all(map(is_ordinary, core)) and any(self.spells(core, club) for club in self.spellings)

    def two_names(self, run, more):
        """Whether these are two names and one is a club's, such as "gordon newcastel": each is like someone, and nobody is like both."""
        sides = []
        for side in (run, more):
            near = [self.near(word) for word in side if word not in PARTICLES]
            sides.append({i: sum(n[i] for n in near) for i in set.intersection(*map(set, near))} if near else {})
        if not all(sides) or sides[0].keys() & sides[1].keys():
            return False
        return any(d == min(side.values()) and self.rows[i]["kind"] == "teams" for side in sides for i, d in side.items())

    def can_start(self, word):
        """Whether a name could start with this word. "haaland" can't, so "haaland mbappe" is two names, but "harry cane" is one."""
        if word in self.with_word:
            return word in self.first_words
        return not self.near(word) or any(distance(word, other) is not None for other in self.first_words)

    def inside_longer(self, text, spelled, at, size):
        """Where the words at this place are part of a longer full name, as "Pedro" is in "João Pedro"."""
        for n in range(WORDS_IN_A_NAME, size, -1):
            for start in range(max(0, at + size - n), min(at, len(spelled) - n) + 1):
                part = spelled[start:start + n]
                if self.full(tuple(word for word, _, _ in part)) and not BREAK.search(text, part[0][1], part[-1][2]):
                    return start, n

    def options(self, run):
        """The players and teams these words could mean, the likeliest first."""
        full = self.full(run)
        if full:
            order = full + sorted(self.containing(run) - set(full))
        else:
            near = [self.near(word) for word in ([w for w in run if w not in PARTICLES] or run)]
            missed = {i: sum(i not in n for n in near) for i in set().union(*near)}
            fewest = min(missed.values(), default=0)
            order = sorted((i for i in missed if missed[i] == fewest), key=lambda i: (sum(n.get(i, 0) for n in near), i))
        return [self.rows[i] for i in order[:CHOICES]]


index = None
first_reading = threading.Lock()


@times.finding_names
def names_index(conn):
    """The names, read again every ten minutes by one request while the others go on with the old ones."""
    global index
    old, now = index, time.monotonic()
    if old and now - old.at < RELOAD_SECONDS:
        return old
    if old:
        # Not a lock: if this reading hangs, another request tries after READING_SECONDS.
        read_at, old.at = old.at, now - RELOAD_SECONDS + READING_SECONDS
        try:
            index = Index(conn)
        except BaseException:
            old.at = read_at
            raise
        return index
    # There are no old names yet, so the others wait for the first reading, but not for long.
    alone = first_reading.acquire(timeout=READING_SECONDS)
    try:
        index = index or Index(conn)
        return index
    finally:
        if alone:
            first_reading.release()


def fame(conn, kind):
    """A function that gives the place of a player or team, by id or name, among the best known."""
    place, rows = {}, names_index(conn).rows
    for i, row in enumerate(rows):
        if row["kind"] == kind:
            place.setdefault(row["name"], i)
            place[row["id"]] = i
    return lambda who: place.get(who, len(rows))


def leaders(conn, kind, rows):
    """Those tied for first, best known first if there are too many to name them all."""
    if len(rows) <= MOST_NAMED:
        return rows
    place = fame(conn, kind)
    return sorted(rows, key=lambda r: place(r["player_id" if kind == "players" else "team_id"]))


def words(text):
    """Each word without accents and capitals, with where it starts and ends."""
    folded = "".join(db.FOLD.get(c, c.lower() if len(c.lower()) == 1 else " ") for c in text)
    return [(db.ALIASES.get(m[0], m[0]), m.start(), m.end()) for m in re.finditer(r"[^\W_]+", folded)]


def word_list(text):
    return tuple(word for word, _, _ in words(text))


def is_ordinary(word):
    return word in ORDINARY or word.removesuffix("s") in ORDINARY or len(word) < 3 or word[0].isdigit()


def distance(typed, word):
    """How many letters are missing, extra, wrong or swapped, or None if too many. The start of a longer word counts as one."""
    if typed == word:
        return 0
    if len(typed) < 4:
        return None
    if word.startswith(typed):
        return 1
    if typed[0] != word[0]:
        return 1 if typed[1:] in (word, word[1:]) or typed in (word[1:], word[1:2] + word[:1] + word[2:]) else None
    most = 1 if len(typed) < 6 else 2
    if abs(len(typed) - len(word)) > most:
        return None
    before, last = None, list(range(len(word) + 1))
    for i, a in enumerate(typed, 1):
        now = [i]
        for j, b in enumerate(word, 1):
            now.append(min(last[j] + 1, now[-1] + 1, last[j - 1] + (a != b)))
            if i > 1 and j > 1 and a == word[j - 2] and typed[i - 2] == b:
                now[j] = min(now[j], before[j - 2] + 1)
        if min(now) > most:
            return None
        before, last = last, now
    return last[-1] if last[-1] <= most else None


# Beside "league" these make it another competition, or ask which one, as in "Spanish league", "Nations League", "League Two" or "each league".
NOT_JUST_LEAGUE = PLACES | LEVELS | set("nations national major super minor second non other another which what each every any per".split())
AFTER_LEAGUE = set("one two cup 1 2".split())
# With one of these the fan may mean the league or its country, or points, which only a league has, so code leaves the "league" the AI wrote.
MAYBE_LEAGUE = PLACES | set("big championship continental country cup cups div division divisional divisions domestic domestically euro europe european flight lg lge liga national nationally point points premiership regular tier title topflight uefa".split())
FULL_NAMES = {word_list(name): code for code, name in COMPETITIONS.items()}
COMPETITION_NAMES = {**FULL_NAMES, **{tuple(name.split()): code for code, short in SHORT_NAMES.items() for name in short}, **{tuple(name.split()): None for name in NOT_HELD}}


def competitions(text, names):
    """Each competition named, as (start, end, code), with no code for one the app doesn't hold. Words inside a longer full name belong to that player or team."""
    spelled, at = words(text), 0
    while at < len(spelled):
        for n in range(max(map(len, COMPETITION_NAMES)), 0, -1):
            part = spelled[at:at + n]
            run, start, end = tuple(word for word, _, _ in part), part[0][1], part[-1][2]
            known = run in COMPETITION_NAMES
            code = COMPETITION_NAMES[run] if known else misspelled_competition(run, names)
            if (known or code) and not BREAK.search(text, start, end) and not names.inside_longer(text, spelled, at, len(part)):
                other = code and another_competition(text, spelled, at, at + len(part), code, names)
                yield other or (start, end, code)
                at += len(part)
                break
        else:
            at += 1


def another_competition(text, spelled, first, after, code, names):
    """The place of a longer name that these words are only part of, such as "Russian Premier League" or "La Liga 2", or None if they are the Tracked competition itself."""
    start, end = spelled[first][1], spelled[after - 1][2]
    before = first - 1 - (first > 1 and spelled[first - 1][0] == "s")  # "women s" is "women's".
    if before >= 0 and re.fullmatch(r"(?:['’]s)?\s+", text[spelled[before][2]:start]):
        word = spelled[before][0]
        surname = before and names.containing((spelled[before - 1][0], word))
        if word in LEVELS or word in PLACES - OWN_PLACES[code] and not surname:
            return spelled[before][1], end, None
    if second := re.search(r"\b[23]\.\s*$", text[:start]):
        return second.start(), end, None
    if after < len(spelled) and spelled[after][0] in LEVELS and text[end:spelled[after][1]].isspace():
        return start, spelled[after][2], None
    if second := re.match(r"\s+2\b(?!\s*[+/-]|\.\d|\s+(?:or|seasons?|years?|weeks?|months?|goals?|assists?|games?|match(?:es)?)\b)", text[end:], re.I):
        return start, end + second.end(), None
    return None


def misspelled_competition(run, names):
    """The Tracked competition whose full name this nearly is. An ordinary word or a word of a real name is not a misspelling."""
    close = lambda typed, word: typed == word or not is_ordinary(typed) and typed not in names.with_word and distance(typed, word) is not None
    return next((code for full, code in FULL_NAMES.items() if len(full) == len(run) and all(map(close, run, full))), None)


class Read:
    """What code read in a question: who is settled, who the fan still has to pick, and the words that are like no name."""
    def __init__(self):
        self.named = {"players": {}, "teams": {}}
        self.competitions = {}  # The code of each Tracked competition, by its name as typed.
        self.league = False  # Whether it says "league" on its own.
        self.maybe_league = False  # Whether any word in it could ask for the league, such as "domestic". The AI decides then.
        self.excluded = set()  # The codes of those it leaves out, as in "outside the Premier League".
        self.any_competition = False  # Whether it says "all competitions". One it names is then only a description.
        self.asked, self.unknown, self.free = [], [], []
        self.question = ""  # The question with each nickname that was settled written out in full, as a pick puts it.

    def only_competitions(self):
        """The competitions that may count, by code: those it names, and every League for "league". None if it limits them to none."""
        if self.any_competition:
            return None
        named = set(self.competitions.values())
        allowed = named | set(LEAGUES) if self.league and not named & set(LEAGUES) else named
        return allowed if allowed and allowed != set(COMPETITIONS) else None

    def names_competitions(self):
        """Whether it says which competitions count."""
        return bool(self.excluded or not self.any_competition and (self.competitions or self.league))

    def settle(self, row):
        self.named[row["kind"]][row["name"]] = row

    def unused(self, question, used):
        """Each player and team, with its kind, whose id isn't in "used". A team that only says whose player he is, as in "PSV's Ann Bee", isn't one:
        his team now, named before him and not after "for" or "against"."""
        place = lambda row: f" {' '.join(word_list(question))} ".find(f" {' '.join(row['words'])} ")
        his = lambda team: any(p["club"] == team["name"] and p["id"] in used and not 0 <= place(p) < place(team) for p in self.named["players"].values())
        return [(kind, row) for kind, rows in self.named.items() for row in rows.values()
                if row["id"] not in used and not (kind == "teams" and his(row) and not named_after("for|against|vs?|versus", row, question))]

    def like_nobody(self, name):
        """The words of this name, as typed, if they are like no name we know."""
        return next((u for u in self.unknown if set(word_list(name)) & set(word_list(u))), None)


def named_after(before, row, question):
    """Whether a name comes right after one of these words. Not "against PSV's Ann Bee", which is about her."""
    return bool(re.search(rf"\b(?:{before}) (?:the )?{' '.join(row['words'])}\b(?! s\b)", " ".join(word_list(question))))


def runs(text, names):
    """The words that look like names, as runs of (word, start, end). Names side by side are one run when a word in them is unknown or
    no one player has them all, such as "harry cane" and "Thierry Henry"."""
    left, found = words(text), []
    while left:
        start = left[0][1]
        joined = [w for w in left[:WORDS_IN_A_NAME] if not BREAK.search(text, start, w[1])]
        for n in range(len(joined), 0, -1):
            run = tuple(word for word, _, _ in left[:n])
            full, holding = names.full(run), names.containing(run)
            nickname = " ".join(run) in names.nicknames
            if nickname or holding and not all(map(is_ordinary, run)):
                players = not nickname and all(names.rows[i]["kind"] == "players" for i in holding)
                closed = any(names.rows[i]["kind"] == "teams" for i in full) or bool(full) and n > 1
                kind = "player" if players else "team"
                break
            if all(GAP.fullmatch(text[a[2]:b[1]]) for a, b in zip(left, left[1:n])) and names.one_club(run):
                closed, kind = True, "team"
                break
        else:
            word = left[0][0]
            closed, kind = False, "particle" if word in PARTICLES else None if is_ordinary(word) or is_ordinary_misspelled(word, names) else "unknown"
        if kind:
            last = found[-1] if found else None
            if last and not closed and not last["closed"] and GAP.fullmatch(text[last["run"][-1][2]:start]) \
                    and ({kind, last["kind"]} & {"unknown", "particle"} or kind == last["kind"] == "player") \
                    and (last["kind"] == "particle" or names.can_start(last["run"][0][0])) \
                    and not names.two_names([w for w, _, _ in last["run"]], [w for w, _, _ in left[:n]]):
                last["run"] += left[:n]
                last["kind"] = kind
            else:
                found.append({"run": left[:n], "kind": kind, "closed": closed})
        left = left[n:]
    for group in found:
        run = group["run"]
        while run and run[-1][0] in PARTICLES:
            run.pop()
        if run:
            yield run


@times.finding_names
def read(conn, question, settled=None, shown=None):
    """Finds the names in a question. One that was picked, sent as its full name and id, is settled, and so is one typed in full; one sent with no id isn't a name we know.
    "shown" is what the app has shown before, for a question the app wrote. Then a full name or nickname is settled only if it was shown or sent, as the AI may have made it up."""
    names, result = names_index(conn), Read()
    text, picked, before = list(question), [], word_list(shown or "")
    for name, picked_id in sorted((settled or {}).items(), key=lambda s: -len(s[0])):
        row, run = names.by_id.get((picked_id, name)), word_list(name)
        if not run or picked_id is not None and not row:
            continue
        before_pick = "".join(text)
        spelled = words(before_pick)
        for at in range(len(spelled) - len(run) + 1):
            if tuple(w for w, _, _ in spelled[at:at + len(run)]) != run:
                continue
            first, size = at, len(run)
            if longer := names.inside_longer(before_pick, spelled, at, size):
                if row or shown is None:
                    continue
                first, size = longer
            start, end = spelled[first][1], spelled[first + size - 1][2]
            text[start:end] = "," * (end - start)
            if row:
                result.settle(row)
            elif name not in result.unknown:
                result.unknown.append(name)
        if row:
            picked.append(row)
    result.any_competition = bool(rules.ALL_COMPETITIONS.search(question))
    for start, end, code in competitions("".join(text), names):
        if code and rules.JUST_OUTSIDE.search("".join(text[:start])):
            result.excluded.add(code)
        text[start:end] = "," * (end - start)
        if code:
            result.competitions[question[start:end]] = code
    text = "".join(text)
    result.free = words(text)
    result.maybe_league = any(word in MAYBE_LEAGUE or any(distance(word, w) is not None for w in ("league", "domestic", "division", "flight")) for word, _, _ in result.free)
    league = says_league(text, result.free)
    result.league = league is not None
    if result.league and rules.JUST_OUTSIDE.search(text[:league]):
        result.excluded.update(LEAGUES)
    asked, written_out = {}, []
    groups = [(tuple(w for w, _, _ in group), group[0][1], group[-1][2]) for group in runs(text, names)]
    for n, (run, start, end) in enumerate(groups):
        was_shown = any(before[i:i + len(run)] == run for i in range(len(before)))
        full = [names.rows[i] for i in names.full(run)]
        if shown is None:
            beside = [groups[i][0] for i in (n - 1, n + 1) if 0 <= i < len(groups) and GAP.fullmatch(text[groups[min(i, n)][2]:groups[max(i, n)][1]])]
            row = names.typed_in_full(run)
            row = None if row and any(names.may_belong_to(run, other) for other in beside) else row
        else:
            meant = [row for row in picked if set(run) <= set(row["words"])]
            meant = meant + [row for row in full if row["words"] == run and row not in meant] or full
            row = meant[0] if len(meant) == 1 and (was_shown or (settled or {}).get(meant[0]["name"]) == meant[0]["id"]) else None
        if row:
            result.settle(row)
            if row in full and row["words"] != run:
                written_out.append((start, end, row["name"]))
            continue
        options = names.options(run)
        start, end = widened(result.free, text, start, end, options)
        clubs = [row["id"] for row in options if row["kind"] == "teams"]
        # Two ways to write one club, such as "atleti" and "atletico madird", are one thing to pick.
        key = clubs[0] if len(clubs) == 1 and options[0]["kind"] == "teams" and names.spells(run, clubs[0]) else run
        if key in asked:
            asked[key]["at"].append([start, end])
        elif options:
            asked[key] = asking(question, [[start, end]], options)
        elif question[start:end] not in result.unknown:
            result.unknown.append(question[start:end])
    result.asked = list(asked.values())
    result.question = question
    for start, end, name in reversed(written_out):
        result.question = result.question[:start] + name + result.question[end:]
    return result


def says_league(text, spelled):
    """Where a text without its competitions' names still says "league", and not as part of another one's name, or None."""
    for i, (word, start, end) in enumerate(spelled):
        before = spelled[i - 1] if i and re.fullmatch(r"[\s-]+", text[spelled[i - 1][2]:start]) else ("",)
        after = spelled[i + 1] if i + 1 < len(spelled) and text[end:spelled[i + 1][1]].isspace() else ("",)
        if word == "league" and before[0] not in NOT_JUST_LEAGUE and after[0] not in AFTER_LEAGUE:
            return start
    return None


def is_ordinary_misspelled(word, names):
    """Whether a word is closer to an ordinary word than to any name, such as "leauge"."""
    return any(distance(word, w) == 1 and not w.startswith(word) for w in ORDINARY) and min(names.near(word).values(), default=3) > 1


def widened(free, text, start, end, options):
    """The place of a name with the ordinary words beside it that belong to it, such as "real" in "real madird"."""
    belongs = lambda word, gap: options and word in options[0]["words"] and gap.isspace()
    for word, at, until in reversed(free):
        if until < start and belongs(word, text[until:start]):
            start = at
    for word, at, until in free:
        if at > end and belongs(word, text[end:at]):
            end = until
    return start, end


def asking(question, at, options):
    """One name the fan has to pick: the words as typed, every place they are at, and who they could mean."""
    return {"written": question[at[0][0]:at[0][1]], "at": at, "options": [{k: row[k] for k in ("id", "name", "club") if row[k]} for row in options]}


def others(conn, name, row):
    """Whoever else of the same kind a name in a query fits: one with a wildcard or with only part of the full name fits everyone who has its words."""
    names, run = names_index(conn), word_list(name)
    loose = "%" in name or run != row["words"]
    return [other for i in names.containing(run) if (other := names.rows[i])["kind"] == row["kind"] and other["id"] != row["id"] and (loose or other["words"] == run)]


def only_players(conn, name):
    """Whether these words are a name that only players have. Teams are left out: "El Clasico" does mean Real Madrid and Barcelona."""
    names, run = names_index(conn), word_list(name)
    kinds = {names.rows[i]["kind"] for i in names.containing(run)}
    return kinds == {"players"} and not all(map(is_ordinary, run))


def label(conn, row):
    """The player as the AI is told about him, with his id if another has the same name."""
    shared = others(conn, row["name"], row)
    return f'{row["name"]} ({row["club"]}{f", player_id {row['id']}" if shared else ""})'


def of(conn, kind, name):
    """The best-known player or team with this name, for questions the owner wrote."""
    names, run = names_index(conn), word_list(name)
    found = [*names.full(run), *sorted(names.containing(run))]
    return next((names.rows[i] for i in found if names.rows[i]["kind"] == kind), None)


@times.finding_names
def unsettled(conn, question, result, name, kinds=("players", "teams")):
    """The choices for the words in the question that a name the AI read came from, or nothing if it came from none."""
    names, run, spans = names_index(conn), word_list(name), []
    for word, start, end in result.free:
        if word in run and len(word) > 2:
            if spans and re.fullmatch(r"[\s'’.-]+", question[spans[-1][1]:start]):
                spans[-1][1] = end
            else:
                spans.append([start, end])
    if spans:
        span = max(spans, key=lambda s: s[1] - s[0])
        run = word_list(question[span[0]:span[1]])
        # An ordinary word is a name only as it is written, or 'home' in a query could ask about someone called Holmes.
        rows = [names.rows[i] for i in sorted(names.containing(run))] if all(map(is_ordinary, run)) else names.options(run)
    else:
        # A short name the AI knew and code didn't: the letters of "KDB" are in "Kevin De Bruyne" in that order.
        letters = "".join(run)
        short = [[start, end] for word, start, end in result.free if any(word in word_list(u) for u in result.unknown)
                 and re.search(".*".join(re.sub(r"\d", "", word)), letters)]
        if not short:
            return None
        span, rows = short[0], names.options(run)
    return asking(question, [span], [row for row in rows if row["kind"] in kinds][:CHOICES])
