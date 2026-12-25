# Build plan

Each step ends with something that works in the browser and is checked by tests. Terms are defined in [GLOSSARY.md](../GLOSSARY.md); decisions are in [docs/adr](adr/).

## 1. One question, end to end

Premier League, Current season, basic stats only.

- Sync script (Python): fetch the season's match reports from ESPN month by month (`scoreboard?dates=YYYYMM&limit=1000`; date ranges return 400) and store matches, teams, players and per-player match stats in Postgres (Supabase, transaction pooler, prepared statements off). Take goals and assists from each player's match stats (`totalGoals`, `goalAssists`): they exclude own goals, and penalties count. Never parse the event text.
- One Question type: **Player recent form** ("Haaland's goals in his last 5 games"). Exact name match only for now.
- Haiku 5.5 (through Runware's Anthropic-format API) turns the question into the structured request; SQL computes the numbers and the Proof; Haiku writes the Summary from the result only.
- Page (React + TypeScript): one input box, one Answer card with headline, Proof table and Summary.
- Deploy page and FastAPI backend to Vercel.
- Tests: 3 fixed test questions on saved data from finished matches.

**Done when:** the deployed page answers "Haaland's goals in his last 5 games" with a Proof that matches ESPN.

## 2. All the data, kept fresh

- All six Tracked competitions, all five Covered seasons. Run the one-time load from a laptop, in chunks (it is longer than GitHub's 6-hour job limit).
- Hourly sync and nightly correction pass (re-fetch the last 7 days) on GitHub Actions.
- **Data as of** on every Answer.
- **Reconciliation** in the nightly job: compare played/W/D/L/goals per team with ESPN's tables and top scorers with ESPN's scorer lists; fail the run on any mismatch.
- Current season switch-over rule.

**Done when:** a match finished an hour ago shows up, and a deliberately deleted match makes the nightly run fail.

## 3. The other player questions

- **Player season stat** (Season total with per-competition split), **Top players** (ties at the cut-off included), **Player comparison** (two players).
- Own goals and shootout kicks excluded from player goals.

## 4. Team and competition questions

- **Team recent form**, **Team season record**, **Head-to-head** (within Covered seasons, says so), **Competition table** (ESPN's standings as published).
- Shootouts count as draws, with the shootout noted.

## 5. Names

- **Candidates**: the visitor picks each player and team from a list (ADR 0009), unless its full name or Nickname was typed (ADR 0012). Accents, case and small misspellings don't matter.
- Header shows full name and club.
- Clear messages for "no such player" and "no Appearances this season".

## 6. Detailed stats

- From 2026/27 onward, fetch each player's per-match stats (minutes, xG, xA, Chances created and the rest) and store all of them as name/value pairs.
- **n/a** handling: a missing value is never 0; sums say how many rows they cover.

## 7. Follow-ups

- Rewrite the new question as a full one, using the last three questions and what the page showed for each (ADR 0008).

## 8. Public safety

- **Question limits**: 30 an hour per visitor, 500 a day in total; 300-character questions.
- **Example questions** answered after each sync without the AI; they keep working when limits are hit.
- The Summary call never receives the user's text.

## 9. Full test set

- About 30 fixed test questions covering every Question type and trap: unused substitute, own goal, shootout, n/a xG, accented name, ambiguous name, season switch-over.

## Accounts needed (set up by you)

- Runware: API key in `RUNWARE_API_KEY` (paid from the Runware credit). Replaced Anthropic Console on 21 Dec 2026.
- Supabase: one free project (500 MB; paused after 7 quiet days, which the hourly sync prevents).
- Vercel: free Hobby account, linked to the GitHub repository.
- GitHub: a public repository.
