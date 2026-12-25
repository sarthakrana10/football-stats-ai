# Read plain questions without the AI

"Haaland goals this season" and "Bundesliga table" can mean only one thing, but waited about two seconds for the AI to say so. So code reads a Plain question itself and fills in the same form the AI would. All later steps, defaults and checks are the same.

This narrows ADR 0011, which says code may not work out meaning from lists of words. The stat and filler words are such a list. It is safe here because it can only turn a question away: every word has to be on it, and one word that isn't sends the whole question to the AI. Code never guesses at a word it doesn't know, and never overrules the AI.

Code reads two kinds of question:

- one settled player and one stat, with at most one season and one competition or "league"
- the table or standings of one Tracked competition

When the words fit but the meaning isn't certain, it is also turned away. "How many goals did he score", with no season, may mean all of them, and "in how many minutes has he scored" isn't about his minutes.

## Considered Options

- **Read clubs too**: rejected. "Arsenal goals" can mean goals scored, scorers or matches.
- **Skip the unknown words**: rejected. That drops a condition, such as "per game", and gives a confident Answer to a different question.
- **Read a rewritten Follow-up**: rejected. The AI wrote those words, not the fan.

## Consequences

- When code and the AI would read a question differently, take the wording off the list. Don't add a rule for it.
- A new stat or a change to what the prompt says about seasons has to be made here too, or code and the AI drift apart.
- A Test run no longer tests how the AI reads Plain questions.
