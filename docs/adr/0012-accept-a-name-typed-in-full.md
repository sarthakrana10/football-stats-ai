# Accept a name typed in full

A name typed in full no longer has to be picked. Asked about "Arsenal", the app used to reply "Who did you mean by Arsenal?" and list one club. That tap cost time and prevented no mistake, because a full name that only one player or club has isn't a guess.

This narrows ADR 0009. Code settles a typed name when it is one of these:

- a club's full name that no other club has, even if it is also part of a player's name
- a Nickname, because each one on the app's list means one club
- a player's full name that isn't also part of another player's or a club's name

Accents and capitals don't count. A longer name wins over a club inside it, so "Everton Pereira" is the player. The Answer carries the id, as it does after a pick, so its buttons and Follow-ups keep the player or club. The AI gets the club's full name in place of the Nickname, as it does after a pick.

The rest of ADR 0009 stays. The app still asks about surnames, first names, misspellings, shared names and a word that several clubs share. It also still asks in these cases:

- **The full name is also an ordinary word.** "Nice goals" may not be about the club. Code asks about any name that isn't a Nickname and has only ordinary words in it, and about the clubs on a short list: Angers, Lens and Nice.
- **The word beside it may belong to the same name.** "Inter Miami" isn't Internazionale, and "bayern leverkusen" is a misspelled Bayer Leverkusen. A club beside part of a player's name is asked about too, because "Milan Baros" isn't AC Milan. The club stays settled beside another club or a player's full name.
- **The AI brought the name in.** A name in a rewritten Follow-up is settled only if the fan typed or picked it, or the app showed it.

## Considered Options

- **Keep one rule with no exceptions** (ADR 0009): rejected. It is easier to explain, but the fan taps once more for each name to confirm what was already clear.
- **Accept a famous surname too**: rejected. "Silva" fits many players, and a wrong guess looks like a right Answer.

## Consequences

- If a player who isn't in the data has the same full name as one who is, the fan gets the one in the data. The Answer shows his name and club.
- A new player whose name contains another player's full name makes the app ask about the shorter name again.
- A fan who types a club and a surname side by side, as in "Arsenal Saka goals", picks both.
- When a new club's name is a word that fans also use but that isn't in the code's ordinary words, it has to be added to the list.
