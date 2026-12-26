# Try code changes as a fan

Tests and code review can both pass while a fan still gets a wrong or confusing Answer, because they check what was built and not what the page shows. So before a pull request that changes what fans see is merged, an agent runs its version of the app and asks it questions through the real page, on a phone-sized screen. It fixes what is wrong and asks again, for at most 3 rounds. If something still fails, the pull request waits for the owner.

Other pull requests skip it: documents, tests, CI, the sync, the admin pages and the owner's tools. A list of files decides, and a new file in the app counts until it is added to the ones left out. A pass doesn't approve a merge.

Each round works like this:

- **Questions.** The agent writes up to 12 from the ticket, before it reads the code. They test what was promised, in the words a fan would type. After a fix it adds new wordings, so that the fix isn't made to fit one sentence.
- **Data.** The app runs on a local copy of the live database. The copy is replaced when it is over a week old, and visitors' questions are left out of it.
- **AI.** The calls are real, because the AI's reading of a question is a large part of what can go wrong. Four questions cost less than half a cent.
- **Judging.** The agent looks at a screenshot of every question and checks each number with a query of its own. The app's Proof can be wrong in the same way as its Answer.

The check is called `verify` in the owner's tools. It has nothing to do with Verified queries. Its scripts are part of the owner's agent setup and are not in this repository.

## Considered Options

- **Run it on every pull request**: rejected. It costs time and AI calls, and a document gives it nothing to look at.
- **Check the live site after merging**: rejected as the only check. Fans would meet the mistake first. Made-up visitor questions still go to the live site every few hours, to find problems nobody was looking for.
- **Run a pull request against the live database**: rejected. Its code could change live data, and its questions would fill the Question log.
- **Use made-up AI replies**: rejected here. The tests already do that, and they can't show how the AI reads a new wording.
- **Run it in CI**: not now. CI would need the AI key and a copy of the data, and someone still has to look at the screenshots.
- **Repeat until everything passes, with no limit**: rejected. A problem that survives 3 rounds usually needs a decision from the owner.

## Consequences

- It doesn't replace a Test run. Twelve questions show whether one change works, not how accurate the app is.
- It can't check the admin pages, which need a sign-in, or how fast the live site is.
- A problem that `main` has too, and that the ticket didn't promise to fix, is reported and left out of the pull request.
- A change to the page's ask box, name picker or `/api/ask` reply can break the scripts, and no test in this repository will notice.
