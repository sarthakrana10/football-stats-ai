# Soccer Stats AI

A chatbot that answers football stats questions in plain English and shows the data behind every number, so the user can check it.

## Language

### Answers

**Answer**:
The app's reply to a question: the headline result, its Proof and a short summary.
_Avoid_: Response, result

**Proof**:
The match-by-match or row-by-row breakdown that the Answer's numbers are computed from, with each row traceable to the Source.
_Avoid_: Evidence, breakdown, receipts

**Summary**:
The short text in an Answer that puts the numbers in context. It may only mention numbers that appear in the Proof. Kept with the Answer for the owner; the page shows the Card's sentence instead.
_Avoid_: Commentary, explanation

**Card**:
The short version of an Answer that the page draws: one plain sentence, and where it fits one big number, a side-by-side score, a row of games or bars. Built by code from the same rows as the Proof, never by the AI. It names the seasons it covers. A Computed Answer over every Covered season starts with "Since 2022/23," unless the question named them or it is about one match. An Answer of either kind does if the question has an all-time word, such as "career" or "ever", and its line then starts with "I don't have seasons before that." Any other Verified Answer says "in the last five seasons". The line under the sentence never repeats the seasons. When the question named none, its first button asks for the other choice: all five seasons or this one. "This season" is not offered when the player has left the club asked about or has not played this season, or not in the competition asked about, or when the club asked about has no match in a Tracked competition this season. When the question named no competition and more than one match counts, its line ends with "League and Champions League games only." A reply that a player hasn't played this season, or not in that competition, is not an Answer, but uses a Card for its one button. It has no button if he never played there in the Covered seasons. The reply that a club hasn't played in the Tracked competitions this season is the same, with a button for the last season it did.
_Avoid_: Widget, tile, headline

**Tie**:
Several players, teams, seasons or games that share the top value. Two or three are all named. For four or more the Answer says how many there are and names three: the most recent if they are games on different days, otherwise the best known. The Proof has them all, up to its limit on rows.
_Avoid_: Draw (that is a Result), joint record

**Correct**:
An Answer is correct when every number in it matches the Source. Disagreement with another site (FotMob, the official league site) is not an error.
_Avoid_: Accurate, official

**n/a**:
A value the app does not have. Never shown or counted as zero. An Answer that adds up a stat with n/a rows says how many rows it covers (for example "xG from 4 of 9 games").
_Avoid_: Zero, blank, unknown

**Data as of**:
The time the app's copy of the Source was last brought up to date, shown on every Answer. A match that finished after this time is not in the Answer.
_Avoid_: Last updated, freshness

### Questions

**Verified query**:
A hand-checked query with typed blanks (player, team, stat, competition, season, home or away, opponent, window, limit) that answers a whole family of questions however they are worded. Every blank is resolved before the query runs, a player blank only against players and a team blank only against teams. The library starts with the eight common kinds of question below and grows when a Computed Answer is checked and promoted. If a question leaves out a name or competition its kind makes no sense without, the app asks for it: a competition for a table, two teams for a head-to-head or a team comparison, two players for a player comparison. Any other missing detail gets a Computed Answer, unless the query has a default for it, such as the last 5 games or the top 10. If the AI leaves out a competition, "league", or home or away that the question names, code fills it in, and it takes out a "league" that nothing in the question asks for; anything else named but not used gets a Computed Answer. A factual question that no Verified query fits gets a Computed Answer; only a question that asks for an opinion rather than a number ("most underrated") is declined, with two rephrasings that can be measured, or one that needs a fact the data lacks, such as penalties.
_Avoid_: Template, saved query, trusted asset, question type

**Read as line**:
The line under an Answer that says how the app read the question, built by code from the Verified query and its filled blanks (or from the SQL that ran), never from the AI's wording. Kept with the Answer for the owner; the page does not show it to visitors.
_Avoid_: Interpretation, understood as

**Everyday word**:
A word such as "finisher" that stands for one named stat (goals per shot). An Assumption label records which stat was used, and the page says it in plain words with the full numbers.
_Avoid_: Synonym, alias

**Assumption label**:
A short label on an Answer for one default the app applied: the season, the stat an Everyday word stands for, the cutoff or the competitions. Kept with the Answer for the owner; visitors see only the one for an Everyday word.
_Avoid_: Tag, hint

**Coverage note**:
The line on an Answer that says the data covers only part of what was asked, such as "since 2019/20", or that a stat starts later. An Answer that already starts with "Since 2022/23," has none for an all-time word such as "career", as its Card says that there is nothing earlier. In a comparison over this season it also says which player hasn't played in it, or not in the competition the question names. If the app has none of the seasons asked for, there is no Answer and no nearest season: the reply is "I don't have 2007/08. My data covers 2022/23 to 2026/27."
_Avoid_: Warning, disclaimer

