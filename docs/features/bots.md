# Bots, their cost and the dashboard

The bots of issues and pull requests, what starts them and what they cost, and the dashboard of every repository.

## Issues

A first analysis of every new issue by an AI that only reads, labels, duplicates, reminders, and closing with the release that ships the fix. With the AI, the README of a new repository shows the badge *issues: triaged by issue assistant*, which links the website of the issue assistant, as its README offers it.

**How:** The [issue assistant](https://github.com/Dennis-Otto/issue-assistant).

## Welcome

A person's first pull request gets a comment with what helps it along: a title that is a Conventional Commit, the sign-off and the signature of every commit and `scripts/check.sh`; new issues get the analysis of the issue assistant instead.

**How:** `welcome.yml`.

## Area labels

Every pull request gets the labels of the areas whose files it changes, by the paths in `.github/labeler.yml`, which belongs to the project.

**How:** `area-labels.yml`.

## The bots of pull requests from forks

GitHub starts a workflow on `pull_request_target` as `main` has it, with a token that may write, also for a pull request of a fork and before a maintainer has approved its runs; a workflow on `pull_request` gets a token that only reads for a fork's pull request, and waits for that approval. So six workflows start on `pull_request_target`: the title check with its label and the job *signed commits*, the area labels, the welcome, the branch bot, the auto-merge of Dependabot's updates and the issue lifecycle. None of them checks out or runs anything of the pull request. Every other check starts on `pull_request`, and the bots after the checks, such as the fix bot and the PR coach, on `workflow_run`.

From 2 December 2026, GitHub blocks `pull_request_target` in every public repository, unless an Actions event policy allows it. The settings bot keeps the policy *Allow pull_request_target* in every repository, which lets exactly these six start on it ([settings as code](settings.md)), so a pull request of a fork goes on as before: its title check, its labels and the welcome come at once, its other checks after the approval of a maintainer, and the fix bot suggests its fixes. Without the policy, these workflows would no longer start, the required check *conventional title* among them, and no pull request could merge; until the settings bot has applied it, `python3 .github/blueprint.py settings apply` of an administrator does (decision 0138).

**How:** `pull_request_target` of `[actions]` in `.github/repository.toml`.

## Branches

The branch bot keeps the pull requests that wait for auto-merge in a line, Renovate's too, and brings one at a time up to date with `main`, right after a merge and when auto-merge is turned on, so that each merges once its checks pass and no check runs for a pull request that can't merge next.

**How:** `update-branches.yml`, `blueprint.py next-branch`.

## Pull requests that wait for auto-merge

`main` takes a pull request only when it is up to date with it, so only one of the pull requests that wait for auto-merge can merge next, and each merge leaves the others behind again. Bringing all of them up to date after every merge ran every check of each of them for the one that merged: about n²/2 runs of the checks for n pull requests, which kept the runners of the account busy and made every pull request wait longer. The branch bot keeps them in a line instead, as Kodiak and Bulldozer do, in the order in which their auto-merge was turned on, with Renovate's fix of a vulnerability at the front, and brings only the first one up to date that can merge:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-line-of-the-branch-bot.dark.svg">
  <img src="../images/diagrams/the-line-of-the-branch-bot.svg" alt="The line of the branch bot: A merge into main, auto-merge turned on or off, or a required check of a pull request that fails starts the branch bot. It takes the pull requests that wait for auto-merge in the order in which it was turned on. One that conflicts with main leaves the line. Renovate builds a branch of its own anew. A branch of a bot that builds it anew, such as bot/screenshots, gets the label merge-conflict, and the branch bot starts that bot, which builds it anew from main, with no comment, since nobody has to act. Any other gets the label merge-conflict and one comment, and waits for a person to merge main into it. One from a fork stays out of the line while its author allows no edits by maintainers, a commit of it has no verified signature, or its runs wait for a person; the bot approves them only for a head that it made itself on top of commits that a person approved. While the checks of one that is up to date run, the others wait in line. Otherwise one whose required check failed waits for a fix, and the bot brings the first other one that is behind up to date, as the release app. Its checks run, and once they pass it merges, which starts the bot again for the next one.">
</picture>

- **One at a time:** while the checks of the pull request at the front run, the bot brings no other one up to date. Its merge starts the next run of the bot, which brings the next one up to date, so they merge one after the other without a person. Each pull request had to run its checks again after the merge before it anyway, so the line delays a merge only when the pull request before it fails, by one run of the checks.
- **A check that hasn't reported yet:** GitHub lists the check of a job only once the jobs before it ended, such as the gate behind a matrix. While a required check is missing, the bot looks at whether a workflow of the pull request still runs, and takes it as running.
- **At once:** these start the bot, so a pull request that is behind and first in the line is brought up to date within about a minute:
  - a merge into `main`
  - auto-merge turned on or off
  - a required check that fails, a failed test only once it fails again, since the bots after the checks run it once more
  - a check that passed for a pull request that Renovate merges itself
  - the bot itself, after it updated a fork's branch or approved its runs, since a run that GitHub holds starts no event
  - the schedule, every six hours, only as a safety net
- **A merge that started nothing:** in each of its runs, the bot also looks whether the last merge into `main` had a run of *Release*. When GitHub has none for it ten minutes later, the bot starts it, so that a release that merged is published all the same ([decision 1482](../decisions/1482-a-release-merges-as-one-commit-of-the-bot.md)).
- **A failed check leaves its place:** a pull request whose required check failed waits for a fix, and the next one moves up. So does one whose checks ended but that something else holds up, such as a conversation to resolve or a required check that never reported, which the summary names. One that waits for a review or has a conversation to resolve, where the rules of `main` want them resolved, isn't brought up to date either. A check that isn't required holds up nothing. After a fix, the pull request takes its place again.
- **Conflicts:** a pull request that conflicts with `main` gets the label `merge-conflict` and one comment, and the next one moves up. Renovate builds a branch of its own anew, and for one of the screenshot bot, the picture bot or the sync bot of the issue assistant the branch bot starts that bot, with the label and no comment ([decision 0118](../decisions/0118-a-bot-whose-pull-request-conflicts-builds-it-anew-at-once.md)).
- **What GitHub refuses** is a warning about that pull request, and the bot goes on with the next one; the run then fails, so that the bot-health bot hears of it. Auto-merge turned on or off only starts the bot in a run of its own, so that a run that the next one replaces is no failed check of that pull request. An error of GitHub itself, a 5xx or no answer after three more tries, is a notice, and the line stays as it is ([decision 0136](../decisions/0136-an-outage-of-github-starts-no-bot-failure.md)).
- **The release pull request** takes no place in the line, and the bot never updates its branch, which only the release bot builds, on `main`.
  - It goes first from the moment when you turn its auto-merge on: the bot brings no other pull request up to date, as a merge before the release would have it built anew ([decision 1518](../decisions/1518-the-release-goes-first-and-a-person-turns-auto-merge-off-for-good.md)). The fix of a vulnerability still comes in between while the release is being built.
  - An update of Renovate that is up to date and could overtake it waits as well: the bot turns its auto-merge off and gives it the label `stop-updating`, at which Renovate leaves it alone, and takes both back afterwards. An update that is up to date and whose auto-merge you turn on after that of the release doesn't wait, and can merge before it; one behind `main` waits in line.
  - The others go on with the next run of the bot once the release merged or closed, once it waits for a person, or once its auto-merge has been on for three hours. It waits for a person when a required check of it failed, was cancelled or never reported, or when it has a review to get or a conversation to resolve. The next run of the bot comes with the next merge or the next check that fails, or on the schedule, every six hours. To give a release three more hours, turn its auto-merge off and on again.
  - When auto-merge is turned on for it, the bot starts the release bot, which rebuilds it where it is behind `main` ([decision 0175](../decisions/0175-the-release-pull-request-is-rebuilt-once-before-it-merges.md)) and starts its checks, which waited for that ([decision 1472](../decisions/1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md)).
- **New pictures give way** ([decision 1476](../decisions/1476-a-bot-turns-auto-merge-on-once-and-new-pictures-give-way.md)): nobody waits for the pull request of the screenshot bot, but its merge would send every other one through its checks once more. So it stands at the end of the line for a day.
  - While the checks of another pull request or of the release run, the bot turns the auto-merge of the pictures off, so that they don't overtake it, and on again when their turn comes.
  - After a day, they take their place by the time when the pull request was opened.
  - Pictures whose auto-merge you turned on yourself don't give way.
- **Auto-merge that you turn off stays off:** a bot turns it on once for the pull request that it keeps, such as that of the screenshots, the diagrams or the issue assistant. After you turned it off, the bot still brings its updates, but only you turn it on again. The next pull request of the bot starts anew.
  - The same goes for an update of Dependabot and one of Renovate ([decision 1518](../decisions/1518-the-release-goes-first-and-a-person-turns-auto-merge-off-for-good.md)). Renovate would turn it on again with the next version, and would merge a green one itself, so the bot gives the update the label `stop-updating`, and takes it off once you turn auto-merge on again.
  - An update that waits for you gets no new version meanwhile, unless you tick the box in its description.
  - A label `stop-updating` that you set yourself stays until you take it off, and the bot merges no update that has it in the place of Renovate.

### What Renovate merges itself

A rule of Renovate with `platformAutomerge: false`, such as one for an image whose test is no required check, leaves GitHub's auto-merge off, and Renovate merges the pull request itself once every check of its head is green. It did so only when one of its runs found the pull request up to date as well, and every merge of another one left it behind again, so it waited for days.

The branch bot takes such a pull request into its line too, by the time when it was opened. When it is first, the bot brings it up to date like any other and merges it as the release app, once all of this holds ([decision 1400](../decisions/1400-the-branch-bot-merges-what-renovate-merges-itself.md)):

- Every check of its head passed, also those that no rule requires, and no workflow of its head still runs. A check that failed leaves its place to the next one.
- No run of it kept fixes that a bot commits onto its branch, such as new fixtures of the contract tests.
- Every commit of it is a signed commit of the bots, as Renovate merges no branch that someone else changed.

The same holds for a pull request of Renovate whose auto-merge GitHub turned off itself, when a rule of `main` refused its merge.

### Pull requests from forks

A pull request from a fork takes its place in the line once its author allows edits by maintainers; without that, the bot can't update its branch, and the summary of the run says so. One with a commit without a verified signature, where the rules of `main` require one, waits outside the line until it is signed.

- **Its runs wait for an approval:** GitHub holds the runs of each new head of a fork until a person approves them. Such a head leaves its place to the next one, and the bot doesn't update it again before that, which would only start its runs anew.
- **A push during an update** is safe, since the update names the head that it expects.
- **A changed workflow:** GitHub lets no app write a workflow into the branch of a fork. When `main` changed a workflow since the branch left it, the bot says so in one comment, once for each head, and a maintainer brings it up to date with the button *Update branch* or `gh pr update-branch <number>`.
- **What the bot approves itself:** only the runs of a head that it made on top of commits that a person approved, in a pull request that changes nothing in `.github/` or anything else that decides what a workflow runs. Nothing new from the fork runs then, and the summary names each run. Anything unclear leaves the approval to a person, as [the decision](../decisions/0099-the-branch-bot-takes-forks-into-its-line-and-approves-only-its-own-heads.md) lays out.

### Workflows and the summary

- **Across changes of workflows:** bringing a pull request up to date merges `main` into its branch, and once `main` changed a workflow since, GitHub takes that merge only from a token that may change workflows. The bot's token of the release app may, as Renovate's does, so such a pull request, such as one of Renovate that updates the actions, comes up to date like any other instead of with a warning in every run.
- **The summary of every run** shows the line: which pull request the bot brought up to date or runs its checks, and why each other one waits. `blueprint.py next-branch` holds the logic, and the workflow checks out only `main` for it, also when auto-merge is turned on.

## Overrides of npm

An override in `package.json` raises a package that a dependency asks for in a version with a vulnerability, such as minimatch below ESLint. Once an update of that dependency asks for the fixed version itself, the override is needless, and Renovate's pull request removes it in the same commit: after every update of npm, Renovate runs `python3 .github/blueprint.py npm-overrides --fix` in its checkout ([decision 1112](../decisions/1112-renovate-removes-an-override-of-npm-that-an-update-made-needless.md)).

For each override of every `package.json` that git keeps with a `package-lock.json` beside it, the command takes the entry out and lets npm write the lock file anew, with `--package-lock-only --ignore-scripts`, so that no code of a package runs. It keeps the removal only when both of these hold, and otherwise puts both files back byte for byte:

- Every copy of the package stays at or above the lowest version that the override allowed, or sat below it at the same path and in the same version with the override as well.
- npm brings no version that the lock file didn't have, since only Renovate's own call of npm keeps to versions a week old.

What it leaves alone or puts right on the way:

- **An override that caps a package,** with `<`, `<=` or a range such as `1.2.3 - 1.4.0`, stays without asking npm, as it holds back a version that no lock file of today shows.
- **A file that it can't write back,** such as a `package.json` with a key twice, it names, and goes on with the others. It names a note `//` beside `overrides` that may speak of the override, and leaves it.
- **A `package.json` that shouldn't change:** on an update that only moves the lock file, npm also saves the new version into `package.json`. The command puts such a file back to what Git keeps, by the list of the updates that Renovate hands it.
- **A lock file whose root differs from its `package.json`** in `dependencies`, `devDependencies`, `optionalDependencies` or `peerDependencies` is written anew, and kept only when it brings no version that the update's lock file lacked. Otherwise the command fails with a message, and so does the update.

Without `--fix`, the command only names the overrides that npm no longer needs and the lock files whose root differs. When the weekly refresh of the lock files makes an override needless, the check of its age lets the `package.json` pass that only loses it ([decision 1297](../decisions/1297-a-refresh-that-takes-out-a-needless-override-of-npm-passes-the-check-of-its-age.md)). Renovate commits every `package.json` and `package-lock.json` that git shows as new or changed, so a folder that a package manager fills, such as the `vendor/` of a `composer.json`, belongs in `.gitignore`.

Renovate moves an override itself only when a new version leaves its range, such as a major one, and replaces the range; a version inside it comes with the weekly refresh of the lock files, a week old. An update of the lock file alone would call `npm install <name>@<version>`, which npm refuses for a package that an override names (`EOVERRIDE`).

**How:** the rule for npm in `.github/renovate-blueprint.json5`, `blueprint.py npm-overrides`.

## Runs of replaced commits

A run of a check only tells about its commit. Once a newer push replaced that commit, or its pull request merged or closed, nobody reads the answer, yet the run still waits for a runner of the account, which all the repositories of an owner share, 20 at once on GitHub Free. The concurrency of most checks cancels the run for the same pull request. The quick checks must not cancel each other, since a late run for an older commit would cancel the run for the head, and no check cancels a run when its pull request merges. The bot for replaced commits takes care of those:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-runs-of-a-replaced-commit.dark.svg">
  <img src="../images/diagrams/the-runs-of-a-replaced-commit.svg" alt="The runs of a replaced commit: A new commit on a pull request starts the job signed commits, and a merge or an update of a branch starts the branch bot, both of which run anyway. Each takes the runs that wait or run, then the heads of the open pull requests. The head of an open pull request, a run of main, a release, a workflow that is no check, a second attempt and a run younger than 20 seconds stay. A second list of GitHub looks at the commit of each other run, and when it agrees, the bot cancels the run, which gives its runner back. After the checks, no job starts for it, as the event names the heads of the open pull requests.">
</picture>

- **What stays:** the head of any open pull request, also of a fork with a branch of the same name; a run of `main`, a schedule and a release; a workflow that isn't one of the checks in `after-checks.yml`, such as one that does something when a pull request closes; a run that someone started again, since they want its answer; and a run younger than 20 seconds, whose head a list of GitHub may not know yet.
- **When in doubt, nothing goes:** a list that GitHub refuses cancels nothing, and a second list, for the commit, has to agree right before the cancel. A run that stays only costs a runner, and the next look takes it.
- **No runner of its own:** the bot is a step of *signed commits*, which runs on every push anyway, and a part of the branch bot, which runs on every merge. It adds a few seconds to them, where a job of its own would have added 467 jobs on a busy day. It fails neither of them: what GitHub refuses is an annotation.
- **Nothing starts for a cancelled run:** every run that ends starts *After the checks*, whose flaky-test bot, bot for cancelled checks and PR coach would each take a runner to find that the commit is no longer the head. The event names the heads of the open pull requests and of `main`, so they skip without a runner, also after a run that ended by itself. A run from a fork names none, and its jobs ask GitHub.
- **What it saves:** on 1 November 2026, 547 runs across seven repositories ran on after their commit went; the bot would have cancelled 520 of them, about 740 jobs and 900 minutes of runners, as [the decision](../decisions/0108-the-runs-of-a-replaced-commit-give-their-runner-back.md) lays out.
- **See it yourself:** `python3 .github/blueprint.py stale-runs --dry-run` says what the bot would cancel right now, and the summary of each run of the job says what it did.

**How:** `pull-request-title.yml`, `after-checks.yml`, `blueprint.py stale-runs`.

## Clean-up

Every week, the branches that `main` holds and the caches of closed pull requests go; a branch with work of its own stays and is listed after a month, and one that an open pull request comes from or merges into stays as well, such as a branch for the fixes of an older version. A branch without a commit of its own goes only once `main` has moved past it a day ago or earlier, so one that somebody has just made from `main`, such as with *Create a branch* on an issue, stays, however old the last commit of `main` is. Any name that Git allows works, one with a `#` or a `%` too, and a branch that GitHub refuses is a warning: the bot goes on with the next one and looks at it again the next week.

**How:** `cleanup.yml`.

## The entry on bestpractices.dev

bestpractices.dev proposes the answers of `.bestpractices.json` only for the questions that its entry leaves open: *Save (and continue) 🤖* never replaces an answer that the entry gives, so an answer that an update of the file changes, such as the link to a workflow that moved, never reaches the entry by itself. When release 1.22.0 joined two workflows into *Quick checks*, the entries of all eight repositories went on linking `secret-scan.yml`, which was gone.

- **Once a week:** a job of the weekly run of *Links* reads the public entry of the project, whose number the badge in the README gives, once and without a login, and compares each answer of the file with it, also each link of the entry into the repository with the files of the checkout. A repository without the badge asks nothing.
- **One issue:** *The entry on bestpractices.dev differs from the answers of the repository* lists each answer that differs or links a file that is gone, with the text to enter, and closes once the entry gives every answer. A site that doesn't answer leaves it as it is.
- **A few clicks:** for each level, the issue gives a link of its edit page that proposes the answers of the file and forces exactly those that the entry answers otherwise (`overrides=`), split into parts below 8,000 characters, the longest address that the site takes. Open each while signed in, check the highlighted fields and save.
- **The words of each kind:** the file answers in the words of each kind of project what its files make true, such as the certificate that signs the package of a Nextcloud app, hassfest and HACS for a Home Assistant integration, the commit hash that pins a GitHub Action and the signature of the Chrome Web Store, so that the links take nothing from an entry that holds for every repository of its kind.
- **The answers of the repository alone:** what only one repository can say, such as its end-to-end tests or its security review, goes into `.github/bestpractices.project.toml`, a file of the project that no update touches, never into `.bestpractices.json`. A table for each criterion, named as in `.bestpractices.json`, gives only the justification of a criterion that the file answers, which then replaces the file's, and the status and the justification of any other. The bot compares the entry with both files and marks the answers of the project file in its issue. *Save (and continue) 🤖* reads only `.bestpractices.json`, so such an answer reaches the entry through the links of the issue, which force it back over an edit on the site: change it in the file, not on bestpractices.dev.
- **Checked before it goes public:** the step *Answers for bestpractices.dev* of `scripts/check.sh`, `blueprint.py best-practices --verify`, fails without the network on a criterion that the site doesn't know, a status where `.bestpractices.json` gives one, a criterion of its own without both, a status other than Met, Unmet or N/A, an N/A that the criterion doesn't allow, Met without the link that it needs, a link that doesn't use https, a link to a file or a heading that the checkout doesn't have, a justification too long for one link and a copy of the words of `.bestpractices.json`. `--verify --fix` removes a status Met and a copy, which the fix bot commits; it can't notice words that no longer hold ([decision 1088](../decisions/1088-a-repository-keeps-its-own-answers-of-bestpractices-dev-in-a-file-of-the-project.md)).
- **The license:** the entry's `license` is the one answer that neither file gives and that the bot compares: with the `SPDX-License-Identifier` of the annotation of every file, `path = "**"`, in `REUSE.toml`, whatever its case. When it differs, the issue gives it a line of its own that names `REUSE.toml`, and the link of passing proposes it and forces it with `overrides=license`. Without that annotation, the license isn't compared.
- **Read only:** the bot never writes the entry and needs no secret; the other answers that neither file gives stay as the site has them and are never compared ([decision 1046](../decisions/1046-a-bot-notices-a-stale-entry-on-bestpractices-dev.md)).

**How:** `links.yml`, `blueprint.py best-practices`, `.github/bestpractices.project.toml`.

## What the bots cost

Every bot starts from an event, such as a merge into `main`, a pull request or the end of a check. A merge that auto-merge does with the token of a workflow starts no workflow, so Renovate, Dependabot's updates of the dev container, the release bot and the branch bot merge as the release app, and every merge into `main` is a push that starts the release bot and the branch bot at once:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-starts-the-bots.dark.svg">
  <img src="../images/diagrams/what-starts-the-bots.svg" alt="What starts the bots: Renovate, the updates of Dependabot, the release bot and the branch bot merge as the release app, and a person as themselves, since a merge with the token of a workflow would start no workflow. So every merge into main is a push, which starts the release bot and the branch bot at once; they keep the release pull request current and bring the next pull request up to date. Only an event that GitHub lost waits for the schedules, a few runs a day, which GitHub runs as it can, often hours late, and every night the bot-health bot starts a workflow whose schedule GitHub missed.">
</picture>

- **Schedules are only a safety net:** GitHub runs them as it can, often hours late and sometimes not at all. From 7 to 12 October 2026, it ran the hourly schedule of the release bot of the blueprint 21 times instead of about 117, and none of 279 scheduled runs of that bot made a release. From 8 to 21 December, it ran the Renovate of the blueprint 35 times of the 168 that were due.
- **So few of them:** the release bot looks once a day on its schedule and the branch bot every six hours, and the bot-health bot starts a workflow whose schedule GitHub missed. No schedule starts on the full hour, when GitHub has the most to start, and no comment of a workflow promises a time ([decision 0033](../decisions/0033-schedules-are-only-a-safety-net.md)).
- **Runs a week:** the schedules of a project start 72 to 84 runs a week, ten to twelve a day, where they started about 540 before. A test keeps every kind of project at twelve a day at most. In a repository of another owner than the blueprint's, Renovate comes on top, as its own workflow or, with none of these runs, as the Mend Renovate app.

| Workflow | Schedule, in UTC | Runs a week |
| --- | --- | --- |
| Update branches | every six hours | 28, before 336 |
| Release | every day, between 02:00 and 03:00 | 7, before 168 |
| Bot health, Findings, Issue lifecycle | every day | 21 |
| Property tests, in Python and Home Assistant projects | every day | 7 |
| Chrome Web Store, in a Chrome extension | every day | 7 |
| The newest Python, Node or PHP | three times a week | 3 |
| The scanners, the clean-up, the settings, the blueprint bot and the other weekly runs | once a week each | 16 to 18 |
| Together | | 72 to 84, before about 540 |
| Renovate, with `renovate_runner` as `self` | every two hours | 84 more |

- **Times of their own:** the repositories of an owner share the runners of the account, 20 at once on GitHub Free. With the times of the blueprint in each, the weekly jobs of all of them arrived together: on 24 October 2026 the mutation tests of five repositories started within seven minutes, and the pull requests of every repository waited up to 41 minutes for a runner.
- **A slot for each:** Each repository has a slot of its own: the blueprint 0, each repository of [the registry](https://github.com/Dennis-Otto/repo-blueprint/blob/main/.github/fleet.toml) its place in the Rollout, and any other one a slot from the hash of its name.
- **Moved by its slot:** the template moves each weekly schedule of the blueprint's workflows by as many days, and every schedule by 8 minutes for each, within its hour. So the heavy weekly jobs of two repositories whose slots lie within a week of each other never run in the same hour of a day: CodeQL, the SBOM, the mutation tests, the links, OSV-Scanner and the Scorecard. Each job keeps its hour, so that the scanners still finish before the daily sweep of the findings.
- **From slot 7 on, the days repeat:** the seventh repository of the registry, repo-pager, has the days of the blueprint 56 minutes later, and the eighth, promptline, those of dennis-otto.github.io 3 minutes earlier. Neither runs mutation tests.
- **Runners:** The weekly run of the mutation tests takes two runners at once, a pull request four. The templates of the issue assistant keep their times, which change in the issue assistant (decision 0083).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-schedules-of-a-repository-run.dark.svg">
  <img src="../images/diagrams/when-the-schedules-of-a-repository-run.svg" alt="When the schedules of a repository run: The blueprint has slot 0, a repository of the registry its place in the Rollout, any other repository a slot from the hash of its owner and name. Each weekly schedule moves by as many days, every schedule by 8 minutes for each within its hour, so the heavy weekly jobs of two repositories in slots 0 to 6 never share an hour of a day.">
</picture>

- **The blueprint:** its own schedules come to 424 runs a week, with the hourly look of the sync bot of the issue assistant (168), Renovate for every repository (84) and the dashboard (84), which cost nothing in a public repository.
- **Private repositories:** a private repository on GitHub Free has 2,000 minutes of Actions a month, and GitHub rounds every job up to a whole minute.
  - The schedules of a project and the runs that they start come to about 20 runs a day, about 600 a month. Each run of a scheduled bot on `main` starts a short run of the bot-health bot after it; a run after a push or another workflow and a bot of events only after a failure ([decision 1456](../decisions/1456-a-pass-after-a-push-waits-for-the-nightly-look.md), [decision 0176](../decisions/0176-the-bots-of-events-start-the-bot-health-bot-after-a-failure.md)).
  - Renovate as a workflow of the repository is due twelve times a day, one to two minutes each time, with its run of the bot-health bot: up to about 1,000 minutes a month if GitHub started them all. The Mend Renovate app, the answer `mend`, uses none.
  - Each run of Issue lifecycle that passed starts one short job of Unreleased fixes, which closes the fixed issues whose fix makes no release ([decision 1234](../decisions/1234-an-issue-whose-every-fix-makes-no-release-closes-at-once.md)).
  - The checks of the pull requests cost more than all of these; decisions [0009](../decisions/0009-run-a-check-only-where-it-can-change-a-result.md) and [0027](../decisions/0027-few-jobs-that-each-run-several-checks.md) keep their jobs few.

## Dashboard

![The dashboard: a table with every public repository of the owner, its kind, the release of the blueprint it is on, its release, its next release, its pull requests and the state of its CI, CodeQL, release, verification, website, settings, findings, links, mutation tests and Renovate with its Scorecard, and a second table with the health of each one: coverage, mutants caught, releases in 90 days, the first answer by a person, the time of the CI and the delay of the scheduled runs](../images/dashboard.png)

[The dashboard](https://dennis-otto.github.io/repo-blueprint/dashboard/) shows every public repository of the owner at a glance:

- **The blueprint:** the release of the blueprint it is on, and the pull request of the blueprint bot that updates it in the colour of its checks.
- **Releases:** its latest release and the pull request of the next one.
- **Pull requests:** its open pull requests and those in conflict.
- **Workflows:** the last run on `main` of its main workflows, the Docs workflow, which builds the website and, outside the blueprint, publishes it, the mutation tests and, in the blueprint, Renovate among them, where a run that GitHub skipped doesn't count and the verification is the newer of its weekly run and its job in the run that made the latest release.
- **Scorecard:** its OpenSSF Scorecard.
- **Health:** a second table shows, each with an arrow when it moved since a week ago:
  - the line coverage and the share of mutants that the tests catch, or ✘ with the run where none is known and the last run failed
  - over 90 days, the stable releases and the median time to the first answer by a person, not a bot, to an issue of someone else
  - the median time of the CI
  - over 7 days, the median delay with which GitHub started the scheduled runs, only for schedules whose times are 12 hours apart or more: GitHub drops most runs of a more frequent one, so a run can't be matched to its time
- **Built and published:** The Dashboard workflow builds it with `dashboard.py` every two hours and after a change of the changelog, and publishes it on GitHub Pages, under the website of the blueprint, which is this documentation. When the history of the published dashboard can't be read, the run fails, and the website keeps its page and its trends instead of a history of one day; a report of a repository that can't be read leaves out that one value. It shows only what is public anyway, no finding of code scanning and no alert of Dependabot.

**The dashboard leads back to the website:** its first line links to the home page of the website and to this section, which explains its columns, and the name of each repository stays in view while a table scrolls sideways on a phone. Its head gives search engines and the preview of a shared link a description, its title and the picture above, names its address as the canonical one, and takes the icon of the website; the Dashboard workflow adds `dashboard/` to the `sitemap.xml` of the website, with `dashboard.py --sitemap site/sitemap.xml`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-the-dashboard-reaches-its-readers.dark.svg">
  <img src="../images/diagrams/how-the-dashboard-reaches-its-readers.svg" alt="How the dashboard reaches its readers: Every two hours, after a change of the changelog and on demand, the Dashboard workflow runs dashboard.py, which reads what GitHub shows of every public repository of the owner: its releases, pull requests, runs and reports, and its Scorecard, and once a week asks GitHub's code search for the public repositories of other owners made with the blueprint. It writes the page and beside it the same data as repos.json, the health of each day as history.json, the 30 newest releases as the Atom feed releases.atom and the repositories of other owners as made-with.json. GitHub Pages publishes them at addresses that stay, and a job after the publication asks for each file. People read the page, the owner's website reads repos.json, and feed readers follow releases.atom.">
</picture>

**The data of the dashboard stays at its addresses,** for the owner's website, which shows the version and the numbers of each project from it, for feed readers and for scripts of your own, also when the page changes. GitHub Pages serves them from the website of the blueprint, without a token and without a limit of GitHub's API:

- [`dashboard/`](https://dennis-otto.github.io/repo-blueprint/dashboard/), or `dashboard/index.html`: the page.
- [`dashboard/repos.json`](https://dennis-otto.github.io/repo-blueprint/dashboard/repos.json): what the page shows, as JSON. A value that isn't known, or isn't there, is `null`.
  - At the top: its `schema`, now `1`, which a change that takes a field away or changes its meaning raises; when it was `generated`; the `owner`; the latest release of the `blueprint`; and `repos`, the repositories by name.
  - Each repository: its `name`, its full name `repo` (owner/name), `url`, `description`, `homepage` and `stars`, its `kind`, and the release of the `blueprint` it is on.
  - Its open `update` of the blueprint bot: the `target`, `number`, `url` and the `state` of its checks.
  - Its `release`, the day it was `released` and its `release_url`, its `next_release` and the `next_url` of its release pull request, its `pulls` and `conflicts`.
  - The file of its CI workflow, `ci`, and the last `runs` of its workflows by the names of the columns, each with its `state`, `url` and when it `started`; its `scorecard`.
  - Its `health`: the `coverage` and `mutation` score in percent, the number of `releases` in the last 90 days, the median `answer_hours` until a first answer to an issue of someone else, the median `ci_minutes` of its CI and the median `schedule_minutes` by which GitHub started its scheduled runs late.
- [`dashboard/history.json`](https://dennis-otto.github.io/repo-blueprint/dashboard/history.json): the `health` of each repository for each of the last 120 days, which the arrows of the page compare with.
- [`dashboard/releases.atom`](https://dennis-otto.github.io/repo-blueprint/dashboard/releases.atom): the 30 newest releases across all repositories, without prereleases, as an Atom feed, each with the first 500 characters of its notes; the page names it in its head, so a feed reader finds it from the address of the page.
- [`dashboard/made-with.json`](https://dennis-otto.github.io/repo-blueprint/dashboard/made-with.json): the list *Also made with the blueprint*: its `schema`, now `1`; when it was `generated`; when the code search that found it ran, `searched`; the topic `opt_out` that keeps a repository off it; and in `repos`, by name, each repository with its `name`, its full name `repo` (owner/name), `url`, `kind` and the release of the `blueprint` it is on, `null` where it isn't known.

After every deployment, the job *ask the published website*, which holds no token, asks for each of the five and fails when one is missing or holds something else.

**Also made with the blueprint:** the dashboard lists the public repositories of other owners that are made with the blueprint as well, each with its kind and the release of the blueprint it is on.

- **Found by a search:** The first run after seven days asks GitHub's code search for the `.copier-answers.yml` at the root of a repository that names the blueprint, and keeps a repository only where its answers say that it comes from the blueprint, by `gh:`, HTTPS or SSH, and GitHub shows it as public, no fork and not archived.
- **Checked at every run:** Every run in between checks each repository on the list again, so one that takes the topic `repo-blueprint-unlisted`, goes private or is archived leaves the list within two hours, and its new name shows after a rename.
- **Rate limits:** The job's own token searches all of GitHub without a permission for it; after a search or two in a minute, GitHub answers it with 429 and the seconds to wait, and the request waits that long, up to 90 seconds, before it tries once more. When GitHub refuses the search all the same, the run checks the previous list instead, and the next run searches again.
- **Judged one by one:** Each repository is judged on its own: one that GitHub won't tell about leaves the list until a search finds it again, and only a rate limit keeps its old entry; the page says so, and the run warns. A list of the published dashboard that can't be read fails the run, as its history does, so that a failed search can't publish an empty list. The list holds at most 100 repositories, one page of the search ([decision 0121](../decisions/0121-the-dashboard-lists-other-owners-repositories-with-an-opt-out-topic.md)).

Every Monday, the Weekly report workflow posts in the [discussions](https://github.com/Dennis-Otto/repo-blueprint/discussions) what the public repositories of the owner released, merged and fixed in the last calendar week in UTC, from Monday 00:00 to the next Monday 00:00, with the totals of GitHub's search: their releases, merged pull requests and the updates among them, opened and closed issues, failed runs on `main` and the median time of their CI (`weekly.py`). Whatever hour GitHub starts the run at, and whether bot health or a person starts it again later in the week, the week stays the same: two reports in a row meet exactly, with no hour counted twice and none left out, and a second run finds the week's report among the discussions of General and posts nothing. Like the dashboard, it reports only what is public.
