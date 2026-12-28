# The release goes first, and a person turns auto-merge off for good

- Status: accepted, amends [1400](1400-the-branch-bot-merges-what-renovate-merges-itself.md), [1444](1444-the-branch-bot-waits-for-a-gate-that-hasnt-reported-and-for-the-release.md) and [1476](1476-a-bot-turns-auto-merge-on-once-and-new-pictures-give-way.md)
- Date: 2026-12-28

## Context

The release 2.31.0 of Dennis-Otto/homedarts-for-autodarts took more than an hour longer than it had to on 28 December 2026 ([#1518](https://github.com/Dennis-Otto/repo-blueprint/issues/1518)). The maintainer had turned the auto-merge of seven updates of Renovate off at 04:43, so that nothing merged before it, and turned the one of the release #1180 on at 06:15. What the events and the logs show:

- **The branch bot sent an update ahead of the release.** The same run that started the release bot for #1180, at 06:28, brought #1162 up to date. The release counted as in flight only once it was built on the current `main` ([1444](1444-the-branch-bot-waits-for-a-gate-that-hasnt-reported-and-for-the-release.md)), so both ran their checks side by side, #1162 merged at 07:05, and the release was built once more.
- **Auto-merge that was off held nothing.** Renovate merged #1162 itself: it merges a green, current pull request of its own in its next run, whatever GitHub's auto-merge says. The branch bot would have done the same, as it takes such a pull request for one whose rule leaves the merge to Renovate ([1400](1400-the-branch-bot-merges-what-renovate-merges-itself.md)).
- **Renovate turned auto-merge on again,** on #1166 at 05:14 and at 07:06, with each new commit of its branch, in the same second as the push. Decision [1476](1476-a-bot-turns-auto-merge-on-once-and-new-pictures-give-way.md) bound only the bots of the blueprint. The workflow for Dependabot did the same with each new commit.
- **Red crosses that were none.** A run of *Update branches* for auto-merge that is turned on or off is a check of that pull request. The next run cancels it, and GitHub lists a cancelled check among the failed ones: on seven pull requests at once.

## Options

To keep Renovate from merging an update that waits:

1. **A schedule of its merges that never comes,** `automergeSchedule`. Renovate warns of a schedule without a next date in every run, each description would name an odd date, and Renovate still turns GitHub's auto-merge on.
2. **`automerge: false`,** and the bots of the blueprint turn auto-merge on. Every description would say that a person has to merge it.
3. **The label `stop-updating`,** at which Renovate leaves one pull request alone: it doesn't update it, turn its auto-merge on or merge it. A person sees it on the pull request.

For the release, 1444 weighed counting it from the moment when auto-merge is on, and declined: its rebuild may fail, and nothing would start the bot again.

## Decision

- **A person who turns auto-merge off has the last word,** whatever a bot switches afterwards, until a person turns it on again, also with an app of theirs such as the pager. `blueprint/auto_merge.py` looks for the last switch by a person among the events, not only at the last one.
  - **An update of Renovate** leaves the line of the branch bot, which merges it no more either, gives it the label `stop-updating` and turns its auto-merge off again where Renovate turned it on. Once a person turns it on, the bot takes the label off again.
  - **An update of Dependabot** keeps its auto-merge off through every new commit.
  - **A label that a person set** stays: the bot takes off only its own, and merges nothing in the place of Renovate that has it.
  - **The label itself** the bot makes where a repository lacks it: GitHub documents that a token with *Pull requests* alone creates a label, and says nothing about one that a pull request gets before it exists. A migration adds it to the `.github/labels.toml` of an existing repository ([decision 0111](0111-a-release-moves-a-file-of-the-project-through-a-check-that-fixes-itself.md)).
- **The release goes first from the moment when its auto-merge is on,** also while the release bot builds it or starts its checks, and until GitHub has merged it once they passed.
  - **No other pull request is brought up to date** meanwhile, but for the fix of a vulnerability while the release is still being built.
  - **An update of Renovate that is up to date** could overtake it, so it gives way as new pictures do: auto-merge off, and the label. It goes on once the release merged or closed, or its auto-merge is off: first its auto-merge comes on again, then the label goes, so that a run that stops in between leaves a mark for the next one. The bot finds it by its label, whatever its description says by then.
  - **One that fixes a vulnerability** doesn't give way, nor one whose auto-merge a person turned on after that of the release: the later word counts. An earlier one doesn't, or whoever ends a hold would let that update overtake every release to come. An update behind `main` that a person turned on later waits in line all the same.
  - **For three hours,** counted from when auto-merge was turned on for the release, and until the next run of the bot after them, which answers what 1444 feared. Then the release holds up nothing any more but new pictures, not even while its checks still run; turning its auto-merge off and on again gives it three more hours.
  - **Not while it waits for a person:** a release holds up nothing when a required check of it failed, was cancelled or never reported, when it has a conversation to resolve, or when it waits for a review, past which the bot never merges it ([0157](0157-the-reviews-of-main-bind-people-and-the-branch-bot-merges-the-bots-past-them.md)). Nothing would start the bot again then, so everything would wait for the three hours and the next run after them.
- **A check that passes starts no run of the bot for an update with the label.** Each check of one that gave way did, as Renovate seemed to merge it itself: 27 times within two hours, each run in the place of the one before it.
- **A run for auto-merge only starts the bot,** in a run of its own that is no check of the pull request, so nothing cancels it. The run that a newer one replaces shows only on the page *Actions*.

## Consequences

- A release with auto-merge on merges after one rebuild and one round of its checks, unless the fix of a vulnerability or the pull request of a person that was about to merge comes first.
- What 1400 says of a pull request whose rule has `platformAutomerge: false` still holds where nobody ever turned its auto-merge on: to hold one, close it or turn off `automerge` in its rule. Where a person turned it off, that is enough now.
- An update that a person holds gets no new version. The box in its description still brings one, and the branch bot turns its auto-merge off again after it.
- When a release is stuck, the updates go on with the first run of the branch bot after the three hours, so up to six hours later on a quiet day: the next merge, the next check that fails, or its schedule, every six hours.
- Renovate can build a branch for a new version on the current `main` while the checks of the release run. Where its auto-merge was on before, no event tells the branch bot, so it can still overtake a release whose checks take longer than its own.
- The branch bot asks for the events of each open update of Renovate, one more call of the API for each in every run.
- Auto-merge that is turned on or off reaches the bot after two waits for a runner instead of one, that of the job that starts it and its own, each seven minutes in the median of a busy day and up to 24. The bot can't do its work in the first run: without a concurrency group, two of them would bring two pull requests up to date at once, and with one, GitHub cancels whichever waits, which is the red cross again.
- An update that another app turned on although its rule doesn't merge it, and that conflicts with `main` while it gives way, gets no auto-merge back: Renovate builds it anew, and turns on only what its rule merges.
- An update of Dependabot, which comes once a month, doesn't give way to the release once its checks run.
