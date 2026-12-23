# Answer for a clearly better-known player instead of asking

> Replaced by ADR 0009: the app always asks. The way fame is worked out here is still used, but only to order the list.

When part of a name fits several players, the app answers for the best-known one if he is at least 2 times as well known as the next. Otherwise it answers for the only Active player, as before, or shows the Candidates. A Candidate whose name has the typed word whole comes before one that only contains it, so "saka" is not Wan-Bissaka.

Before this, two Active players with the same surname always led to a question. "Mbappe goals" asked Kylian or Ethan, which is a poor first reply for a fan who wants an answer in 10 seconds.

How well known a player is comes from our own data: 2 points per Appearance and 3 per goal or assist, over the Covered seasons, with the Current season counted three times. The same order is used for suggestions and lists of Candidates.

## Why 2 times

Measured on 23 Dec 2026 with the 292 different surnames of the 300 best-known players:

| Rule | Surnames answered without asking |
|---|---|
| Only one Active player (old rule) | 224 |
| At least 3 times | 255 |
| **At least 2 times** | **265** |
| At least 1.5 times | 281 |

At 2 times, "mbappe", "cole", "bellingham" and "martinez" (Lautaro, 926 against 387) are answered. "silva" (628 against 411) and "williams" (589 against 531) still ask. At 1.5 times "silva" would be answered too, although many fans mean someone else. The owner chose 2.

## Considered Options

- **Always ask**: rejected. It is never wrong, but it makes the most common names take an extra step.
- **Always take the best known**: rejected. It would silently pick between players who are about equal.
- **Let the AI decide**: rejected. It can't be tested or repeated, and its idea of fame is out of date.
- **Fame from outside our data** (search counts, followers): rejected. It needs another source to keep in step.

## Consequences

- The app will sometimes guess wrong. The Answer therefore always gives the full name, and "Not who you meant?" lists the others. A player picked from the suggestions always beats the guess.
- The score knows only our data. Cristiano Ronaldo scores 23, so "ronaldo" still asks.
- The same typed name can change meaning during a season as scores move.
- The rule is for players only. Teams still use the Active rule.
