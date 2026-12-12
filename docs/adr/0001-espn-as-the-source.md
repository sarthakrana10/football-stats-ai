# ESPN's public API is the Source, copied into our own database

We use ESPN's undocumented public JSON API (`site.api.espn.com`) as the only Source, and copy it into our own database on a schedule instead of calling it per question. It is the only free option that covers the current season with per-player, per-match goals and assists across the Premier League, La Liga, Bundesliga, Serie A, Ligue 1 and the Champions League. "Correct" means "matches ESPN", and every Answer says so.

## Considered Options

- **API-Football (free tier)**: rejected. Free plans only get seasons from four years ago to two years ago, so there's no current season. The 100-requests-a-day limit also allowed about 14 questions a day.
- **football-data.org (free tier)**: no goal scorers or lineups without the €29/month plan. Kept as an optional free check on results and tables.
- **FotMob, Sofascore, Understat, FBref scraping**: these sites block scrapers, Understat has no Champions League, and FBref lost its Opta data in January 2026.

## Consequences

- No SLA, no published rate limit, and no changelog. ESPN cut back the API in 2026: requests for a date range now return 400, and some responses silently stop at 100 events. Every ESPN call goes through one adapter so a schema change breaks only one place.
- Disney's terms of use forbid automated access. The app is public and non-commercial, and the number of ESPN requests depends only on the sync schedule, not on how many people use the app. We accept the risk for now, credit ESPN on every Answer, and would revisit it before any commercial use.
- The copied data has to be re-synced for recent matches, because the Source can correct a goal or assist days later.
