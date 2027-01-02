# Checks and the PR coach

What runs in every pull request and on `main`, how long it takes, and how a check that fails explains itself.

## Checks

`scripts/check.sh` runs on every change, the same on your machine and in the CI: the tests with full coverage, the types, the lint and the packaging, with the tools of the kind of project.

- **The tools** come first: where one that the kind needs is missing, the script stops at once and names the commands that set it up. It finds those of a Python project in `.venv` by itself, and without what only some checks need, such as Docker or ShellCheck, it leaves these to the CI.
- **The tests** run on every core in Python projects. On a Linux runner with at least 4 GB free, their temporary folders lie in memory, another filesystem than the checkout; `--basetemp` in the `addopts` of pytest in `pyproject.toml` names a folder on the disk instead.
- **The text files** take one pass of about a second for hundreds of files, also on Windows, and a conflict marker that a merge left fails it.
- **The Markdown** of every document follows the rules of markdownlint, with Node or Docker on your machine; the CI leaves it to the check *lint*.
- **The shell scripts** pass ShellCheck, which the CI never skips.
- **What is quick:** the CI keeps the packages of Composer and npm, krankerl and what mypy knows of the code in its cache, and installs the Python tools with uv in seconds. php-cs-fixer checks only the files that changed.
- **What fails for a moment** fails no run: every download of the workflows tries again, and a step that installs, builds or downloads ends after five minutes instead of holding a pull request.

### Records of decisions

A record of a decision takes the number of its pull request, or of the issue that the pull request fixes, which GitHub counts together, so two pull requests that each add a record never take the same number.

- **The index:** pull requests leave `docs/decisions/README.md` to the release, which writes the row of each new record and the status of each record in the commit that writes the changelog, so they merge without a conflict of Git as well, and a website built with MkDocs lists every record at any time.
- **The check:** the step *Records of decisions* of `scripts/check.sh` still fails when two records of `docs/decisions/` share a number, a file of the folder is no record, or the index lists a record twice, names a file that doesn't exist, names a record by another number or lists the records out of order; in the CI of a pull request, it also fails on a new record that carries neither number, and the log names the number to take.
- **The fix:** `blueprint.py decisions --fix` fixes what only the index gets wrong, such as the order of the rows, and the fix bot commits it; which record takes a new number stays for its author (decisions 0135 and 1033 of the [decisions](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)).

### Translations

A Home Assistant integration, a Nextcloud app and a Chrome extension check their translations in the step *Translations*: every language has the texts of its source and no other, and each text has words and the placeholders of the source, such as `{name}`, `%s`, `$NAME$` or `$1` ([decision 0153](../decisions/0153-the-blueprint-checks-the-catalogs-of-the-translations.md)).

- **Home Assistant:** `translations/*.json` have the texts of `strings.json`.
- **Nextcloud:** each catalog of `l10n/` has those of the others, a plural as many forms as its `pluralForm` names, and `l10n/<language>.js` the texts of its `.json`.
- **Chrome:** `_locales/*/messages.json` have those of the `default_locale`.
- **A key twice in one file,** as after a merge of two branches that both added a group of texts, fails as well, since JSON keeps only the last of the two.
- **The fix:** `blueprint.py translations --fix` fixes the order, the stale texts and the copies, and the fix bot commits it. A text that a language lacks waits for a person who writes it.

**How:** The tools of each kind of project, hash-pinned.

## Lint

Every linter runs in one job, *lint*, and the title with the changelog in another, *conventional title*; both report every finding at once.

- **The workflows** (actionlint), and the list of the allowed actions, which must let every action that a workflow runs start, also those that these run in turn.
- **The license of every file** (REUSE).
- **The Markdown of every document** (markdownlint).
- **The files of the blueprint,** with the tools and the rules with which the blueprint checks them before its release, so that a newer Ruff or Biome that Renovate brings fails on no file that the project can't change: its Python in `.github/` with Ruff ([decision 1402](../decisions/1402-the-code-of-the-blueprint-is-linted-with-the-ruff-of-the-blueprint.md)), and in a Node project its scripts and `tsconfig.json` with Biome ([decision 1420](../decisions/1420-the-biome-of-a-project-leaves-the-files-of-the-blueprint-to-the-biome-of-the-blueprint.md)).
- **Hints** at the spelling in English and German (cspell) and at the style of the English (Vale), in the changed documents. They fail nothing.
- **The sign-off of every commit** (DCO).
- **The title of every pull request** (Conventional Commits).
- **The changelog:** an entry for every change for users, a fragment in `changelog.d/` or a line under *Unreleased*, checked as the release takes it in.

