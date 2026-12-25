# Always pick the player or team

> Narrowed by ADR 0012: a full name that fits only one player or club, and a club's Nickname, are accepted as typed. Everything else is still picked.

The app never guesses which player or team a fan means. A name the fan types has to be picked from a list, either from the suggestions while typing or from "Who did you mean?" after Ask. There is no exception for famous names, nicknames or a full name typed exactly. This replaces ADR 0005, the AI name call in ADR 0008 and "Not who you meant?" in ADR 0006.

Before this, a shared surname went to the better-known player, and a misspelled name cost an extra AI call. Both could give a confident answer about the wrong person. "Wayne Rooney", who isn't in our data, was once answered as another Wayne.

A pick is the full name plus its id, and the server checks it in code before any AI call. A question held there costs nothing and doesn't use up the Question limit. Two cases can only be asked about after an AI call, so they are counted and logged: an ordinary word the AI read as a name ("White"), and a shared name that the rewrite of a Follow-up brought in. Fame, worked out as in ADR 0005, now only sets the order of the list.

## Considered Options

- **Guess the clearly better-known player** (ADR 0005): rejected. It saves a tap, but a wrong guess looks like a right answer.
- **Let an exact full name through**: rejected by the owner. One rule with no exceptions is easier to understand and to test.
- **Ask the AI to correct misspellings**: rejected. It costs money and about a second, and the fan would still have to trust its guess.

## Consequences

- A fan who ignores the suggestions needs one extra tap for each name, even when it is spelled perfectly.
- Names the fan didn't type aren't asked about. The page's own buttons carry the id, and "he" in a Follow-up means the player already being talked about.
- An ordinary word can be taken for a name. "None of these" always gets past it.
- Finding names needs no paid test, because no AI is involved.
