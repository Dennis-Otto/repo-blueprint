# The branch bot waits for a gate that hasn't reported and for the release

- Status: accepted, amended by [1518](1518-the-release-goes-first-and-a-person-turns-auto-merge-off-for-good.md), with which the release goes first from the moment when its auto-merge is on, and holds up nothing once three hours have passed
- Date: 2026-12-22
- Amends [0028](0028-bring-one-pull-request-at-a-time-up-to-date.md) and [0175](0175-the-release-pull-request-is-rebuilt-once-before-it-merges.md)

## Context

The branch bot brings one pull request at a time up to date, and none while the checks of one that is up to date run ([0028](0028-bring-one-pull-request-at-a-time-up-to-date.md)): the next merge leaves every other one behind, and a round of its checks is thrown away. It took a pull request for one whose checks ended as soon as no required check that GitHub lists for its head ran any more. Two cases slipped through:

- **A gate behind other jobs.** GitHub lists the check of a job only once the jobs that it needs ended. `variants` and `downstream gate` need a matrix each: on #1441, every other required check had ended by 02:20, `downstream gate` was listed from 02:37 and `variants` from 02:58. A run of the bot in those 39 minutes found nothing in flight and brought the next pull request up to date, about 70 jobs for nothing. Of the last 90 runs of the bot that ended well in the blueprint, 6 did so: #1383, #1395, #1399 and #1419 merged on that very head minutes later, once `variants` was listed and passed, and #1392 and #1432 were brought up to date once more and ran their checks again before they merged.
- **The release pull request.** It takes no place in the line, as only the release bot builds its branch ([0175](0175-the-release-pull-request-is-rebuilt-once-before-it-merges.md)), so it was never the one in flight either. On 2026-12-21, the bot of homedarts-for-autodarts brought #938, #939 and #940 up to date while the checks of the release #943 ran on the current `main`. #938 merged first, at 06:26, and the release, whose checks had run since 06:01, was built anew at 06:48 and merged at 08:21.

## Options

1. **Leave it.** The line stays right in the end, at the price of a round of checks now and then, on the runners that every repository shares.
2. **Take a required check that is missing for one that runs.** One that never reports, as after its job got another name, would stop the line for good.
3. **Look at the workflow runs of the head while a required check is missing,** which tells a gate that is still to come from one that never comes.

For the release: count it as in flight once auto-merge is on for it, also while it is behind `main`, or only while its checks run on the current `main`. While it is behind, its rebuild may fail, and nothing would start the bot again.

## Decision

Option 3, and the release counts only while its checks run on the current `main`.

- **In flight** is a pull request that is up to date, none of whose required checks failed, and of which a required check runs, or one is missing while a workflow run of its head hasn't ended. The bot asks for those runs only when one is missing, so a pull request whose required checks all passed costs no request more.
- **A required check that never reported,** once every workflow run of the head ended, is named in the summary of the bot, with what a person can do, and the next pull request takes the place.
- **The release pull request** that is up to date, with auto-merge on and its checks running, is the one in flight as well: the bot brings no other one up to date until it merged or a required check of it failed, either of which starts the bot again. The bot still never updates its branch.
- **Two checks of one name,** such as the job `zizmor` of *Workflow security* and the check `zizmor` of code scanning, are two checks: of the runs of each, the latest decides, and of the two, the worse one, so that neither hides the failure of the other from a merge that the bot makes itself ([1400](1400-the-branch-bot-merges-what-renovate-merges-itself.md)).

## Consequences

The bot starts no round of checks that the next merge throws away in these two cases, and a release with auto-merge on merges after one round of its checks unless a merge lands before the rebuild is done. A pull request behind the release waits for that one round, which it would have run in vain otherwise. A run of a workflow of the head that waits for a person, such as at an environment that asks for a reviewer, holds the line while a required check is missing; no workflow of the blueprint for pull requests has such an environment.
