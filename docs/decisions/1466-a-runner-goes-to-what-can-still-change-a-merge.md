# A runner goes to what can still change a merge

- Status: accepted, amends [0028](0028-bring-one-pull-request-at-a-time-up-to-date.md), [0112](0112-the-fix-bot-leaves-a-commit-to-the-run-that-ends-last.md), [1043](1043-after-the-checks-dismisses-the-accepted-alerts-of-a-pull-request.md), [1336](1336-only-the-release-pull-request-builds-the-installers.md), [1398](1398-the-bot-health-bot-asks-for-a-new-build-of-a-refresh-that-only-its-age-held.md) and [1410](1410-downstream-is-a-required-check.md)
- Date: 2026-12-22

## Context

The free plan runs about 20 jobs at once for all repositories of an account. On 22 December 2026, about 180 runs waited for a runner, and a round of the checks of a pull request of the blueprint took two and a half hours, most of it in the queue: a leg of the Variants started 30 minutes after its run in the median of two weeks, and then took a minute and a half.

The runs from 9 to 22 December 2026 in ten repositories, read from the API, show where the runners went: 93,000 runs with about 106,000 jobs and 2,270 hours of runners, the second week of promptline from a sample. Of these, the following changed no merge:

- **Updates of Renovate that it built anew.** `rebaseWhen` was `behind-base-branch`, so each run of Renovate built every open update anew that was behind `main`, and every check of it ran again. Only the first of the line of the branch bot can merge next, and the branch bot brings it up to date in its turn ([0028](0028-bring-one-pull-request-at-a-time-up-to-date.md)). In the blueprint, 39 updates merged after 134 rounds of the checks and 158 hours of runners, 42 % of what all its pull requests took; 95 of these rounds were on a head that never merged. In all repositories, Renovate pushed 132 times over a branch of its own.
- **Three updates a week for one thing.** The actions, the images and the uv of the workflows each came in a pull request of their own, and so did the two sets of tools for the documents. Each changes the project of every kind, so each ran every leg of the Variants and the update of every repository, twice. Renovate itself, which has several versions a day and no date that Renovate could wait for, opened up to three on one Monday.
- **A gate that waits for a runner to say that its run was cancelled.** `variants`, `downstream gate` and `installers` ran under `always()`. In a run that a newer push cancelled, the gate still waited for its runner, only to fail. The run of the new commit is in the same group of the workflow, so it couldn't start before: 138 times in the blueprint, 5 minutes in the median and up to 32, 17 hours together, and 174 times in promptline, 15 hours. Each of these gates showed as a failure of a commit that nobody looks at any more.
- **Bots that start to find nothing.** After each check of a pull request, the PR coach, the fix bot and, after a scan, the dismissal of the accepted alerts each took a runner for about 20 seconds. The fix bot had about 6,800 jobs and the dismissal 4,300, nearly all without a fix or an alert.

The line of the pull requests, which looked like the largest cost, is not: see below.

## Options

1. **More runners.** The Pro plan has 40 at once, and self-hosted ones run the code of a pull request on a machine of the owner. Neither takes away what runs for nothing.
2. **Fewer checks.** It loses what they find.
3. **Keep every check, and take the runner from what can't change a merge:** a branch built anew that isn't next, a gate of a cancelled run, a bot without work.

## Decision

Option 3.

