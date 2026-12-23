# The checks run once for a release and once for a merge

- Status: accepted, amends [0009](0009-run-a-check-only-where-it-can-change-a-result.md), [0100](0100-a-pull-request-runs-only-the-variants-whose-project-it-changes.md), [0175](0175-the-release-pull-request-is-rebuilt-once-before-it-merges.md) and [1336](1336-only-the-release-pull-request-builds-the-installers.md), amended by [1482](1482-a-release-merges-as-one-commit-of-the-bot.md), with which the release pull request is one commit of the bot when it merges
- Date: 2026-12-23

## Context

[Decision 1466](1466-a-runner-goes-to-what-can-still-change-a-merge.md) measured where the runners of ten repositories went from 9 to 22 December 2026. Three things remained that ran for nothing:

- **The release pull request.** Each merge that changes its notes builds it anew, and each time every check of it ran, for a head that the next merge replaced. From GitHub's list of runs: 669 runs of the CI on release pull requests in nine repositories, for 107 releases. In the blueprint, 159 for 23, in promptline 349 for 56, and there each round also builds and starts the installers of three systems. In these two, about 200 full rounds and 4,600 minutes of runners were for a head that never merged.
- **The CI of `main`.** `main` takes only a pull request that is up to date with it, so the squashed commit has the files that the checks passed minutes before. All 854 merges of the two weeks ran the CI once more, for about 5,000 minutes.
- **The updates in the Variants.** The leg *update* of a kind makes a repository from the latest release, updates it to the pull request and runs its checks. When the update gives the files of a new repository, the leg *variant* of the kind has just run the very same checks. The updates of the kinds had 1,853 jobs and 2,749 minutes.

What must not get weaker: nothing merges without its required checks, and nothing on `main` counts as checked that isn't.

## Options

For the release pull request:

1. **A draft until it merges.** A draft can't merge, but its checks have to know that they needn't run, and a job that its condition skips counts as passed: in the moment in which somebody marks it as ready, the skipped checks would let it merge.
2. **The token of the job for its commits,** which starts no workflow. release-please opens the pull request with the token of the release app, whose event starts every check, so each release would keep one round for nothing.
3. **The words in the message of its last commit at which GitHub starts no run.** GitHub [documents them](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/skip-workflow-runs) for the events `push` and `pull_request`, and that a pull request whose required checks were skipped so can't merge until a commit without them comes.

For the CI of `main`:

1. **Leave the push out of its triggers.** A push without a pull request would go unchecked, nothing would fill the caches that every pull request reads, and the reports would have no coverage of `main` to compare with.
2. **Compare the trees and skip the check when they are the same,** as homedarts does for its end-to-end tests.

For the updates: end the leg once its project equals the new one, which still takes a runner for each, or let the plan of the Variants try the updates.

## Decision

- **The checks of the release pull request run when it is about to merge.** `blueprint.py release checks` decides in each run of the release bot. They run in the run that merges it, once auto-merge is on for it, in a run that a person starts, or an app for a person with the input `wanted`, and in the daily run of a repository whose maintainer merges the releases, so that they find one that is ready, and the pager tells them. Otherwise its last commit ends with the words that start no run.
  - **Nothing merges it without them.** Only where the rules of `main` require a check that a run of `pull_request` reports do they wait. Everywhere else, and when GitHub doesn't say, they run at once.
  - **Turning auto-merge on starts them within minutes:** the branch bot starts the release bot, also for a pull request that is up to date, and an empty commit starts the checks where nothing else changed.
  - **The input `wanted` asks for the checks alone.** An app that may start workflows, such as the pager, can't turn auto-merge on without the right to write pull requests. A run with the input starts the checks and turns no auto-merge on, whoever started it, also where `RELEASE_MERGE` is `daily` or the release only updates dependencies: a run by hand without it merges such a release. So whoever holds the release back again after asking finds it held.
  - **It says why it has none:** the description says what starts them, and the commit status *checks of the release* on its head as well. Without it, the list of pull requests would show a green tick, as the check of the title passes.
  - **The commit of release-please never starts a check,** as the commit of the changelog follows it within seconds. The one text of that commit that the config of release-please sets, beside the title, is its sign-off, which holds the words. The title and the description must never hold them: they become the message of the squash commit, and no workflow would start for the merge, not even Release. A repository whose squash commits take the messages of the commits gets a warning.
- **A check that runs on `main` first asks whether its pull request passed the very same files.** `same-files.yml` answers with `blueprint.py same-files`, and only its yes leaves the check out. All of this has to hold:
  - The commit has one parent and comes from the merge of one pull request.
  - The tree of the commit is that of the last commit of the pull request, by its hash, and that commit contains the parent. So the merge that the check tested was that very commit. The pull request had no other base before, and no other one has the same last commit.
  - The newest run of the same workflow for that commit ran the check itself, and it passed, at most a week ago.
  - The last run on `main` that ended by itself passed. So a run without the check never hides a failure: the badge, the dashboard and the fix bot, which closes the pull request with the fixes of `main`, see a success only when the last check that ran on `main` passed, and every merge since passed in its pull request.
  - The commit changes no lock file, version of a language or workflow that a cache goes by. Those merges run in full and fill the caches.
- **What only `main` keeps comes along.** The coverage report and the report of Psalm's taint analysis of the pull request become those of `main`, so the reports and code scanning have their baseline as before. The accessibility digest, the website, CodeQL, zizmor, OSV-Scanner and Scorecard still run on `main`.
- **The weekly report and the dashboard take the time of the CI from pull requests,** where somebody waits for it.
- **The plan of the Variants updates each kind whose project the pull request changes,** as the leg does. An update that gives the project of the new repository to the byte, whose leg runs, gets no leg. Any difference, also in a file that belongs to the project, any conflict and any failure leaves it to its leg. The runs of the schedule and by hand still have every leg.
- **Every job has a time limit.** Each of the 860 jobs in the workflows of ten repositories had one already; a test now holds the blueprint and every kind of project to it.

## Consequences

- By the two weeks, about 4,600 minutes less for the release pull requests of the blueprint and promptline alone, about 3,200 less for the CI of `main`, where 247 of 879 commits changed a file that fills a cache and still run in full, and about 1,900 less for the updates of the Variants: some 160 of 2,270 hours. Tried on the last 46 merges of five repositories, the proof held for 42; the other four changed such a file. Tried on three commits of the blueprint, every update that the plan compares gave the project of the new repository.
- **A release merges one round of checks after somebody wants it,** where it could merge at once when it happened to be green. A release that breaks a check is found then, not hours before.
- **A maintainer who merges the releases sees a green one once a day,** not after every merge, and so does the pager. Auto-merge turned on is the way to have it now.
- The cache of mypy and that of PHP-CS-Fixer on `main` are up to a week old, or as old as the last change of a lock file. Both only start slower from an older one.
- The plan of the Variants takes one to two minutes longer, and every other leg starts that much later.
- Whoever changes what the leg *update* does before it runs the checks changes `variants.py` as well; a test compares the commands.
- **The look costs a merge a job of half a minute.** When it fails, the check runs.
