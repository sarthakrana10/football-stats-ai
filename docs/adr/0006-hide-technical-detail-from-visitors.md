# Hide technical detail from visitors, keep it for the owner

The page no longer shows visitors the Read as line, the Verified and Computed labels, the Assumption labels or the SQL. They are still made, returned by the API, and stored in the Question log. The admin panel shows them to the owner. This replaces the part of ADR 0004 that says a Computed Answer is labelled and shows its query. The rest of ADR 0004, and ADR 0002's rule that code produces every number, still stand.

The site is for average fans who want one stat in 10 seconds. They can't use SQL to check an Answer, and a label such as "Computed" raises a doubt it doesn't help them settle.

## What a visitor can still check

- The Card's sentence names the player or team and what was counted.
- "See the numbers behind this" opens the full Proof, with links to the Source and the cutoff note.
- When an Everyday word such as "best finisher" was read as a stat, "See the numbers behind this" says so in plain words ("Best finisher means goals per shot"). It is the one Assumption label visitors see, because it changes what was measured.
- Coverage notes, the season, the Source and Data as of stay on the page.
- "Wrong answer?" flags the Answer for the owner. "Not who you meant?" was here too, until ADR 0009 made the visitor pick every player and team first.

## Considered Options

- **Keep it all visible**: rejected. It crowds out the answer for most visitors to serve a few.
- **Put it behind a "details" link**: rejected for now. It is one more thing to explain, and the Proof is the better check for a fan.
- **Stop making it**: rejected. The owner needs it to review flagged questions and set Verdicts.

## Consequences

- ADR 0004 relied on the label and the query to warn visitors that a Computed Answer can be wrong. That warning is gone, so accuracy rests more on the code checks, the paid Test runs and the "Wrong answer?" link.
- Defaults the app applied are less obvious. The Card has to carry the ones that change the meaning, such as "this season".
- The detail is hidden, not secret: anyone can read it in the API's reply. Nothing private may be put in it.
