---
status: superseded in part by ADR-0004 (fixed Question types replaced by Verified queries with a Computed fallback) and narrowed by ADR-0007 (the AI may see rows when it fixes a headline)
---

# The AI interprets the question; code computes every number

The language model only turns a question into a structured request for one of a fixed set of Question types, and writes the short Summary afterwards. Plain code runs the request against our database and produces the headline number and the Proof. We chose this because the product promises exact numbers that match their Proof, and a model that counts, sums or copies rows itself will sometimes get them wrong with full confidence.

## Consequences

- The app can only answer questions that fit a known Question type. A question that doesn't fit gets a clear "can't answer that yet", not an improvised answer.
- The Summary may not contain any number that isn't in the Proof. This is enforced by a check in code, not only by the prompt.
- Adding a new kind of question means adding a Question type in code, not just changing the prompt.
