# What follows a public release has a run of its own

- Status: accepted, amends [0173](0173-only-a-run-that-published-a-release-starts-its-followers.md), [0159](0159-the-dependabot-alert-bot-runs-every-day.md), [1234](1234-an-issue-whose-every-fix-makes-no-release-closes-at-once.md) and [1456](1456-a-pass-after-a-push-waits-for-the-nightly-look.md), amended by [1485](1485-the-verification-starts-what-brings-a-release-on.md), with which the verification starts the Rollout and the delivery to the store itself, as nothing follows the end of its run
- Date: 2026-12-23

## Context

Every job waits for a runner before it starts, on a busy day of the free plan for a quarter of an hour, and takes a minute or two then. So a chain of small jobs costs the sum of its waits, and the jobs of *Release* are such a chain: the release pull request, the assets of the project, the release assets, the publication, the delivery where there is one, the verification and the bots after the release. The runs of a repository wait in one group, first in, first out ([0076](0076-a-push-to-main-cancels-the-checks-of-the-push-before.md)), so the next release waits for the last of these jobs.

From 22 December 2026, 10:00 UTC, to the same time a day later, nine repositories made 28 releases. A run of *Release* held the group for 64 minutes in the median, 36 hours together, and the release was public after 38 minutes. Of these:

- **The job *assets of the project* ran in all 28 for nothing.** It builds what `scripts/release-assets.sh` of a project makes, which none of these repositories has. A job can't ask for a file before it has its runner, so each release waited for a runner to learn that.
- **The verification and the bots after the release held the group** for 26 minutes in the median, though nothing in them concerns the next release.

The same day shows more jobs that start to find nothing to do:

- ***dependabot alerts*** ran after each of 146 merges. What it does depends on the `osv-scanner.toml` files, which few merges change, and on the advisories of the day, for which it runs daily.
- **The bot-health bot** would still start about 460 times a day under [1456](1456-a-pass-after-a-push-waits-for-the-nightly-look.md), 329 times for a run of *Findings* or *Update branches* that a newer one had replaced. (This record first counted 138 more, for passes of runs that the token of a job had started, such as each render of the screenshots. [1485](1485-the-verification-starts-what-brings-a-release-on.md) shows that the bot never started for those.)
- ***Unreleased fixes*** ran after 145 closed pull requests. 72 of them were a `feat`, `fix` or `perf`, which makes a release, and 48 more were pull requests of bots, which fix no issue.

What must not get weaker: each release is verified as before, before a bot acts on it, and no job gets a right that it didn't have.

## Options

For what follows a public release:

1. **Take the group from the workflow** and give it to the first jobs alone. GitHub knows no group for several jobs, and between two jobs with the same group another run gets in, which could take up the draft that the first one is building.
2. **Put the first jobs into a reusable workflow,** whose call can have the group. The certificate of a keyless signature names the reusable workflow, so every tag would be signed by another one than `release.yml`, which each blueprint bot, `verify-release.yml` and `SECURITY.md` demand.
3. **Verify in the job that publishes.** It saves one wait, but not where a job delivers the release, and the job that may write the contents would judge its own work.
4. **A run of its own for the verification,** which the job that publishes starts. The token of a job starts a workflow by two events alone: by hand, which takes the right to write the actions, and by `repository_dispatch`, which takes the right to write the contents.

For the jobs without work: look inside the job, as before, or let a job that has its runner anyway look for it.

## Decision

- **The verification and the bots after a release have a run of their own,** the workflow *Release verification*. The job *publish the release* sends the event `release-published` with the tag. It writes the contents already, so it gets no new right. Whoever else holds such a token could send the event as well: it runs the workflow of `main`, and no bot starts for a tag whose release doesn't verify. Once the verification passed, the last job of that run starts *Issue lifecycle* and *Screenshots*, with the same rights as before.
- **Where a job delivers the release** to PyPI, npm, GHCR, the Nextcloud App Store or by the major tag of an action, the verification asks for the release there. So the job *hand the delivered release over* starts it after the delivery, by hand, with the right to write the actions alone, one wait instead of two.
- **What followed the end of *Release* follows the verification,** as both ran only after a verified release before (by `workflow_run` at first, which never started them: [1485](1485-the-verification-starts-what-brings-a-release-on.md)): the Rollout of the blueprint and the delivery to the Chrome Web Store. The title of a run of *Release verification* names its release, by which the Rollout knows whether the latest release passed. No merge starts either of them any more: *Chrome Web Store* asked Google for the state of the item after every merge.
- **The release bot looks which jobs have work,** in the job that has its runner anyway: whether the commit of the release has `scripts/release-assets.sh`, and whether the push changed an `osv-scanner.toml`. The jobs *assets of the project* and *dependabot alerts* start only then. Where GitHub doesn't say, they start as before. Should the look miss the script, the job that attests finds no artifact and stops, as it goes by the files of the tag.
- **The bot-health bot leaves two more kinds of ends to the nightly look:** a pass of a run that a bot started by hand or that the event of a release started, and a cancelled run of *Findings* or *Update branches* after a push or after another workflow. A job that ran out of its time ends as cancelled as well; in these two, the run of their schedule, daily and every six hours, does the same work and ends the same way then, and that one still starts the bot.
- ***Unreleased fixes* reads the title and the branch of the merged pull request** from the event, and starts neither for a type that makes a release nor for a branch of the bots.

## Consequences

- **The next release waits for three jobs,** five where a job delivers, instead of six and seven. By the 28 releases, a run holds the group for 37 minutes instead of 64 in the median, and 22 hours a day instead of 36 together, and a release is public after 24 minutes instead of 38.
- **About 600 jobs a day fewer** in nine repositories on such a day: 329 of the bot-health bot, 140 *dependabot alerts*, 120 *Unreleased fixes* and 28 *assets of the project*.
- **A release whose verification fails shows as a failed run of *Release verification*,** no longer of *Release*, with its second try and its issue as before. A run of *Release* that passed says that the release is public and delivered.
- **A newer release may be out before the verification of this one.** The page of the App Store and the major tag of an action show the newer one then, so the verification asks for this one in the list of all releases, and leaves the major tag to that of the newer release.
- **When GitHub refuses the event three times,** the job that publishes fails, and its second try sends it again; the release stays public and is made public only once.
- An issue of the bot-health bot about *Screenshots*, *Issue lifecycle* or *Blueprint update* closes in the night, no longer with the next pass.
- An alert that Dependabot opens for a version whose acceptance came with an earlier merge closes with the next daily run, within a day.
- **The Rollout still holds one runner while it waits,** 80 minutes for each release by the last nine, and with one release a day ([0180](0180-the-blueprint-releases-at-most-once-a-day.md)) once a day. It can't hand over to a later run instead:
  - The end of a bot in another repository starts nothing here, unless that repository gets a token that may write to this one.
  - A schedule is the only clock without a runner, and GitHub starts it hours late, so the last of eight repositories would get a release after the next one is out.
  - An environment with a wait timer would need a second job for each repository, as a job enters one environment alone, which is `release` with the key of the app: eight more waits for a runner on a busy day, against one runner held.
