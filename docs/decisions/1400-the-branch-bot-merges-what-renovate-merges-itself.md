# The branch bot takes what Renovate merges itself into its line, and merges it once every check of its head passed

- Status: accepted, amends [0028](0028-bring-one-pull-request-at-a-time-up-to-date.md), [0151](0151-the-bots-after-the-checks-start-the-branch-bot-when-a-check-failed-for-good.md) and [0157](0157-the-reviews-of-main-bind-people-and-the-branch-bot-merges-the-bots-past-them.md), amended by [1518](1518-the-release-goes-first-and-a-person-turns-auto-merge-off-for-good.md), with which one whose auto-merge a person turned off waits for a person
- Date: 2026-12-21

## Context

A rule of Renovate can turn GitHub's auto-merge off with `platformAutomerge: false` and keep `automerge: true`. Renovate then merges the pull request itself, in one of its runs, every two hours: when every check of its branch is green, also those that no rule of `main` requires, the branch is up to date and nobody else changed it. Projects take such a rule where a check that isn't required decides, or where a bot commits onto the branch after the checks: the image of the Home Assistant demo in Dennis-Otto/homedarts, the group of Paperless-ngx in Dennis-Otto/paperless-sync and Dennis-Otto/paperless-unified-search, and the release of paperless-sync in paperless-unified-search. In paperless-sync, the workflow of the fixtures commits new fixtures of the contract tests onto Renovate's branch after the end-to-end tests passed; GitHub's auto-merge would merge before them.

The line of the branch bot ([0028](0028-bring-one-pull-request-at-a-time-up-to-date.md)) took only the pull requests with GitHub's auto-merge on, so it left such a pull request out, and the strict required checks of `main` took it only while it was up to date. Every merge of another pull request left it behind again; Renovate rebased it in its next run, its checks ran for an hour, and by then the next merge had come. Dennis-Otto/paperless-unified-search#593 waited from 2026-12-18 that way, and such pull requests merged only when someone turned auto-merge on by hand.

Dennis-Otto/repo-pager#287 showed the other way in: Renovate didn't turn its auto-merge off. GitHub did, three seconds after its last required check passed, when it tried the merge: the event `AutoMergeDisabledEvent` of the timeline names the reason `repository_rule_violation`, "Repository rule violations found", and the release app, which had turned it on, as its disabler. Its branch was up to date, every commit verified, no conversation open and every analysis of code scanning there; Dennis-Otto/paperless-sync#649, a `blueprint/update`, ended the same way five seconds after its last required check. Which rule GitHub saw at that moment its event doesn't say, and nothing of the blueprint turns off the auto-merge of a pull request of Renovate. Such a pull request kept Renovate's own automerge in its description, and waited outside the line as well.

## Options

1. **Turn GitHub's auto-merge on for such a pull request.** It merges as soon as the required checks passed, before a check that isn't required, the one that the rule waits for, and before the fixtures; it undoes what the project chose.
2. **Leave it to Renovate, and only bring it up to date.** Renovate merges once every check is green, but only in a run of its own, every two hours; a merge of another pull request in between leaves it behind again.
3. **The branch bot takes it into its line and merges it as Renovate would:** once its head is up to date and every check of it passed, required or not, no workflow of its head still runs, no run of it kept fixes that a bot commits onto its branch, and the bots made every commit of it.

## Decision

Option 3, in `blueprint/branches.py`.

- **Which one.** A pull request from a branch `renovate/` of the repository, without GitHub's auto-merge, whose description says in its last line about automerge, Renovate's own after the notes of the release, `**Automerge**: Enabled.`. Renovate writes `Disabled by config` there for a rule without automerge, and `Disabled because a matching PR was automerged previously` for one that it no longer merges.
- **Its place.** By the time when it was opened, since it has no time at which auto-merge was turned on, among the others; it moves up and waits like any other, and the bot brings it up to date with GitHub's update of the branch, as the release app, never with a push to `renovate/`.
- **Every check.** Each check of its head counts, not only the required ones, and a required one that never reported holds it up as well. It is in flight while one of them hasn't ended or a workflow run of its head still runs, and a check that failed, cancelled or timed out lets the next one move up, as a failed required check does.
- **The merge.** When every check passed, the bot merges it as the release app, by its head, as Renovate would: only in a job, only when every commit of it is a signed commit of the bots, since Renovate merges no branch that someone else changed, only where no review of `main` holds it up unless `REVIEWS_OF_MAIN` lets the bots past it ([0157](0157-the-reviews-of-main-bind-people-and-the-branch-bot-merges-the-bots-past-them.md)), and not while a run of its head kept an artifact `fixes-…` in its latest attempt, the fixes that a bot is about to commit. A merge that GitHub refuses waits, with what GitHub said, and the next run tries again.
- **What starts the bot.** Besides a merge, the schedule and a failed check, the job `branches` of `after-checks.yml` starts it after a check that passed for the head of a pull request of `renovate/` from the repository, once the API says that the pull request has no auto-merge and Renovate's automerge is on ([0151](0151-the-bots-after-the-checks-start-the-branch-bot-when-a-check-failed-for-good.md)). Each run of the bot cancels the one before it, so the last check to pass decides.

## Consequences

- A pull request whose rule says `platformAutomerge: false` merges as soon as every check of it passed and it is first in the line, rather than whenever a run of Renovate finds it green and up to date at once; Renovate, which may merge it first, finds it merged.
- Its checks are stricter than those of auto-merge: every one of its head, not only the required ones, and none that hasn't reported.
- Turning GitHub's auto-merge off never held such a pull request back, since Renovate merges it anyway; to hold one, close it or turn off `automerge` in its rule.
- A pull request whose auto-merge GitHub turned off after a rule refused it, such as repo-pager#287, merges by the bot once every check passed; when GitHub refuses that merge too, its summary says why.
- The job `branches` reads the pull request of every check that passed for a branch of Renovate, one call of the API, and starts the bot only for such a pull request.
