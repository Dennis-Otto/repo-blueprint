# The bot-health bot asks for a new build of a refresh that only its age held

- Status: accepted, amends [0144](0144-the-bot-health-bot-brings-back-a-pull-request-of-renovate-that-a-merge-by-hand-parked.md) and [0172](0172-a-young-version-of-main-stays-in-the-refresh-and-a-refresh-that-takes-one-back-holds.md), amended by [1466](1466-a-runner-goes-to-what-can-still-change-a-merge.md), with which the look has every update of Renovate built anew that failed on an older `main`, a refresh that failed for more than its age among them
- Date: 2026-12-21

## Context

The weekly refresh of the lock files merges by itself only from versions a week old ([decision 0137](0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md)): the step *Check the age of what the refresh of the lock files brings* of the check dependency-review holds its pull request while it brings a younger version, takes back a version of `main`, or changes a file whose versions the step can't date. Renovate builds the refresh only in its weekly window, on Mondays, and leaves an open one alone outside of it (`updateNotScheduled: false` in `.github/renovate-blueprint.json5`), so that what merges is what the checks saw and a refresh doesn't start every check again with each merge into `main`. The branch bot moves on no pull request whose required check failed: it waits for a fix.

So a refresh that the age held stayed red until the next Monday, also once each version that it named was a week old, or once `main` had moved on with what lets it pass. In December 2026 such holds lasted from 42 to 500 hours, [#1358](https://github.com/Dennis-Otto/repo-blueprint/pull/1358) 157 hours and [promptline#23](https://github.com/Dennis-Otto/promptline/pull/23) 21 days, and the box for a rebase of a refresh was ticked 14 times, by the maintainer or by the bot-health bot after a merge by hand ([decision 0144](0144-the-bot-health-bot-brings-back-a-pull-request-of-renovate-that-a-merge-by-hand-parked.md)): each time Renovate built the refresh anew at once, in any window, and it merged once its checks passed.

## Options

1. **Renovate updates the refresh outside its window,** with `updateNotScheduled: true`: it would build the refresh anew with every merge into `main` and start every check of the pull request each time, also while a version is still young.
2. **The step of the age runs again on its own** once the versions are a week old. It judges the head as it is: a version of `main` that the refresh takes back holds however old it is, and a refresh that a moved `main` would change stays as it was. Only a new branch, from the versions a week old by then, brings what passes.
3. **The nightly look of the bot-health bot ticks the box for a rebase of a refresh that only its age holds, once that reason may be gone,** as the maintainer did: Renovate builds the branch anew from `main`, and every check judges it again.

## Decision

Option 3. The look of decision 0144 takes each open pull request of Renovate on its automatic path whose branch is that of a refresh, as the step of the age names them, `renovate/lock-file-maintenance`, `renovate/pip-compile-refresh` and `renovate/composer-lock-file-maintenance`, and ticks the box for a rebase in its description when:

- **Only the age holds it:** every check of its head has ended, by the newest run of each name, and the only one that failed is dependency-review, whose only step that failed is that of the age. A check that a concurrency group cancelled doesn't count.
- **Nothing asks for a new branch yet:** the box isn't ticked, and the pull request has no label `rebase`.
- **The reason may be gone:** each version that the step named is a week old by now and was younger when Renovate built the head; or `main` has a commit that the head lacks, and the head is at least 20 hours old, so that a moved `main` brings a new branch once a day at most, and the next nightly look counts even when GitHub starts its cron a few minutes early.

The look learns when each version is a week old from the check itself: `blueprint.py locks --age` writes a notice, *When the refresh may pass*, with the minute from which each version that holds the refresh is a week old, where it can date every one, and the look reads the annotations of the check through the API, as Harden-Runner lets the job reach no host of the logs. A refresh with a file or a version that nothing dates gets no notice: only a moved `main` brings it a new branch. The summary of the look names each refresh that it waits with, and from when.

## Consequences

- A refresh that a young version held merges by itself within a night after the version is a week old, and one that a moved `main` may let pass gets a new branch within a day, instead of waiting until the next Monday.
- Nothing is loosened: the new branch runs every check again, the age in full, and a refresh that brings a young version again waits again. Renovate still builds the refresh by itself only in its weekly window: `updateNotScheduled` stays `false`.
- A refresh that something other than its versions holds, such as a change of a source file on its branch that the step can't date, gets a new branch once a day while `main` moves on, with a run of its checks each time, until its cause is fixed.
- The step of the age writes one notice more, which also tells a person from when the refresh may pass.