**How:** `lint.yml`, `pull-request-title.yml`.

## Signed commits

Where the rules of `main` require signed commits, GitHub blocks the merge of a pull request with a commit whose signature it hasn't verified. The check *signed commits* fails for each such commit and names it by its short SHA and the reason that GitHub gives, such as `unsigned` or `unknown_key`, and the PR coach says how to sign it again. A merge of *Update branch* and a commit of a bot through the API are verified, and a repository without the rule passes. The check starts on every push, also from a fork whose other workflows wait for the approval of a maintainer, runs no code of the pull request and only reads. It stays out of the required checks, because GitHub's own rule blocks the merge already and a required check would change the settings of every repository for nothing (decision 0098 of the [decisions](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)).

**How:** `pull-request-title.yml`, `python3 .github/blueprint.py coach signatures`.

## Coverage

The coverage of the tests of a pull request against that of `main`, file by file, for its latest commit, in the report of the PR coach, and no comment for it when no file changes its coverage; the name of each file is plain code, so a report from a fork can't post Markdown, links or mentions with it.

**How:** `after-checks.yml`.

## Fast checks

A check runs only where it can change a result: a scanner in the pull requests that change what it reads, on `main` only what keeps a baseline or publishes, the rest every week, and in the release pull request no scanner at all; the newest Python and the newest Node check the `main` of a Python or a Node project three times a week, and the newest and the oldest PHP test that of a Nextcloud app.

**How:** The triggers and path filters of the workflows, `newest-python.yml`, `newest-node.yml`, `newest-php.yml`.

## When the checks run

A check runs only where it can change a result, because an account of GitHub runs about 20 jobs at once, and each job that can't fail keeps a pull request waiting for a runner:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-checks-run.dark.svg">
  <img src="../images/diagrams/when-the-checks-run.svg" alt="When the checks run: Every pull request runs the required checks, among them the fuzzing, which fuzzes only a change of the Python code, its targets or its tools, and zizmor, whose analysis the rules of main wait for, and the scanners of what it changes: OSV-Scanner for a lock file and the link check for a document. The release pull request, which changes only the changelog and the version, runs the required checks and zizmor without the scanners. After a merge, main runs only what keeps a baseline or publishes. Every week, main runs Lint and the CI, for what no commit changes, the scanners in full, the secret scan of the whole history and the SBOM. Three times a week, it checks the newest Python and Node, and the newest and the oldest PHP.">
</picture>

