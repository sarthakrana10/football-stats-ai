# Rewrite Follow-ups as full questions, and find names in code

> Changed by ADR 0009: the AI name call, kept below as a fallback, is gone. The fan picks the name instead. The rewrite stays.

The first AI call used to list the players and teams in a question. Code now does that, by comparing the question with the names in our database. An AI call comes first only for a Follow-up, which it rewrites as a full question. "And for Vinícius Júnior?" becomes "Vinícius Júnior goals away from home only last season", and every later step treats it as a new question.

Before this, a Follow-up was read together with the last question, its request and its query. Anything older was lost, so by the third question the app often dropped "last season" or "away" and answered something else with confidence. The page now sends the last three questions with the headlines shown, and nothing else is kept as memory.

Measured on 23 Dec 2026, on tuning questions:

| | Before | After |
|---|---|---|
| Conversations of three or more questions, correct (30 answers) | 43% | 80% |
| The same, wrong | 33% | 0% |
| Nickname questions, typical time with names found by AI or by code | 3.4 s | 2.2 s |

## Considered Options

- **Give every step the last three questions without rewriting**: rejected. 47% correct, and slower.
- **Rewrite seasons as years** ("2025/26" for "last season"): rejected. The AI often chose the wrong year, and wrong answers rose from 0% to 27%.
- **Keep the AI call that finds names**: rejected as the normal route. It takes about a second and sometimes listed leagues as teams. It stays as the fallback for a word code doesn't recognise, because code can't forgive a misspelled name.
- **Keep the old request and query as well as the rewrite**: rejected. Two memories can disagree.

## Consequences

- If the rewrite misreads the conversation, the Answer is wrong but looks right. The page therefore shows the rewritten question above the Answer. This is plain English, not the technical detail ADR 0006 hides.
- The headlines come back from the visitor's browser, so they are untrusted. They are used only to write a question, which then has the same limits and checks as a typed one.
- Code needs a list of ordinary words that are also names ("Young", "White") and a list of club nicknames. Both need looking after.
- The app holds the names in memory and reloads them every few minutes, so a new player can be missing for a short time after a sync.
- A first question normally needs one AI call for a Verified Answer, not two. A Follow-up needs two.
