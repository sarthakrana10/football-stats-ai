# The AI decides what a question means; code checks that the Answer did it

Some Answers were right for a different question: a named club was ignored, or "how many matches" counted players. Nothing compared what was asked with what the query did, and some code checks guessed the meaning from lists of words and overruled the AI when it was right. So the AI decides what a question means, and code checks that the Answer did it.

This narrows ADR 0004. Its code checks may test facts: a picked player or team, a competition from a fixed list, "league", a season written out, home or away, and whether a query counts each match once. They may not work out meaning from lists of words. Word lists stay only for fixed names, such as "prem". "Against" is also a checked condition, and a written range, such as "since 2019/20", is a season fact. Words such as "outside" may only make code step back: it fills no blank from them, and it turns down an Answer that counts the competition named right after them. They never decide what the Answer is. One exception: the AI sometimes writes "league" when the question names no competition, so code takes that "league" out, unless a word such as "domestic" could ask for it. A wording missing from that list counts every competition. The list of all-time words, such as "ever", picks only the wording about where the data starts, never which rows count, though an older check with it sends back a query that reads only this season. A list of stat words may only send a question on to a Computed Answer, except that "record and points", or "wins and points", adds the points to a club's record. ADR 0002's rule stays as it is: code produces every number.

## Considered Options

- **Longer word lists**: rejected. The next wording is always missing, and a wrong guess overrules a right reading.
- **Trust the AI without a check**: rejected. It sometimes leaves out a condition or counts a match once for each player, and the wrong Answer looks as sure as a right one.
- **A second AI call that checks the first**: rejected. It costs time on every question and can be wrong in the same way.

## Consequences

- A Computed Answer's query that fails a check gets the one existing retry, which is told what was wrong. A second failure is "couldn't verify".
- A check can block a right Answer. If one blocks more right Answers than it stops wrong ones, narrow it or take it out.
- Checks that still guess meaning from words are replaced as each part of this work is done.
