"""Finds the players and clubs a question names by comparing its words with the names in the database."""
import re
import time
import unicodedata

from app import db

RELOAD_SECONDS = 600
LONGEST = 5
COMPETITION = re.compile(r"\b(?:(?:uefa )?champions league|(?:english )?premier league|la ?liga|serie a|bundesliga|ligue (?:1|un|one)|europa(?: conference)? league|conference league|world cup|fa cup|carabao cup|copa del rey|ucl|epl)\b", re.I)
# Ordinary and football words, without a plural "s" and none under 3 letters. One that is also a name ("Young", "White") counts as a name only next to another part of it.
ORDINARY = set("""
able about above accuracy accurate accurately across action active actually add added adding aerial after again against aggregate ago ahead all almost along already also
although always among and another any anybody anyone anything appear appearance appeared april are around ask assist assisted assister assisting attack attacker attacking
attempt attempted august average averaged averaging award away back bad bag bagged ball baller bang banged beat beaten beating because become been before began begin beginning
behind being below bench best better between beyond big bigger biggest bin black block blocked blue booked booking born boss both bottle bottled bottom bought box brace bring
but calculate calendar came can cannot card career carried carries carry carrying case center central centre champion championship chance change check choke choked christmas
clean clear clearance clinical close club coach collect collected collecting combined come comeback coming commit committed committing common comp compare compared comparison
competition competitive complete completed completion concede conceded conceding consecutive considering continental contract contribute contributed contribution conversion
convert converted corner correct cost could count counted counting countries country create created creating creation creative creator cross crosses crossing cup current
currently daily dangerous data date day deadliest deadly debut december decide decided decimal defeat defeated defence defend defended defender defending defense defensive
defensively del den der derby despite did didn didnt difference different dirtiest discipline distance divide divided division does doesn doesnt doing domestic dominant
dominate dominated don done dont double down draw drawing drawn drew dribble dribbled dribbler dribbling drop dropped dropping duel during each earlier early earn earned
earning efficiency efficient eight eighteen eighty either eleven elite else end ended ending england english enough entire equal europe european event ever every everybody
everyone exact exactly example except expected explain extra face faced fact fail failed failing fair fan far fast faster favorite favourite february few fewer fewest fifa
fifteen fifth fifty figure final find finish finished finisher finishes finishing first fit five fixture flight focus follow following football footballer footy for form former
forty forward foul fouled four fourteen fourth france free freekick french friday from full fulltime fun game gameweek gap gave general german germany get getting giant give
given goal goalie goalkeeper goalless goalscorer goalscoring goat goes going gone good got grab grabbed great greatest green group grown guess guy had half hammered happen
happened hard has hasn hasnt hat hattrick have haven having head header heard heaviest heavy height hello her here hey high higher highest him himself his history hit hitting
hold home hot hour how however hundred ibn ignore ignoring impact important impressive improve improved improving include included including individual information injured
injury inside instead interception international into involved involvement isn isnt italian italy its itself january join joined joint july june just keep keeper keeping kept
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
slowest smash smashed soccer sold some somebody someone something soon spain spanish speed split spot sprint squad stage standing star starlet start started starter starting
stat statistic status stay still stop straight streak striker strong stronger strongest stuff style sub substitute substituted such suffer suffered suffering sum summary sunday
super sure suspended table tackle tackled tackler tackling take taken talent talented tall tally target team teammate tell ten test than that the their them themselves then
there these they thing think third thirteen thirty this those though threat three through throughout thursday tie tied time title today together tomorrow tonight too took top
total touch touched touches tournament toward transfer treble trick trophies trophy true try tuesday turn twelve twenty twice two type typical uefa ultimate unbeaten und
undefeated under underperform underperformed underperforming underrated unique unluckiest unlucky until unused upon use used using usually van versus very via view volley von
wage wait want wanted was wasn way wednesday week weekend well went were weren what when where whether which while white who whole whom whose why will win window wing wingback
winger winless winner winning winrate with within without won wonder wondering world worse worst worth would wouldn write wrong xgi year yellow yes yesterday yet you young
younger youngest your yourself zero
""".split())


class Index:
    def __init__(self, conn):
        self.at = time.monotonic()
        self.players = self.by_word(conn, "players")
        self.teams = self.by_word(conn, "teams")

    @staticmethod
    def by_word(conn, table):
        """The names each word is in, as sets of words."""
        found = {}
        for row in conn.execute(f"select distinct name from {table}"):
            name = frozenset(word for word, _, _ in words(row["name"]))
            for word in name:
                found.setdefault(word, set()).add(name)
        return found


index = None


def names_index(conn):
    global index
    if index is None or time.monotonic() - index.at >= RELOAD_SECONDS:
        index = Index(conn)
    return index


def words(text):
    """Each word without accents and capitals, with where it starts and ends."""
    folded = "".join(db.FOLD.get(c, c.lower() if len(c.lower()) == 1 else " ") for c in text)
    return [(db.ALIASES.get(m[0], m[0]), m.start(), m.end()) for m in re.finditer(r"[^\W_]+", folded)]


def is_ordinary(word):
    return word in ORDINARY or word.removesuffix("s") in ORDINARY or len(word) < 3 or word[0].isdigit()


def kinds(run, names):
    """Whether these words are a club, a player or could be either."""
    if " ".join(run) in db.NICKNAMES:
        return ["teams"]
    if all(map(is_ordinary, run)):
        return []
    wanted = set(run)
    named = lambda by_word: set.intersection(*(by_word.get(word, set()) for word in wanted))
    teams, players = named(names.teams), named(names.players)
    if wanted in teams:
        return ["teams"]
    return [kind for kind, found in (("teams", teams), ("players", players)) if found]


def names_in(conn, question):
    """The players and clubs named, each as written, and whether the AI should read them too: for a word that is neither a name nor
    an ordinary word, or two names side by side that belong to no one player, such as "Thierry Henry" when only other Thierrys and Henrys are known."""
    names, found, unsure, last_player = names_index(conn), {"players": [], "teams": []}, False, None
    question = unicodedata.normalize("NFC", question).replace("’", "'")
    left = words(COMPETITION.sub(lambda m: " " * len(m[0]), question))
    while left:
        start = left[0][1]
        joined = [w for w in left[:LONGEST] if not re.search(r"[,;:!?()]", question[start:w[1]])]
        for n in range(len(joined), 0, -1):
            if match := kinds([word for word, _, _ in left[:n]], names):
                written = question[start:left[n - 1][2]]
                if match == ["players"]:
                    unsure = unsure or last_player is not None and not question[last_player:start].strip()
                    last_player = left[n - 1][2]
                for kind in match:
                    if written not in found[kind]:
                        found[kind].append(written)
                break
        else:
            unsure = unsure or not is_ordinary(left[0][0])
        left = left[n:]
    return found, unsure
