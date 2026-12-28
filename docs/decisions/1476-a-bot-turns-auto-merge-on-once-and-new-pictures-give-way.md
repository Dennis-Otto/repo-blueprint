# A bot turns auto-merge on once, and new pictures give way

- Status: accepted, amends [0028](0028-bring-one-pull-request-at-a-time-up-to-date.md) and [0037](0037-pictures-renew-themselves-by-their-pixels.md), amended by [1518](1518-the-release-goes-first-and-a-person-turns-auto-merge-off-for-good.md), with which a person has the last word over Renovate and Dependabot as well
- Date: 2026-12-23

## Context

The screenshot bot, the picture bot, the diagram bot, the sync bot of the issue assistant, the fix bot and the upstream bot each keep one pull request open, which merges itself. Two things went wrong on 22 and 23 December 2026, when ten repositories released again and again:

- **A bot overruled a person.** The maintainer turned the auto-merge of such a pull request off, to let another one or a release merge first. Each of these bots asked for auto-merge in every run, so the next new render, or the next hour in the case of the issue assistant, turned it on again. By the events of these pull requests, that happened 15 times in 7 of them within 16 hours.
- **Pictures pushed finished work back.** `main` takes only a pull request that is up to date with it. The bot builds the branch of new pictures on the current `main`, so they merged before a pull request or a release whose checks had run for a while. That one was behind then and ran all of them again. Nobody waits for a new picture.

## Options

For the auto-merge:

1. **A mark in the description** that the bot has turned it on, as the blueprint bot keeps one of its own. Every bot writes its description anew, and the mark says nothing of who turned it off.
2. **The events of the pull request.** GitHub keeps who turned auto-merge on and off, and why.

For the pictures:

1. **Nothing but the end of the line.** The branch bot decides which pull request it brings up to date, but one that its bot has just built is up to date already.
2. **A required check that waits.** It would hold up every pull request, or count as passed where it is skipped.
3. **No auto-merge while another pull request is about to merge.** The branch bot knows which one that is.

## Decision

- **A bot turns auto-merge on once.** `blueprint.py auto-merge` asks for the last event of the pull request that switched it, and turns it on where nobody has yet: for a new pull request, and for one that a failed run left behind.
  - **One that a person turned off stays off,** through every update, until a person turns it on. A new pull request starts anew.
  - **Where GitHub turned it off itself,** such as when a rule refused the merge, the bot turns it on with its next update, as before.
- **New pictures give way for a day.** The pull requests of `bot/screenshots` and `bot/pictures` stand at the end of the branch bot's line.
  - **While another pull request is in flight,** the release too, or the release bot builds the release anew, the branch bot turns the auto-merge of the pictures off where they are up to date and could overtake it.
  - **When their turn comes,** it turns auto-merge on again, as the event says that the app itself turned it off, and brings them up to date.
  - **After a day,** counted from the time when the pull request was opened, they take their place by that time, so a busy repository gets its pictures too.
  - **One whose auto-merge a person turned on** doesn't give way: that person wants it now.
- **A new render starts the branch bot.** The new head of a pull request whose auto-merge is on is no event for it. So nothing held the pictures back, and where `main` had moved on during the render, the line stood still until the next event, in paperless-sync for two hours.

The pull request of the diagram bot doesn't give way, as the check *diagrams* of another one can fail until it merges.

## Consequences

- The maintainer turns auto-merge off once, and it stays off. Whoever forgets it finds a pull request that waits, and the summary of the bot's run names the person who turned it off.
- In a busy hour, the pictures come later, by a day at most and the time until the next run of the branch bot. In a quiet one, they merge at once, as before.
- Each time that pictures give way costs two events on their pull request, off and on, and two short runs of the branch bot.
- GitHub names its own reasons for turning auto-merge off in no documentation. The list in `blueprint/auto_merge.py` comes from the events of public repositories; a reason that it lacks counts as a decision of the account that the event names.
