# A run that passed after a push waits for the nightly look of the bot-health bot

- Status: accepted, amends [0019](0019-a-failing-bot-keeps-one-issue-open.md), [0126](0126-a-failure-issue-waits-for-the-jobs-that-failed.md) and [0176](0176-the-bots-of-events-start-the-bot-health-bot-after-a-failure.md), amended by [1480](1480-what-follows-a-public-release-has-a-run-of-its-own.md), which leaves the pass of a run that a bot started by hand and a run that a newer one replaced to the nightly look too, and by [1485](1485-the-verification-starts-what-brings-a-release-on.md), with which a run that the token of a job started tells the bot of its failure itself
- Date: 2026-12-22

## Context

The bot-health bot starts at the end of every run of a bot of `main`. After a failure it runs the failed jobs once more or keeps an issue; after a pass it has one thing to do, to close the issue of that workflow, and hardly ever is one open. GitHub can't ask for an issue in the condition of a job, so each of these ends took a runner for about 35 seconds.

From 21 December 2026, 15:30 UTC, to the same time a day later, the watched workflows of `main` ended like this:

| Repository | Passed at once after a push or another workflow | Passed after a schedule or a start by hand | Failed, ran again or was cancelled |
| --- | --- | --- | --- |
| repo-blueprint | 312 | 27 | 64 |
| promptline | 350 | 48 | 95 |
| paperless-sync | 115 | 18 | 50 |
| homedarts-for-autodarts | 90 | 17 | 22 |

A merge alone makes eight to ten of them: the release bot, the branch bot, the screenshots, the scanners, the settings and the dashboard all start on it. An account on the free plan runs about 20 jobs at once, and on that day a check of a pull request waited 16 to 27 minutes for its runner.

## Options

1. **As before:** the issue closes within minutes, and every pass takes a runner.
2. **No pass at all starts the bot,** and the nightly look closes every issue. *Re-run failed jobs* after a fix would leave its issue open until the night as well.
3. **Only the passes that come by the hundred wait:** those at the first attempt of a run that a push or the end of another workflow started. A pass of a schedule, of a start by hand, of a published release or of a second attempt still closes the issue at once.
4. **A variable of the repository that says whether an issue is open,** which the condition of the job can read. The token of a job may not write one, so the bot would need the key of the release app.

## Decision

Option 3, in the `if` of the job *look at the end of a bot's run*. Every failure, time-out and cancelled run still starts the bot at once: a job that ran out of its time ends as cancelled, and nothing in the event tells it from a run that a newer one cancelled.

The nightly look closes the issues that wait. It reads the latest run of every workflow as before, and when that one passed without a job that failed, as a push that only planned the screenshots, it now reads every earlier pass after the failure on its page of 50 runs, no longer five: a busy day has 30 to 40 pushes behind the one that rendered. *Findings* is the one watched workflow whose runs after another workflow the nightly look leaves out, because GitHub gives those after a check of a pull request the default branch too; its daily schedule closes its issue, and a test asks for a schedule of every workflow like it.

## Consequences

- About nine of ten passes start no job, which is 90 to 350 jobs a day less in each of these repositories.
- The issue of a bot that works again after a merge stays open until the next run by its schedule, the nightly look, or a start of *Bot health* by hand, a day at most and mostly hours. The issue says so.
- One end of each workflow waits in line while the bot looks at another, and a newer end takes its place. A pass that skipped the job that failed no longer takes the place of that failure.