**Plain question**:
A question that code reads without the AI. It names one settled player, one stat, and at most one season and one competition or "league", as in "Erling Haaland goals this season", or it asks for the table of one Tracked competition. Any other word that isn't a filler, such as "how many", makes it a question for the AI, and so does a club. Its Answer is the same as after the AI's reading. It counts towards the Question limit and is in the Question log.
_Avoid_: Simple question, easy question

**Verified Answer**:
An Answer produced by a Verified query with only its blanks filled in.
_Avoid_: Official answer, certified answer

**Computed Answer**:
An Answer produced by a query the AI wrote for this question, because no Verified query fits. In a question about a Champions League final, a year is the year of the final, as in Titles, so 2025 is 2024/25. Its query must use every player, team, competition, season and home or away the question names. If it doesn't, the AI tries once more, and after that the app says it couldn't verify an answer. Its query is kept for the owner; the page does not label it or show the query to visitors.
_Avoid_: Best effort, fallback, guess

**Follow-up**:
A question that only makes sense with the ones before it ("And assists?", "Compare him with Saka"). It is rewritten as a full question from the last three questions and their headlines, and then answered like any other. The page shows the full question above the Answer. Players and teams the visitor picked stay picked. Nothing is kept once the page is closed.
_Avoid_: Context, conversation, thread

**Example question**:
A question shown on the page whose Answer is computed after each sync, without the AI. Example questions always work, even when a Question limit has been reached.
_Avoid_: Sample question, suggestion, preset

**Question limit**:
A cap on how many typed questions the app answers: 30 an hour per visitor and 500 a day in total. Example questions don't count towards it.
_Avoid_: Quota, rate limit, demo limit

**Question log**:
The stored record of every typed question: the question, its Answer status, its Verdict, its cost and how it was answered. Rows are kept 90 days and hold nothing that identifies the visitor.
_Avoid_: History, analytics, audit log

**Answer status**:
What the app did with a question, set when the Answer is sent and never changed: answered, declined, couldn't verify, no data or errored.
_Avoid_: Outcome, result, state

**Verdict**:
Whether an answered question was Correct or wrong, judged after the fact by a Test run or the owner. Usually empty; a visitor's thumbs down flags the question for review but does not set it.
_Avoid_: Grade, score, rating

**Test run**:
The owner's paid check of one setup (model and effort): the whole test set asked three times and given Verdicts, set against the bar for Verified and Computed Answers, and for questions that must be declined.
_Avoid_: Benchmark, eval

### Data

**Source**:
The single stats provider whose records the app treats as true. Currently ESPN.
_Avoid_: Provider, feed, API

**Tracked competition**:
One of the six competitions the app holds data for: Premier League, La Liga, Bundesliga, Serie A, Ligue 1 and the Champions League. Matches in any other competition (domestic cups, Europa League, internationals) do not exist as far as the app is concerned.
_Avoid_: League (five of the six are one, see League), tournament

**League**:
One of the five domestic leagues: Premier League, La Liga, Bundesliga, Serie A and Ligue 1. Never the Champions League. "League goals" counts all five, which for a team is its own League, and for a player every League he played in. "League" inside a competition's name means that competition.
_Avoid_: Domestic competition, division

**Current season**:
The newest season in which any Tracked competition has played a match. Until the first match of a new season, the current season is the one just finished, and Answers label it as finished. "This season" always means the Current season.
_Avoid_: This year, latest season

**Covered seasons**:
The current season and the four before it. The app knows nothing about earlier seasons, and an Answer that reaches back says which seasons it covers. The app avoids saying that someone holds a record, or "in history", as only five seasons were checked: such a sentence gets one rewrite, and stays if that fails. "Since" the first of them, or since an earlier season or year, means all five.
_Avoid_: History, archive

**Detailed stats**:
Per-player, per-match stats beyond the match report, such as minutes, xG, xA and Chances created. The app holds them from the 2026/27 season onward. For earlier matches they are n/a.
_Avoid_: Advanced stats, extra stats

**Reconciliation**:
The nightly comparison of the app's copy against the Source's own published tables and scorer lists. A mismatch means the copy is incomplete, not that the Source is wrong.
_Avoid_: Validation, audit, health check

### Players and matches

**Appearance**:
A match in a Tracked competition in which the player was on the pitch, whether he started or came on. A player's "last N games" are his last N Appearances. An unused substitute has not made an Appearance.
_Avoid_: Game, match played, cap

