# No embeddings or vector search

The app doesn't use embeddings, a vector database or retrieval (RAG). The AI gets the whole description of the data in its prompt, picks a Verified query or writes SQL, and the database does the maths. This confirms ADR 0002 and ADR 0004 after comparing them with the usual advice for asking questions of numerical data: embed the table descriptions and example queries, never the numbers.

Retrieval helps when there are too many tables to fit in a prompt. The AI reads two views, and the prompt that describes them is about 1,900 tokens, so there is nothing to search for.

## Considered Options

- **Embed the stats themselves**: rejected. Similar meaning is not a similar number, and code has to produce every number.
- **Embed the table and column descriptions**: rejected. They already fit in the prompt, so it adds a step and a part to look after for no gain.
- **Look up similar question and SQL pairs for Computed Answers**: not now. In the research of 23 Dec 2026, two fixed examples in the prompt took correct Answers from 78% to 74% and wrong ones from 3% to 7% (68 answers per version). Looking up the closest pair is a different idea and hasn't been tested. More Verified queries cover the same common questions with checked SQL.
- **Let the AI explain the result, or show visitors the SQL**: rejected, for the reasons in ADR 0004 and ADR 0006.

## Consequences

- A common question that Computed Answers get wrong is fixed by adding a Verified query, not an example.
- Look at similar pairs again if Computed Answers miss their bar (at least 85% correct, at most 3% wrong) in the paid check that follows the planned Verified queries.
- Look at retrieval again if the AI ever needs more views than fit comfortably in one prompt.
