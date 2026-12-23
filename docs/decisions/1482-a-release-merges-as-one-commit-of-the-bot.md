# A release merges as one commit of the bot, so its message on main never stops the workflows

- Status: accepted, amends [1472](1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md)
- Date: 2026-12-23

## Context

[Decision 1472](1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md) lets the checks of the release pull request wait. The commit of release-please has the words at which GitHub starts no run in its sign-off, the one text that its config sets beside the title. The record said that the title and the description must never hold these words, as they become the message of the squash commit.

It missed a third part of that message. GitHub's squash also takes the lines `Signed-off-by` and `Co-authored-by` of every commit of the pull request, whatever the settings say of the description. The release 1.36.0 merged on 2026-12-23 at 11:52 UTC, and line 61 of its message on `main` was the sign-off of release-please's commit. GitHub started no workflow for it, so nothing published the release, and nobody heard of it. The commits of the older releases on `main` show the same rule: they carry only the `Co-authored-by` of the release app, as no commit of theirs had a sign-off. The same words in the body of the second commit of 1.36.0 stayed behind.

No other repository was affected, as 1.36.0 would have brought them the change.

## Options

1. **Give the merge a message of its own.** Only the merge of the bot could. Whoever merges by the button, by auto-merge or by the pager gets the message of GitHub.
2. **The trailer `skip-checks: true`,** which GitHub [documents](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/skip-workflow-runs) beside the words. It is a trailer as well, and nothing says that a squash leaves it behind.
3. **Leave the sign-off out.** The push of release-please would start every check, and the commit after it wouldn't end those runs.
4. **Let no commit of release-please stay on the branch.** The release bot puts its own in its place, seconds after it.

## Decision

Option 4.

- **The branch of the release pull request is one commit of the release bot.** `blueprint.py release write` makes it right after release-please, on the same commit of `main`, with the files of the branch, the changelog and the index of the records of decisions. It does so in every run in which the branch still has a commit of release-please, not only when the changelog changes.
  - While the checks wait, the body of the commit has the words, never a trailer.
  - When they start, a new commit without the words takes its place. So at the merge, no commit of the branch has them anywhere, and GitHub's message can't either, whoever merges.
  - Somebody who pushes to the branch in the same moment loses nothing: the bot then stops, and its next run takes the push in.
- **The check *conventional title* reads these lines of every commit,** in every pull request, and fails when one has such words. The title and the description it reads already. In the release pull request, it gives the bot a minute to replace the commit of release-please.
- **The branch bot looks whether the last merge had a run of Release,** in each of its own runs, and starts Release when GitHub has none for it ten minutes later. It takes no runner for that. It runs with every auto-merge that somebody turns on or off, and every six hours. The daily run of Release would publish a missed release as well.
- **The warning about squash commits that take the messages of the commits** is gone: the one commit that merges has nothing to hide.

## Consequences

- A release publishes with its merge again, by whichever way it merges.
- A commit that the fix bot or a person adds to the release pull request becomes part of the one commit with the next change of the changelog.
- A release that GitHub starts nothing for waits up to six hours in a repository in which nothing else happens. No bot with a runner of its own is certain to run sooner after a release, and one more for every release wasn't worth it.
- A person whose name in a commit holds such words has to write the message anew. The check says how.