- **Renovate builds a branch anew when it conflicts or its versions change** (`rebaseWhen: "conflicted"`), and leaves the rest to the branch bot, which knows Renovate's commits as its own ([0104](0104-renovate-takes-the-commits-of-the-release-app-for-its-own.md)). The branch bot leaves out an update whose required check failed, so nothing would try one again whose cause a merge into `main` took away. The nightly look of the bot-health bot does: it ticks the box for a rebase of an update of Renovate once every check of its head ended, one failed, the head is at least 20 hours old and `main` has moved on, and never while a pull request with its fix is open ([1409](1409-the-ai-engine-fixes-a-renovate-update-that-fails-in-the-code.md)). This takes a refresh of the lock files in as well that failed for more than its age, which [1398](1398-the-bot-health-bot-asks-for-a-new-build-of-a-refresh-that-only-its-age-held.md) left alone: a merge of `main` into its branch can leave a lock file that no longer agrees with its manifest.
- **The blueprint takes what its workflows run in one update a week:** the actions, the images and the uv as *the tools of the workflows*, what `pins.py` writes a checksum for as *the downloads of the workflows*, and the tools of the prose and of the accessibility check as *the tools of the documents*. Renovate runs the tasks of the first update of a branch alone, so a group holds only updates that need the same ones. A major version, the new digest of an image, Playwright and markdownlint-cli2 keep pull requests of their own. Renovate itself comes only in the first half of the Monday. The other repositories, whose round takes 10 to 30 minutes of runners, keep their groups.
- **A gate runs under `!cancelled()`.** It still runs, and fails, when a job that it needs failed or ran out of its time. In a cancelled run, GitHub ends it at once as cancelled, not as skipped: so ended each of the 80 jobs *diagrams* and 85 *mutation issue* with this condition in the cancelled runs of the two weeks, and none as skipped. A required check that was cancelled is no pass, so the merge stays blocked as before. A test keeps `always()` out of every job of a workflow whose runs a newer push cancels.
- **One look for the bots after the checks.** The PR coach runs after each end anyway. `blueprint.py coach look` asks whether a failed check of the head kept a fix and whether an alert of the pull request is open, and the jobs of the fix bot and of the dismissal need the coach and start only then. Which run ended no longer matters: when a newer end takes the place of a coach that still waits for a runner, that newer one sees every fix. An answer that the look can't give is left out, and the job looks itself, as before. After a scan whose coach was replaced, the dismissal runs as before too, since the newer end may be one of the title, after which the reusable workflow dismisses nothing.

### The line of the pull requests

`main` takes only a pull request that is up to date, so each of n waiting pull requests runs its checks once more in its turn. A merge queue of GitHub would check several together, but exists only for organizations. Measured on the merges of the two weeks, a line that takes up to five pull requests at once, each of which had passed on its own an hour before, would have saved 36 of the 94 rounds after an update by the branch bot in the blueprint, 23 of 139 in promptline and 43 of 138 in the others: about 4 % of all minutes, and 250 hours of waiting, two and a half for each pull request that would have ridden along. So it is a gain for whoever waits, more than for the runners. The ways to do it:

1. **Merge what is green, check the sum once.** The trees in between reach `main` unchecked. Ruled out.
2. **Let a merge go on when the new `main` and the pull request touch different projects.** The tree that lands was never checked either, and nearly every merge of the blueprint changes the tool that every project gets. Ruled out.
3. **One pull request of all, squashed.** Works within the rules of today, and was done by hand for fourteen pull requests on the day of this record. `main` gets one commit for n changes, which can't be reverted alone, the pull requests close without a merge, and every bot that acts on a merge misses them.
4. **A train that lands by a fast-forward.** The branch bot lays the pull requests of the line onto a branch, one commit for each, with its title and number, made through the API and so signed by GitHub. One pull request of that branch runs the required checks on its last commit. Once they pass, the bot points the branch of each pull request to its commit, with the token of the job, which starts no check, and moves `main` forward to the last one without force. GitHub then marks each pull request as merged, as its head is on `main`. GitHub itself refuses the move for a commit without its required checks, without a signature or that isn't on top of `main`, so no fault of the bot can bring an unchecked tree there.

The fourth is the one to build, but not in this step. It needs the rule *pull request* in a ruleset of its own that the release app may pass, and three things that the documentation of GitHub says and no run of ours has shown: that the rule of the required checks takes a push of a commit that passed them, that a bypass for one ruleset leaves the others in force, and that every pull request of the train ends as merged. A public repository made for the trial can show them in an hour; until then the line stays as it is. A train of which a check fails would go back to the line of today, one after the other.

## Consequences

- **Fewer rounds, at the same checks:** by the numbers of these two weeks, about 40 rounds of Renovate a fortnight less in the blueprint that nobody merged, and about 25 less through the groups, some 80 hours of runners of 616. In all repositories, about 160 hours of 2,270 and 8,000 jobs of 106,000.
- **A new push starts its checks at once,** where the Variants waited for the runner of a gate whose commit was gone.
- **An update in a group of the blueprint waits for the others of its group:** one that fails holds them back until the bot of the fixes, a commit or a rule that takes it out helps. A group that fails names fewer suspects than three updates alone, but still lists each.
- **An update that failed on an older `main` comes back once a day,** no longer with each run of Renovate. Ticking its box asks at once.
- **A fix and a dismissal come after the coach,** one wait for a runner later than before, in the few rounds that have one.
- The release pull request is the next to look at: in two weeks, it took about 200 rounds in the blueprint and promptline that a newer merge replaced.
