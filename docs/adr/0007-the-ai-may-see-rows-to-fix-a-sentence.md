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