- **After a merge:** `main` takes a pull request only when it is up to date with it, so the merge gives `main` the files that the checks of the pull request passed. Lint and the CI also run on `main` each week, for what no commit changes, which [repairs itself](self-healing.md#pull-requests-fix-themselves). `main` runs only the tests, whose coverage the report of every pull request compares its own with, the analyses that code scanning compares with, and what publishes, such as the website and the release. Lint runs in the pull requests and each week on `main`, the secret scan and the fuzzing in the pull requests and every week, and the SBOM every week; every release has an SBOM of its own.
- **Few jobs, each with several checks:** each job of a push waits for a runner of its own, and the quick checks waited far longer than they worked ([decision 0027](../decisions/0027-few-jobs-that-each-run-several-checks.md)). So they share their jobs:
  - *lint* runs every linter, one after the other.
  - *conventional title* checks the title and the entry in the changelog, and the lines `Signed-off-by` and `Co-authored-by` of the commits, which the merge takes into its message: words in brackets such as *skip ci* there would start no workflow on `main` ([decision 1482](../decisions/1482-a-release-merges-as-one-commit-of-the-bot.md)).
  - *codeql* analyzes every language, each under the category of its alerts.
  - *home-assistant* runs HACS, hassfest and the integration on the oldest Home Assistant of its `hacs.json`.
  - *gitleaks* and *dependency-review* are the two jobs of the workflow *Quick checks*, so that a push starts one run of it and one run of the bots after the checks. They stay outside Lint, whose run for a newer commit cancels the one before: a late run for an older commit must never cancel a required check of the head ([decision 0178](../decisions/0178-the-secret-scan-and-the-dependency-review-share-one-workflow.md)).
- **Everything at once:** each step runs also when one before it failed, and the PR coach explains each check of a job that failed, with its own fix.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-jobs-of-a-pull-request.dark.svg">
  <img src="../images/diagrams/the-jobs-of-a-pull-request.svg" alt="The jobs of a pull request: Each job of a push waits for a runner of its own, and the account runs about 20 jobs at once. So the quick checks share their jobs: lint runs every linter, the title job checks the title and the entry in the changelog, codeql analyzes every language under the category of its alerts, and home-assistant runs HACS and hassfest. The secret scan and the dependency review are the two jobs of one workflow, Quick checks, with a run for each commit, outside Lint, whose runs for a pull request cancel each other. signed commits stands apart, outside the required checks, as GitHub's own rule blocks the merge already. Each step runs also when one before it failed, and the PR coach explains each check of a job that failed.">
</picture>

- **A merge repeats no check of its pull request.** `main` takes only a pull request that is up to date with it, so the merge brings exactly the files that the checks passed. After a push, the CI first asks GitHub whether that is so, by the hash of the tree, and then hands on the coverage report of the pull request instead of running again ([decision 1472](../decisions/1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md)). In any doubt it runs: for a push without a pull request, a check that was skipped or cancelled, a last run of `main` that failed, or a change of a lock file, whose run fills the caches of the next pull requests. The run of each week always checks everything.
- **The release pull request** changes only the changelog and the version, which can't change what a scanner finds. In the blueprint, the required check *variants* stands for the variants and updates of every kind of project: it passes when each passed, or when none had to run, as in the release pull request. Its checks [run once, before it merges](releases.md#the-checks-run-once-before-it-merges).
- **The newest Python** runs the checks of a Python project on `main` three times a week, and by hand with `gh workflow run newest-python.yml`, in a workflow of its own that keeps the CI of `main` green: the newest release, which `check-latest` fetches as soon as it is out, not the older Python that the runner keeps in its cache, and the summary of the run names it. A new Python breaks every pull request alike, and none waits for it, so a change that only the newest Python refuses shows a few days later ([decision 1458](../decisions/1458-a-merge-takes-no-runner-for-what-its-pull-request-showed.md)). A failure keeps an issue open, which names the Python that failed and which the next run closes once the checks pass again.
- **The newest Node** does the same for a Node package, in `newest-node.yml`: the CI checks the Node of `.nvmrc`, this workflow the newest release of Node, which the users of the package may already run within the range of `engines.node` in `package.json`.
- **The newest and the oldest PHP** test a Nextcloud app in `newest-php.yml`, three times a week on `main`, and by hand ([decision 1119](../decisions/1119-the-tests-of-a-nextcloud-app-run-on-the-newest-and-the-oldest-php.md)). The CI runs the tests on the PHP of the app's tools, `config.platform.php` of `composer.json`, and only parses the code with the oldest PHP of `appinfo/info.xml`.
  - *tests (newest PHP)* runs PHPUnit without coverage, with the tools of `composer.lock`, on the newest PHP that the pinned setup-php sets up as a final release, so never on a development build. Renovate moves it with the pin.
  - *tests (oldest PHP)* resolves the newest PHPUnit that runs on the oldest PHP, such as PHPUnit 11.5 for PHP 8.2, and runs the tests with it. An app whose oldest PHP is that of its tools skips its steps.
  - A failure of the tests keeps the issue *The tests fail with the newest or the oldest PHP* open, which the next run closes once both pass. A job that failed before its tests, as when Composer failed at both tries, opens none, and the bot-health bot runs it once more.
- **The runners** are named with their version, `ubuntu-24.04`, not `ubuntu-latest`: GitHub moves that label to a new image one job at a time over weeks, as to Ubuntu 26.04 from 19 October 2026, so that the runs of one workflow would land on either image at random, with another Python, ShellCheck and Docker, and fail like a flaky test. In the blueprint, the Next runner workflow runs the variants on the next runner every week, and a failure keeps an issue open; once they pass there, a release of the blueprint moves every job to it. A workflow of your own, which an update leaves alone, keeps the runner it names: with `ubuntu-latest`, it moves with GitHub's label.

## A project's own checks

GitHub's auto-merge, which the pull requests of Renovate and of the other bots that merge on their own use, waits for the required checks alone and ignores every other check. So a check of a workflow of the project itself, such as a visual check, holds such a pull request only when `required_checks` of `[branch]` in `.github/repository.project.toml` names it. Naming its workflow in the answer [`test_workflows`](../reference/questions.md#test_workflows) gives it the flaky-test bot and the fix bot, but doesn't make it required.

- **On every pull request:** a required check has to report on every pull request, or each pull request that it leaves out waits for it for ever. A workflow that runs only on some paths therefore needs one job that always runs and passes when nothing that it tests has changed, as the check `e2e` of homedarts-for-autodarts does for its end-to-end tests in Docker.
- **Only a report:** a check that only reports, whose failure shouldn't hold a merge, stays off the list.
- **An example:** [homedarts-for-autodarts#845](https://github.com/Dennis-Otto/homedarts-for-autodarts/pull/845) moved Home Assistant from 2026.11.3 to 2026.12.0 and merged by itself while the project's visual check failed, as that check isn't required: the screenshot tool couldn't find the setup menu of the new Home Assistant, and `main` kept that failure until a fix five days later.

**How:** `required_checks` of `[branch]` in `.github/repository.project.toml`, which the settings bot adds to the rules of `main`.

## The PR coach

A check that fails explains itself, to you and to everyone who sends a pull request, also from a fork: what it found, why that matters and how to fix it, with the commands to run. It does so in its summary, as its annotation and in one comment on the pull request that follows every push. `scripts/check.sh` explains the step that stopped it on your machine too.

**How:** `.github/checks.toml`, `.github/checks.project.toml`, `after-checks.yml`, `docs.yml`.

The same comment says what a pull request of a person makes: the next version and the entry of the changelog, the coverage, the website with the pages that it changes, and the parts that the workflows of the project add.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-pr-coach.dark.svg">
  <img src="../images/diagrams/the-pr-coach.svg" alt="The PR coach: A push to a pull request, also one from a fork, runs the checks. A check that fails explains itself in its summary and as its annotation, from the explanations of .github/checks.toml and .github/checks.project.toml. After the checks, the PR coach reads the check runs and their annotations from the API, without running any code of the pull request, and keeps one comment on the pull request up to date: a section for each check that failed, with the problem, why it matters, the fix and its commands. You push the fix, and once every check passes, the comment says so.">
</picture>

- **In the check:** a job that fails ends with a step that writes the explanation of its check into the summary and as an annotation, which the list of the checks shows. `scripts/check.sh` does the same for the step that stopped it, on your machine as well, and in the CI the files of the pull request show each finding of a tool at its line, which the comment lists as well: those of the text files, Ruff, ShellCheck, mypy, pytest and actionlint, of PHP CS Fixer, Psalm and PHPUnit, and of Biome, the TypeScript compiler and the tests of Node. `blueprint.py annotate` makes the annotations from what a tool writes, or from the report of JUnit of the tests, and passes the log on as it is (decision 0071).
- **One comment, also for a fork:** the runs of a pull request from a fork can't write to it, so the coach runs after the checks, in the repository itself. It keeps one comment with a section for each check that failed, the findings of its annotations and a link to its log, and a suggested title when the title is no Conventional Commit. Once every check passes, a comment that listed failures turns into a short all-clear. A pull request that auto-merge merges at the end of its last required check gets the last word in the same comment: that it is merged, and whether a check had failed.
- **No all-clear for a pull request that can't merge:** every run of the coach asks GitHub itself whether a rule of the base branch requires signed commits and which commits lack a verified signature. While one does, the comment says first that GitHub blocks the merge and explains the check *signed commits* with the commands that sign the commits again, also before that check has ended, and it says neither that every check passed nor what the merge would do to the next release.
- **No all-clear before the checks have run:** GitHub holds the workflows of a pull request from the fork of an outside contributor until a maintainer starts them with *Approve and run*, after each push anew. Until then none of their checks exists, so the coach also asks GitHub for the workflows that wait, and the comment names them, so that the contributor knows that nothing is left to do.
- **Safe with any pull request:** the coach reads the check runs and their annotations from the API and checks out only the explanations of the default branch; it runs no code of the pull request. Text that a pull request controls, such as a file name, a message or a title, appears only as code, cut to a short length, so it can't mention anybody, link anywhere or break the comment.
- **Every check explains itself:** the explanations are in `.github/checks.toml`, which the blueprint keeps current, and those of a project's own checks in `.github/checks.project.toml`, which belongs to the project and wins. The step *Explanations of the checks* of `scripts/check.sh` fails for a required check or a step without an explanation, in the blueprint and in every repository made from it, and `python3 .github/blueprint.py coach verify` lists them.
- **What the pull request makes:** on a pull request of a person, the same comment says, after the checks that failed ([decision 0030](../decisions/0030-one-report-on-each-pull-request.md)):
  - what the merge does to the next release, such as *makes the next release 0.13.0, a minor release after 0.12.0*, from the title and a `BREAKING CHANGE:` or `Release-As:` line of the description, or from the override of its author instead of both
  - the entry that it adds to the changelog, as the release takes it in
  - the coverage of its tests against that of `main`, file by file
  - when it changes the website, a link to the website that the check *docs* built, kept for a week as the artifact `website`, with the address of each page that it changes
- **When there is no comment:** a pull request whose checks pass gets one only when it has something of this to say, and one of a bot only for a check that failed.
- **The files of the blueprint:** the same comment names the files of the blueprint that a pull request of a person changes, with where the change belongs instead, because the next update that changes the same lines conflicts with it; [Dependencies and updates](updates.md#what-belongs-to-a-project) says more.
- **The parts of the project's workflows:** a workflow of the project, such as the visual tests of a card or the size of a module, adds a part of its own to the same comment instead of a comment of its own ([decision 0066](../decisions/0066-the-workflows-of-a-project-add-their-parts-to-the-one-report.md)).
  - It keeps the artifact `pr-report-<name>` with the file `report.md` for the head of the pull request.
  - `[report.<name>]` in `.github/checks.project.toml` of the default branch gives the part its title, a text and, in `replaces`, the marker of an old comment, which the coach then deletes.
  - The coach downloads an artifact of at most 256 kB, runs nothing of it and shows its Markdown only as code, at most 8,000 characters of it, with a link to the artifact.
  - A part whose first line is `<!-- quiet -->`, such as a size that stays as it was, brings no comment while the checks pass.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-report-of-a-pull-request.dark.svg">
  <img src="../images/diagrams/the-report-of-a-pull-request.svg" alt="The report of a pull request: A push to a pull request of a person runs the checks, which keep the coverage of the tests and the website that they built as artifacts, and the workflows of the project, which keep their parts as artifacts pr-report-name. After the checks, the PR coach reads the check runs, the title and description, the files, the coverage reports of the pull request and of main, the artifact website and the parts from the API, with the release-please files, mkdocs.yml and the parts that .github/checks.project.toml declares of main, and runs no code of the pull request. It keeps one comment: the checks that failed, the next version with the entry of the changelog, the coverage file by file, the website with the pages that change, and the parts of the workflows as code. A pull request whose checks pass gets it only when it has something of this to say.">
</picture>

The comment of the PR coach on a pull request of issue-assistant, while two checks were still running: what the merge does to the next release, the coverage of the tests against `main` with the file it added, and the pages of the website that it changes:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/github-pr-coach.dark.png">
  <img src="../images/github-pr-coach.png" alt="The comment of the PR coach on a pull request of issue-assistant: no check has failed so far; the pull request releases nothing by itself, as a change of the kind ci; the coverage of 4,702 lines at 100.00 % against 4,483 lines of main at 100.00 %, with images/pages.py new at 100.00 %; and the page docs/security.md of the website that it changes">
</picture>