**Active player**:
A player with at least one Appearance in the current season.
_Avoid_: Current player, playing

**Candidates**:
Up to five players or teams, from the Covered seasons, that a typed name could mean. They are shown with "Who did you mean?" when a question has a name that wasn't picked from the Suggestions or typed in full. A full name counts as picked if only one club has it, or if it is a player's and isn't part of anyone else's name, and so does a Nickname. Accents and capitals don't matter. The user picks everything else: surnames, first names, misspellings, shared names and full names that are also ordinary words, such as "Nice". A full name or Nickname is still asked about when the word beside it may belong to the same name, as in "Inter Miami" or "Milan Baros". The app never guesses. An exact full name comes first, then the club a Nickname means, then names that contain the typed words, then the closest spellings, with the best known first in each group. How well known a player is comes from his games, goals and assists in the Covered seasons, with the current season counted three times. "None of these" keeps the words as typed. A question held for a pick uses no AI, isn't in the Question log and doesn't count towards the Question limit, unless the name only came up after an AI call.
_Avoid_: Matches, results

**Nickname**:
A short or everyday name that means one club, such as "Spurs", "PSG" or "Wolves". That club is listed first in the Suggestions, and a Nickname typed exactly counts as picking it. A word several clubs share ("United", "City") is not a Nickname.
_Avoid_: Alias, abbreviation

**Suggestions**:
The players and teams listed under the ask box while a visitor types, best known first. A club typed by its Nickname comes first. Picking one fixes who the question is about, so the app doesn't ask. Editing the name drops the pick.
_Avoid_: Autocomplete, Candidates (those come after the question is sent)

**Goal**:
A goal credited to a player by the Source. Own goals count for the team but not for any player, and penalty-shootout kicks are never goals.
_Avoid_: Score, strike

**Result**:
A match's outcome for one team (win, draw or loss) after extra time. A match decided by a penalty shootout is a draw, with the shootout noted.
_Avoid_: Outcome, W/L

**Chance created**:
A pass that leads directly to a shot. The Source calls it a "shot assist".
_Avoid_: Key pass, shot assist

**Yellow card**:
A yellow card the Source credits to a player in a match. The app has them for every Covered season, and a red card is never counted as one.
_Avoid_: Booking, card (it may be a red one)

**G+A**:
Goals plus assists, counted as two separate credits even when they come in the same match.
_Avoid_: GA, goal involvements, goal contributions

**Club points**:
3 for a win and 1 for a draw, over League matches only and before any points deductions. A match decided by a penalty shootout is a draw. Team season record, Team ranking and Team comparison count them, for whole seasons and for all matches or only home or away. Points per game, points in the Champions League and points under any further condition get a Computed Answer. The official points of a League this season are in the Competition table.

**Per 90**:
A stat divided by the minutes the player played and multiplied by 90, using the minutes the Source records. Only matches with known minutes count, so before 2026/27 a Per 90 is n/a.
_Avoid_: Per game, per match, rate

**Qualified player**:
A player who has done enough for a rate to mean something: at least 30 minutes for each match his team has played in that competition or, for a rate per shot, 0.395 shots (0.111 shots on target for goals per shot on target). Only Qualified players appear in a ranking by a Per 90 or a percentage, and the Answer states the cutoff.
_Avoid_: Eligible, regular, minimum minutes

**Season total**:
A player's or team's stat summed over every Tracked competition in one season, always shown with its per-competition split (for example "17 goals: 12 Premier League, 5 Champions League"). A total over every Covered season is split by season instead. When the user names a competition, only that competition is counted, and "league" counts only Leagues.
_Avoid_: All-competitions total, season tally

**Head-to-head**:
The matches between two teams in Tracked competitions within the Covered seasons. Never all-time.
_Avoid_: H2H record, rivalry history

### Verified queries

**Player season stat**:
One player's Season total for one stat (goals, assists, yellow cards or a Detailed stat), or for goals and assists as two separate counts, for example "How many goals has Haaland scored this season?" A question that names no stat, such as "Rice stats", gets goals and assists. It can count one past season or every Covered season, home or away games only, games against one team, or only the games he played for one team, even one he has left. Against a team, for a team he played for, or for a player without an Appearance this season, or none in the competition the question names, every Covered season counts unless the question names one or asks how he is doing now. A Detailed stat for a team he still plays for is this season's.

**Player recent form**:
One player's stats over his last N Appearances, for example "Salah's goals in his last 9 games". It can count only home or away games, games against one team or games in one Tracked competition: his "last 5 away games" are his last five away Appearances.

**Team recent form**:
One team's Results over its last N matches in Tracked competitions, or in one of them, home and away or only one of the two.

