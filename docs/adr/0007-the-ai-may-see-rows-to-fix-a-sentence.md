---
status: amended on 25 Dec 2026 (code writes the sentence when four or more are tied) and 26 Dec 2026 (number words that aren't results, and records), see the amendments
---

# The AI may see the rows when it fixes a headline

When a Computed Answer's query passes its checks but its headline doesn't, the app keeps the rows and asks the AI for a new headline only, with the rows in front of it. Before this, the app threw the rows away and asked for a new query and a new headline, both written without seeing any data.

The AI writes the first headline before the query runs. It can't know that three teams are level on 15 points, so it names one winner and the check rejects it. In the research of 23 Dec 2026, 25% of Computed questions were retried, mostly over wording and not a wrong query. Keeping the rows took correct Answers from 79% to 93% on 120 tuning answers, and the wait that 9 in 10 answers beat from 14.8 to 10.9 seconds.

This narrows two earlier decisions. ADR 0004 rejected an extra AI call for wording; this call is made only after a headline fails. ADR 0002's rule still stands: code produces every number. The AI still writes placeholders such as `{1.goals}`, code fills them, and the new headline goes through every headline check again.

## Considered Options

- **Start again with a new query** (today): rejected. It costs about 7 seconds and often repeats the same mistake, because the AI still can't see the rows.
- **Always write the headline after the query runs**: rejected. It adds a call to every Computed Answer, and most first headlines pass.
- **Code writes the sentence when the AI's fails**: rejected. It works for one row, but for a list it reads like a data dump and can miss the point of the question.
- **Drop the headline checks**: rejected. They stop one winner being named when several are tied.

## Consequences

- The first rows of a result are now sent to the AI provider. They hold only public football data. Nothing about the visitor may ever be added to them.
- Every check has to say whether the query or the headline is at fault. A new check that doesn't say counts as a query fault, which is the slower, safer route.
- The AI can still describe correct rows badly, for example by naming the wrong player. In the tuning run wrong answers went from 3 to 6 of 120, so the paid Test run has to watch this number.
- There is one repair. If it fails too, the app says it couldn't verify an answer.

## Amendment, 25 Dec 2026: four or more tied

The owner decided that a tie of four or more says how many share it and names three, instead of listing them all. The AI writes its headline before it knows of a tie, and a repair would cost a wait and could still miscount. So for such a tie code writes the first sentence, or keeps the AI's if it is true of all of them, and adds the three. This is an exception to the rejected option "Code writes the sentence when the AI's fails". For two or three tied, and for everything else, the AI's one repair stays the only way.

- **What is tied comes from the query and its rows**, never from words in the question such as "most" or "record" (ADR 0011): what it ranks by, and whether it picks out the top. A query that returns everything it found may be a plain list, such as who scored in one match, so an AI headline that names everyone stays.
- **Whether players or games are counted comes from the AI's headline**: players if it quotes the player and no opponent, date or season.
- **A number of tied is no longer always a typed number.** `without_tied` lets a headline say "Four players share the record", but only when code counted the same number of the same thing. Any other typed number is still refused, apart from those in the two amendments below.
- The few words code knows for this ("players", "share", "leads") are only looked for in the AI's headline. A word that is missing there gives code's own sentence or a repair, never another Answer.

## Amendment, 25 Dec 2026: the fan's own number

A headline may repeat a number the fan typed in two cases: it names a group ("big six"), or the query keeps only rows or groups with it (`numbers_asked_for`). In the second case the sentence has to say what the number is of: one game, one season, or a total for the seasons and competitions the answer names. When code can't tell, the headline is refused, as a needless repair is better than a false number.

## Amendment, 26 Dec 2026: number words that aren't results

`without_other_uses` lets the AI type a number word in three uses, as refusing them cost a repair for a right headline:

- **"One" that means "a"**, as in "by one player" or "in one match". It has to come after a word such as "most" or "record", or right after a filled-in amount and its noun, as in "{1.goals} goals in one match". There it says what the amount is of. "Has {1.goals} goals and has played in one match" is a count of matches, so it is refused.
- **"The five leagues"**. The app always covers five, so the number can't be wrong. "Across the five leagues" is accepted anywhere, as it says what was counted. "In the five leagues" is accepted only before the first value of the sentence, as after it the words may claim that a player scored in all five.
- **"Top three" or "bottom three" with exactly that many rows.** Code has counted the rows. The words have to introduce the list, before its first value or right after "are the" or "were the". "{1.team} finished above the bottom three" is a claim about one team, so it is refused.

## Amendment, 26 Dec 2026: records, and where the data starts

- **A sentence that speaks of a record, a career or history gets the one repair**, as the app checks only five seasons. A club's results may be called a record: "head-to-head record", "best away record", "a record of {1.wins} wins". "Four players share the record", which an earlier amendment gives as an example, is now refused for that word.
- **That word alone never costs the Answer.** If the repair fails or takes too long, the first sentence is shown if nothing else is wrong with it, or else the repair if it is wrong only for that word. Code takes out "in history", "all-time" and "across his whole spell at the club" itself, without a repair.
- **Code writes "Since 2022/23," and "I don't have seasons before that."**, after every check, with the season from the data. Before the checks it takes out the AI's own "since 2022/23" or "in the last five seasons", but only when the query counted every Covered season. Otherwise those words are checked as before.
