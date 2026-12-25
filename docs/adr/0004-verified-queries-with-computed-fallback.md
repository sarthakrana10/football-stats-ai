---
status: superseded in part by ADR-0006 (visitors no longer see the Computed label or the query) and narrowed by ADR-0007 (one extra AI call when only the headline fails) and ADR-0011 (code checks that the Answer did what was asked, not what the question means). Since December 2026 the first AI call may also decline a question that needs a fact the data lacks, so no SQL is written for it
---

# Verified queries first, AI-written SQL as a labelled fallback

The goal changed from "answer a fixed set of Question types" to "no factual stats question gets I can't". The AI now picks a Verified query and fills its blanks, and when none fits it writes its own SQL, which gives a Computed Answer that is labelled as such and shows its query. Code still produces every number: the AI writes placeholders that code fills from the rows, the Read as line is built from the SQL that ran, and the Summary comes from a code template. This replaces the fixed Question types in ADR 0002. ADR 0002's rule that the AI never produces a number still stands.

## Considered Options

- **Keep fixed Question types**: rejected. Every new wording or stat needs new code, and most real questions would get "can't answer that yet".
- **AI-written SQL only, no Verified queries**: rejected. Without hand-checked queries there is nothing to back an honest Verified label, and accuracy on the common questions would drop to text-to-SQL levels.
- **A semantic-layer product**: rejected as too much at this size. A rules document in the catalogue and precomputed columns in the AI views (rates, Qualified flags) give most of the same gain.
- **The AI writes the Summary (a third call)**: rejected. A code template is cheaper, faster and can't state a number that isn't in the rows.

## Consequences

- The database enforces safety, not the prompt: the AI's role reads only the AI views, in read-only transactions, with a time limit and a row limit.
- A Computed Answer can run cleanly and still answer the wrong question. Code checks the SQL (for example, a rate ranking must filter on the Qualified flag), but some wrong answers will get through. That is why Computed Answers carry their label and their query.
- Today's Question types become the first Verified queries. A Computed Answer becomes a Verified query only when the owner checks and promotes it in code.
- Opinion questions ("most underrated") are still declined, with two rephrasings that can be measured.