**Team season record**:
One team's Results, goals, clean sheets or Club points over a season, split by Tracked competition, or for one of them if the question names it. It can count home or away matches only. Over every Covered season it is split by season instead. A club without a match in a Tracked competition this season gets every Covered season when the question names none.

**Competition table**:
A Tracked competition's standings exactly as the Source publishes them, including deductions and tie-breaks.
_Avoid_: League table (the Champions League has no league table in this sense)

**Top players**:
The players ranked by goals, assists, G+A, Chances created, xG or yellow cards in one Tracked competition or in all of them, for one season or every Covered season, home or away. It can cover one team's players only, and then counts what each did for that team, even if he has left. Players tied at the cut-off are all included. A game without the stat isn't counted, and the Answer says so. The fewest, or any other stat, gets a Computed Answer.
_Avoid_: Leaderboard, top scorers (the stat may be assists)

**Player comparison**:
Two players' Season totals for the same stats, side by side, with the same choice of stat, season, home or away, and opponent as Player season stat.

**Head-to-head** (Verified query):
The Head-to-head matches between two teams and their Results: all of them when the question asks for a record or a count or names a season, or else the last N. An unclear "Arsenal vs Chelsea" gives the last 5. A full record covers every Covered season unless the question names one, and says "in the last five seasons". It can count one Tracked competition or only Leagues. Home or away means the first team's.

**Team ranking**:
The teams ranked by goals scored, goals conceded, clean sheets, wins, draws, losses or Club points, in one Tracked competition or in all of them, for one season or every Covered season, home or away. For goals conceded the fewest come first; for the rest, the most. Teams tied at the cut-off are all included. When goals conceded are counted over several competitions or seasons, or in the Champions League, only teams with at least half as many matches as the team with the most are ranked, and the Answer says so. A ranking by points in one whole League this season is the Competition table.

**Team season by season**:
One stat of one team with a row for each Covered season. A season in which the team wasn't in a Tracked competition is n/a. It takes the same stats as Team ranking, except points.

**Biggest results**:
The matches with the biggest goal difference, as wins or as defeats, or with the most goals, for one team or a whole competition. Every Covered season counts unless the question names one. Matches tied at the cut-off are all included. A match decided by a penalty shootout is not a win.

**Team streak**:
One team's longest run of wins, matches unbeaten, defeats or clean sheets, with its dates and whether it is still going. Every Covered season counts unless the question names one. A run counts only the matches of the season and competition asked for, so one in a named competition ignores the matches in between. Of runs equally long, the latest is shown, with how many there are and the dates of up to two others.
_Avoid_: Form (that is Team recent form)

**Team comparison**:
Two teams' records side by side, for one season or every Covered season, home or away. Asked for points, it leads with each team's Club points. Their matches against each other are the Head-to-head, which is also what an unclear "Arsenal vs Chelsea" means.

**Player season by season**:
One stat of one player with a row for each Covered season. A season without an Appearance is n/a, and so are Detailed stats before 2026/27.

**Rate ranking**:
The Qualified players of one Tracked competition ranked by a Per 90, a ratio such as goals per shot, or a percentage, for one season. The Answer states the cutoff. Without a competition, or with only "league", the question gets a Computed Answer.

**Big games**:
The number of games in which one player had at least so many of a stat. A hat-trick is three or more goals in a game.
_Avoid_: Hauls, multi-goal games

**Favourite opponents**:
The teams one player has the most of a stat against, whichever team he played for. Every Covered season counts unless the question names one. Teams tied at the cut-off are all included.

**Titles**:
Who won a League or the Champions League, which of them one player or club has won, or how many titles each club has. A League's winner has the most Club points, then the best goal difference, then the most goals scored. The Champions League's winner won the last match of that season, after a shootout if there was one. If that match was a draw without a shootout score, the app says it doesn't have the result, also for a count that depends on it. A player has won it if he has an Appearance for the winning club in that competition and season, also if he left during it. Every Covered season counts unless the question names one, but only once it is finished: the Current season counts from 15 June, and before that the Answer to a question about it says that it isn't finished and offers the Competition table. A year with the Champions League is the year of the final, so 2025 is 2024/25. With a League it is the year the season starts, unless that season isn't finished: then it is the one it ends in. "When did they last win it" counts every season. "League titles" counts the five Leagues and never the Champions League. Trophies and domestic cups are not in the data. Only a plain question about winning is answered: one with any other word, such as "relegated", "lost", "cup" or "on penalties", gets a Computed Answer. No club or player is said to have "never" won one, only not since the first Covered season, and without a named competition only not in "the five leagues I cover".
_Avoid_: Trophies, honours
