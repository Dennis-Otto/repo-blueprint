# The verification starts what brings a release on, and a look asks whether it ran

- Status: accepted, amends [1480](1480-what-follows-a-public-release-has-a-run-of-its-own.md) and [1456](1456-a-pass-after-a-push-waits-for-the-nightly-look.md)
- Date: 2026-12-23

## Context

Since [decision 1480](1480-what-follows-a-public-release-has-a-run-of-its-own.md), the verification of a release has a run of its own, which the job that publishes starts by the event `release-published`. The Rollout of the blueprint and the delivery to the Chrome Web Store followed the end of that run by `workflow_run`. The releases 1.36.0 and 1.37.0 were public and verified, and no Rollout ever started. No run failed, so nobody heard of it.

GitHub makes no event `workflow_run` for the end of a run that the token of a job started. Its documentation says that events of this token start no workflow, but for `workflow_dispatch` and `repository_dispatch`, and doesn't name the end of the runs that these two start. A day of nine repositories, from 22 December 2026, 10:00 UTC, shows it, with *Bot health*, which follows the end of 26 workflows:

| The run began by | Bot health had a run at its end | None |
| --- | --- | --- |
| a push, a schedule or another workflow, whoever caused it | 1,690 | 18 |
| `workflow_dispatch` of a person or of the release app | 14 | 0 |
| `workflow_dispatch` of the token of a job | 0 | 158 |

In 16 of the 158 cases, *Bot health* had a run in the same seconds, each after another run that ended then. *Unreleased fixes* followed each of the 9 runs of *Issue lifecycle* on its schedule, and none of the 27 that the token of a job had started. A run that such a token only runs again keeps its event.

So two things of 1480 were wrong. What followed the verification never started. And a verification that fails got neither its second try nor an issue before the nightly look, as the bot-health bot didn't hear of it.

## Options

1. **The token of the release app for the event,** whose runs end as every other. The job that publishes would need the environment `release` and its private key.
2. **The verification starts what comes next by hand,** in the job that starts *Issue lifecycle* and *Screenshots* already, with the right to write the actions that it has.
3. **Back into the run of Release.** The next release would wait for the verification again.

And for a chain that breaks without a failure: a check of each link, or a look at what has to be there in the end.

## Decision

Option 2, and the look.

- **The verification starts the Rollout with the tag that passed, and *Chrome Web Store* for the latest release,** each only where it belongs: in the blueprint, and where `PUBLISH_TO` is `chrome-web-store`. The job runs only after a release that the release workflow handed over, so the weekly verification and one by hand start nothing, as before. A prerelease goes no further. The Rollout brings the tag only while it is the latest release.
  - A start that GitHub refuses three times fails the job, before *Issue lifecycle* and *Screenshots* start, so that its second try starts all of it once.
- **A run that the token of a job started tells the bot-health bot of its failure itself.** The last job of *Release verification*, *Rollout* and *Chrome Web Store* starts *Bot health* with the run, only after a failure and only in such a run. The bot waits for its end and does what it does after every other: it runs the failed jobs once more, and opens the issue when they fail again.
- **The bot-health bot asks whether what follows the latest release ran:** two hours to three days after a release of the release bot, its verification has to have a run, and once that one passed, so has the Rollout or the delivery to the store. The first one that is missing gets the issue *What follows a release didn't start*, and the bot starts it, once. The issue closes when everything ran.
  - It asks what is there, not what a link reported, so it also finds a break that nobody has thought of.
  - It asks in the nightly look and after the scheduled runs of *Update branches* and *Issue assistant sync*, whose ends it looks at anyway: within about six hours, in the blueprint mostly sooner. No runner starts for it.
- **The run of *Release verification* has its own name again.** Its title was that of the release, by which the Rollout knew it. GitHub gives a run with a title that title as its name, by which the bot-health bot no longer knew the verification of a release that a person publishes.

## Consequences

- A release reaches the repositories and the store right after its verification.
- **The numbers of 1480 were too high by one part:** *Bot health* never started for the 138 passes a day of runs that the token of a job had started. So a busy day has about 600 jobs less than before it, not 750.
- A failed render of the screenshots, which such a token starts as well, still waits for the nightly look, as it always did.
