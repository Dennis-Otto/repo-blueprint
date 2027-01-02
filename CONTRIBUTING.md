# Contributing

Contributions are welcome through issues and pull requests.
Small tasks for new or casual contributors carry the label `good first issue`, which [the page Contribute](https://github.com/Dennis-Otto/repo-blueprint/contribute) lists, and those that need a hand the label `help wanted`.
Participation follows [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and project decision-making is described in [GOVERNANCE.md](GOVERNANCE.md).
Use [SUPPORT.md](SUPPORT.md) to choose the correct public support channel and [SECURITY.md](SECURITY.md) for private vulnerability reports.

All changes reach the protected `main` branch through pull requests that pass every required check.
Coding agents find these rules in short in [AGENTS.md](AGENTS.md), with what a change of the template reaches; a change of a rule here changes it there as well.

## Requirements for changes

- Changes need tests, and the checks of `scripts/check.sh` pass.
- Every commit carries a [Developer Certificate of Origin](https://developercertificate.org/) sign-off, `Signed-off-by: Your Name <you@example.com>`, which `git commit -s` adds. A bot's own commits in its own pull request, such as an update of a dependency, of the blueprint or a release, need none, since a bot can't sign the certificate; the check *DCO* lets only those through, and reads no merge commit, which only brings the base branch in.
- Every commit also has a signature that GitHub verifies, as the rules of `main` require; without one, GitHub blocks the merge, and the check *signed commits* and the PR coach name the commit and how to sign it again. `git commit -S` signs, while `git commit -s` only adds the sign-off, so a commit needs both. To sign every commit with an SSH key, run `git config gpg.format ssh`, `git config user.signingkey ~/.ssh/id_ed25519.pub` and `git config commit.gpgsign true`. The same key goes on your account on GitHub as a *signing key*, and the email of the commit must be verified on your account, as [GitHub's guide](https://docs.github.com/en/authentication/managing-commit-signature-verification) explains.
- Keep *Allow edits by maintainers* on for a pull request from a fork. Without it the branch bot can't bring the pull request up to date, and a person has to; a maintainer does so too when `main` changed a workflow, which GitHub lets no app write into a fork, and the bot says so on the pull request.
- Name the issue that a pull request fixes with `Fixes #123` in its description. The issue stays open until a release ships the fix and then closes with a link to the release, also after a `docs`, `ci` or `chore` change, which reaches the repositories made from the blueprint only with a release.

## Tests

New functionality comes with tests in the automated test suite, in the same pull request, and so does every change of behavior. A bug fix comes with a test that fails without the fix, so that the bug can't return unnoticed. `scripts/check.sh` fails when a line or a branch of the code runs in no test. A pull request without the tests it needs is not merged.

`scripts/check.sh` runs the tests on every logical core with pytest-xdist, in at most eight processes unless `PYTEST_XDIST_AUTO_NUM_WORKERS` sets another number, so each test stands on its own, without the state or the order of another one.

- **Shared folders:** A folder that many tests read and that takes long to make, such as the project of each kind that the tests of the template render, is made once for the whole run with `once` of `tests/shared.py`, and a test that changes such a folder works on a copy of it. `render()` of `tests/test_template/` compiles each template of Jinja once in each process, so that a project of a test takes a third of a second to render, as [decision 0070](docs/decisions/0070-the-tests-run-on-every-logical-core-at-most-eight.md) describes.
- **Python versions:** The check *check (python)* runs on the Python of `.python-version`, 3.14, on which coverage measures with `sys.monitoring`, while the tool stays on the code of Python 3.12: mypy and Ruff check against it, and the check on Windows runs the tests on it, as [decision 0102](docs/decisions/0102-the-blueprint-checks-itself-on-python-3-14-and-its-tests-compile-once.md) describes.
- **Files loaded by their path:** A test that loads a file of the blueprint by its path, such as `.github/mkdocs_blueprint.py`, names it as its module of `source_pkgs` in `pyproject.toml`, here `mkdocs_blueprint`. Coverage decides by the name of the module whether it measures a file, the first time that a process runs it, and keeps that: under another name, the file goes unmeasured in each process where that test comes first, and a line that only a later test there runs is missed, depending on the order of the tests. `tests/test_shared.py` fails on such a name.
- **Speed and hangs:** In the CI on Linux, the temporary folders of the tests live in memory when at least 4 GB are free there. A Python that a test starts keeps its bytecode in one folder for the whole run, and a test reads YAML with `load_yaml()` of `tests/shared.py`, which takes the parser of libyaml. pytest-timeout fails a test that hangs after five minutes.
- **Git:** No test sees the variables that point Git at a repository, such as `GIT_DIR`, which Git sets for the hook before a push in a worktree and an agent sets for a worktree in a container: `tests/conftest.py` takes them away, so that `git init` and the commits of a test's own repository can't land in the blueprint's, and git in the blueprint's own checkout gets them back from `git_environment` of `tests/shared.py`.

A change of the template comes with a test in `tests/test_template/` that renders it, and the Variants workflow runs the checks of every kind of project with its real tools, for a new repository and for one that the update brings from the latest release.

- **Nextcloud locks:** The update keeps the `composer.lock` of a Nextcloud app as that release locked it, and updates the packages that an advisory names since then, as Renovate does in a repository, so that an advisory doesn't fail the pull request that fixes the blueprint's lock.
- **Only the legs it changes:** A pull request runs only the legs whose project it changes: the job *variants plan* renders the project of each leg from the pull request and from the `main` it merges into, and its summary names each leg that doesn't run and why, as [decision 0100](docs/decisions/0100-a-pull-request-runs-only-the-variants-whose-project-it-changes.md) describes. It also updates each of these projects from the latest release: an update that gives the project of the new repository to the byte has no leg, as the leg of the new repository checks that project ([decision 1472](docs/decisions/1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md)). Every leg runs when it changes what every leg runs with, `.github/workflows/variants.yml`, `requirements-dev.txt`, `.python-version`, `copier.yml`, `variants.py` or `downstream.py`, when a project fails to render, every week and in the Next runner workflow; `python3 variants.py --base origin/main` shows the plan for your commits on your machine.
- **Pictures:** Its legs *pictures* run the starter `scripts/screenshots.sh` of a new Home Assistant integration, Nextcloud app and generic repository with Docker, in a pull request that changes what the pictures depend on, such as an update of an image or of Playwright, as the job *variants plan* finds, and every week.
- **Real repositories:** the Variants workflow updates one with the answers of each repository that takes the blueprint as well, the files of `tests/answers/`. The Downstream workflow updates those repositories themselves, cloned read-only, as their blueprint bots will after the release, as [the next section](#the-update-of-the-real-repositories) says.
- **Files of a project:** A change that the files of a project must follow, which an update never touches, says in the changelog how an existing project makes it.

A bot in the `run:` of a step of a workflow, such as the clean-up bot that deletes branches or the release bot that merges a release, runs in its tests as GitHub runs it: `run_step()` of `tests/workflow_steps.py` takes its script from the parsed workflow and runs it in bash, Git Bash on Windows, with the variables of the step and a fake gh, `tests/fake_gh.py`, which answers each call as the test plans it, fails a call that the test didn't plan and writes every call down.

- **Every step that changes GitHub:** A step that deletes, starts, merges, publishes or comments needs such a test: the census in `tests/test_workflow_steps.py` finds each one and fails until a test runs it, as [decision 0040](docs/decisions/0040-every-step-of-a-bot-that-changes-github-runs-in-a-test.md) describes.
- **jq:** A test that gives gh the JSON of the API, for a step whose filter of `--jq` decides what the bot touches, needs jq, which the runners of GitHub have; without it, the test is skipped. On Windows, a step runs the jq of the machine with `--binary`, so that it ends its lines with LF, as jq does on the runners of GitHub, and not with the CRLF of `jq.exe`, whose CR `read` and `mapfile` of bash keep.
- **unzip:** A test of a step that reads a zip with `unzip`, such as the step of the Chrome Web Store that lists what a version asks for, needs unzip, which the runners of GitHub on Linux have; without it, the test is skipped by the marker `WITH_UNZIP` of `tests/test_template/`. Git for Windows no longer ships unzip since 2.56.1(2), so on Windows the test runs only where unzip is installed separately, such as with MSYS2.
- **One fake gh, the parsed workflow:** `tests/fake_gh.py` is the only fake gh of the tests: a test of a step never writes a gh of its own. A test reads the jobs of a workflow, their permissions and the conditions of jobs and steps from the parsed workflow, with `parse()`, `job_in()`, `step_in()` and `condition_of()` of `tests/workflow_steps.py`, never from a slice of its text, which can hold a line of another job or of a comment. A guard in `tests/test_workflow_steps.py` fails, with the file and the line, on a test that slices the text of a workflow or writes a gh of its own.
- **It fails as gh fails:** A planned error of the API, such as `gh: Not Found (HTTP 404)`, comes with the body of GitHub's answer on stdout, also through `--jq`, as gh prints it: `x="$(gh api … || true)"` holds JSON then, so a step takes an answer only from a call that worked, and a guard in `tests/test_workflow_steps.py` fails on one that doesn't. `page=502` plans the page of a gateway, whose status gh doesn't name with `--jq`, and a long list of `json` comes in the pages of the API. `tests/test_fake_gh.py` sends the same calls to the fake gh and to the real one, with a small server in place of GitHub, and lets the real one read every filter and field of the workflows; without a current GitHub CLI, it is skipped.
- **Bots that only read:** A bot that only reads, such as the release verification, runs the same way: `tests/test_verify_release.py` runs its step against a table of releases, and each case checks the exit code, the annotation and the job summary.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/how-a-test-runs-a-step-of-a-bot.dark.svg">
  <img src="docs/images/diagrams/how-a-test-runs-a-step-of-a-bot.svg" alt="How a test runs a step of a bot: A test names a step of a workflow and plans the answers of gh. run_step reads the step from the parsed workflow, with the variables of the step, its job and its workflow, and runs its script in bash with the options of GitHub, in Git Bash on Windows. gh is the fake gh, which answers each call as planned, fails a call without an answer and writes every call down with what it read. The test checks the calls, the summary, the outputs and the exit code. A census finds every step that deletes, starts, merges, publishes or comments, and fails while one of them runs in no test.">
</picture>

A new check runs only where it can change a result, as [decision 0009](docs/decisions/0009-run-a-check-only-where-it-can-change-a-result.md) describes: a required check in every pull request and without a path filter, a scanner in the pull requests that change what it reads, and on `main` only what keeps a baseline or publishes.

### The update of the real repositories

The Downstream workflow stops a change that would stop the update pull request of a repository that takes the blueprint, and its check *downstream gate* is required ([decision 1410](docs/decisions/1410-downstream-is-a-required-check.md)):

- **Conflicts:** its summary names the files of each repository whose update the pull request changes, and every conflict that the pull request brings fails it, in a page such as `CONTRIBUTING.md` as in a workflow, a script or a configuration ([decision 1169](docs/decisions/1169-every-conflict-that-a-pull-request-brings-fails-downstream.md)). A conflict that `main` leaves already shows as `(base)` and fails nothing.
- **The checks of the repository:** for each one whose update or answers the pull request changes, a job `downstream (<name>)` runs the repository's own `scripts/check.sh` on its update, and once more on the update to `main` where it still fails. It fails when only the update fails them, and names the repository, the step and what failed ([decision 1166](docs/decisions/1166-downstream-runs-the-checks-of-each-repository-on-its-update.md)).
- **The fixes of the fix bot** come first, but only those that the bot commits onto an update pull request. A fix of a workflow, of `scripts/` or of another file that decides what a workflow runs, outside `MOVABLE` of `blueprint/migrate.py`, is taken back, and the error names it.
- **When it fails:** let the template keep what the repository changed, add a migration to `blueprint/migrate.py`, or change the repository first, in a pull request of its own that passes with and without the update.
- **When it passes at once:** a pull request that changes nothing that a repository gets, `GETS` of `downstream.py`, such as the release pull request.

On your machine:

- `python3 downstream.py --base origin/main` runs the update of every repository, with the changes that you haven't committed yet.
- `python3 downstream.py --only NAME --work ../downstream --base origin/main` and then `python3 downstream.py --checks NAME --work ../downstream` run the checks of one repository on its update, with its tools installed, in a folder outside this checkout.
- `python3 downstream.py --answers` writes `tests/answers/` anew when a repository changed its answers, of which Downstream warns.

## Coding standards

- **Python** follows [PEP 8](https://peps.python.org/pep-0008/) in the format of [Ruff](https://docs.astral.sh/ruff/), which matches Black, with the rules of Ruff that `pyproject.toml` selects. The code has type hints, which mypy checks in its strict mode.
- **Shell scripts** pass [ShellCheck](https://www.shellcheck.net/), which the CI never skips, **workflows** pass actionlint and zizmor's audit of their security, and **Markdown** follows the rules of markdownlint in `.markdownlint.jsonc`, which the step *Markdown* of `scripts/check.sh` lints with the version of the check *lint*, with Node 22 or newer or with Docker; `bash scripts/markdownlint.sh --fix` fixes what it can.
- **Every workflow**, the blueprint's own and each that a kind of project renders, follows these rules, which `tests/test_template/` holds for every repository:
  - It pins every action and every called workflow of another repository to a commit, and checks out without keeping the token.
  - It passes a value to a script only through the environment of its step, never as an expression in the script, and never the text of an issue or a comment.
  - One that an issue, a comment, a discussion, `pull_request_target` or another workflow's run starts checks out only the default branch, or a commit that a step before checked that `main` has.
  - It starts on `pull_request_target` only when it needs a token that writes, or a secret, for a pull request of a fork. It then stands with its reason in `pull_request_target` of `[actions]` in `template/.github/repository.toml.jinja` and `.github/repository.toml` (in a repository made from the blueprint: `.github/repository.project.toml`). Any other starts on `pull_request` ([decision 0138](docs/decisions/0138-an-event-policy-lets-the-bots-of-pull-requests-start-on-pull-request-target.md)).
- **A new action or reusable workflow** needs its pattern `owner/repo@*` in `[actions.selected]` of `.github/repository.toml` and `template/.github/repository.toml.jinja`, also for what it runs in turn: GitHub starts only the listed ones.
  - The check *lint* fails while the list lacks one, and `python3 blueprint.py settings actions` runs the same on your machine, with the GitHub CLI. Its jobs start once a maintainer has run `python3 blueprint.py settings apply`.
  - A step with `uses: docker://…` is an action as well, which GitHub refuses whatever the list names. Run the image in a `run:` step instead, pinned by its digest, as `docker run --rm --volume "$PWD:/github/workspace" --workdir /github/workspace <image>` with the step's `with: args` after it and its `entrypoint` as `--entrypoint`.
- **A call of GitHub's API** asks for the version of the REST API that the blueprint is written for, `X-GitHub-Api-Version: 2022-11-28` ([decision 0125](docs/decisions/0125-every-call-of-github-s-api-asks-for-its-version.md)). In a workflow, it reads `gh api --header "$API_VERSION_HEADER" …`, and the workflow sets `API_VERSION_HEADER` in its `env:`, beside `GH_TELEMETRY`; in Python, gh starts through `gh_command()` of `blueprint/github.py`, or a call of `gh api` ends with `"--header", API_VERSION_HEADER`. `tests/test_template/` and `tests/test_api_version.py` fail on a call without it.
- **A program that the Python starts** and whose text it reads or writes, such as gh, runs with `encoding="utf-8"` beside `text=True`, as the runners of `blueprint/github.py` do: Python would otherwise take the code page of the machine, such as cp1252 on Windows, which can't read an emoji that gh prints, nor write one for it. `tests/test_encoding.py` fails on a call without it.
- **Every text file** has LF line endings, no trailing whitespace, a line break at its end and no conflict markers that a merge left; `.editorconfig` sets up most editors for it.

`scripts/check.sh` and the Lint workflow check these standards on every pull request, which merges only when they pass. An exception to a rule is rare and is marked at its place in the code, with its reason in a comment.

## Workflow

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/the-way-of-a-contribution.dark.svg">
  <img src="docs/images/diagrams/the-way-of-a-contribution.svg" alt="The way of a contribution: An issue first for anything larger, a branch from main, the change with its tests and an entry in a new file of changelog.d, every commit signed off and signed, scripts/check.sh and then one push, and a pull request with a Conventional Commit title and auto-merge turned on. The branch bot brings it up to date with main in its turn. Once every required check passes, it is squashed into main, and its title decides the next version.">
</picture>

1. Open an issue first for anything larger than a small fix, so we can agree on the approach.
2. Create a branch from `main`.
3. Describe what changes for users, in the words of a user, in a new file in `changelog.d/` named after your branch without its type, such as `changelog.d/dark-mode.md` for the branch `feat/dark-mode`, below the heading of its kind of change, such as `### Features` or `### Bug fixes`. The check of the title, *conventional title*, asks for it in every `feat`, `fix` or `perf` pull request, and checks it as the release takes it in. A file of its own conflicts with no other pull request; a line under `## Unreleased` in `CHANGELOG.md` works as well, but conflicts with each pull request that adds one at the same place.
4. A change that makes or changes a decision that shapes the blueprint records it in [`docs/decisions/`](docs/decisions/README.md), named after the number of its pull request or of the issue that it fixes, as [the records of decisions](#records-of-decisions) describe.
5. Run `scripts/check.sh`, then push once. Every push starts every check again and cancels the runs that are still going, so push a second time before the first round of checks has answered only to fix a check that failed.
6. Open a pull request whose title is a [Conventional Commit](https://www.conventionalcommits.org/), such as `feat(settings): add a dark mode` or `fix: keep the token secret`. Mark a breaking change with `!`. Pull requests are squashed into one commit named after the title, and the title decides the next version: `fix` a patch, `feat` a minor, `!` a major version, or a minor one while the version is below 1.0.0.
7. Turn on auto-merge, with `gh pr merge --auto --squash` or its button on the pull request, and leave the update to the branch bot. `main` takes only a pull request that is up to date with it, and the branch bot, the workflow *Update branches*, brings the pull requests that wait for auto-merge up to date one after the other, in the order in which it was turned on, so that each runs its checks once, on the head that merges. A pull request that is only behind `main` waits for its turn, and one without auto-merge is not in the bot's line; on a pull request from a fork, a maintainer turns it on. Don't bring a branch that is only behind up to date yourself, neither with *Update branch* on GitHub nor with a merge of `main`.
8. Merge `main` into your branch yourself only in two cases, in the same push as your fix, with a signed merge commit, and never by a rebase through GitHub: when GitHub reports a conflict, which the bot marks with the label `merge-conflict` and which can also be why GitHub starts no run of the pull request at all, and when a required check fails and `main` holds its fix, since the bot's line leaves out a pull request with a failed required check until it is fixed.

### Change a workflow file

In this order:

- **Edit it in `.github/workflows/`.** The file runs here and is the template of the same workflow in every repository: `template/.github/workflows/<name>.yml.jinja` includes it and replaces only what differs there. A job below the line *Not in the blueprint itself* runs only in the repositories, and `ci.yml` of a repository comes from the `ci-<stack>.yml` of its kind, of which `ci-python.yml` checks the blueprint too.
- **Change its template too** when a test says that the file *no longer holds the text that its template replaces*.
- **Follow the rules** for workflows of the [coding standards](#coding-standards), also for a new action. A step that changes GitHub needs a test that runs it, as [the tests](#tests) describe.
- **Describe what is new:** a variable or a secret in `ABOUT` of `reference.py`, followed by `python3 reference.py` ([the reference](#the-reference)), and a check in `.github/checks.toml` ([when a check fails](#when-a-check-fails)).
- **Test it:** `pytest tests/test_workflow_steps.py` runs the steps of the bots against a fake `gh`, and `pytest tests/test_template -k workflow` the rules of the workflows in every kind of project, for whose render it takes a while.
- **See what reaches the repositories:** `python3 downstream.py --base origin/main` updates each of them with your change.

A workflow that is new takes a file in `template/.github/workflows/` as well, and a run of `python3 reference.py`, which lists it as a file of the blueprint. One that you remove or rename gets an entry in `MOVED` of `blueprint/migrate.py`.

### The changelog

A fragment holds the entries of one pull request, each below the heading of its kind of change:

```markdown
### Features

- **Dark mode:** the settings follow the theme of the system.
```

The headings are those of the blueprint, `Breaking changes`, `Features`, `Changes`, `Bug fixes` and `Performance`, those of [Keep a Changelog](https://keepachangelog.com/), `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed` and `Security`, and every other one that `CHANGELOG.md` has already. A release puts two names of one kind, such as `Bug fixes` and `Fixed`, under the one that the changelog took last.

- **Moved by the release:** The release bot moves the entries of every fragment and of Unreleased into the section of the next release, each kind of change below one heading, and deletes the fragments in the same commit of the release pull request.
- **Checked and fixed:** `bash scripts/check.sh` checks every fragment as the release takes it in, those that wait on `main` for the next release too, with `python3 blueprint.py fragments`. A heading that surely means a kind of change, such as `### Fixes` for `### Fixed` or `## Features` for `### Features`, `python3 blueprint.py fragments --fix` renames, as the fix bot does on the branch of a pull request and suggests on one from a fork; a heading as close to one kind as to another, such as `### Change`, stays for you.
- **Only a new fragment:** The check of the title, *conventional title*, takes only a new fragment as the entry of a pull request: one that `main` has already is the entry of another pull request that waits for its release, so a pull request that changes it gets a warning, and one that needs an entry adds a fragment of its own under a new name.
- **On the website:** A page of the website that includes `CHANGELOG.md` with a line `--8<-- "CHANGELOG.md"` shows the entries of the fragments under Unreleased until the release takes them in, grouped as the release groups them.

### Links to this repository

A page of the website that links a file outside `docs/`, such as a workflow or `SECURITY.md`, links its address on `main`, `https://github.com/Dennis-Otto/repo-blueprint/blob/main/<path>`, which is where the file is once the pull request is merged. The link check of a pull request reads such a link, and those to a folder with `tree/main` or to `raw.githubusercontent.com`, at the merge commit of the pull request, so a link to a file, a folder or a heading that the pull request adds passes before the merge, and one to a file or heading that it deletes, moves or doesn't have fails. Links to another repository, branch or tag are read as they are, and `main` and the weekly run read every link on `main`.

### Records of decisions

A decision that shapes the blueprint gets a record in [`docs/decisions/`](docs/decisions/README.md): copy [the template](docs/decisions/0000-template.md) to a file named after the number of your pull request, or of the issue that the pull request fixes, such as `1040-the-oldest-supported-release.md`, and cite it by that number, as *decision 1040*. GitHub counts issues and pull requests together, so no other pull request takes the number, and the name never changes; a pull request that fixes no issue is opened first, as a draft if needed.

- **The index:** leave `docs/decisions/README.md` alone. The release writes the row of each new record in the commit that writes `CHANGELOG.md`, and the status of each record into its row, so a pull request that amends a record changes only the record, and two pull requests that each add one merge without a conflict. The website lists every record at any time.
- **Checked:** `bash scripts/check.sh` fails when two records share a number, when a file of the folder is no record, or when the index lists a record twice, names a file that the folder doesn't have, names a record by another number or lists the records out of order. In the CI of a pull request, it also fails on a record that `main` doesn't have and that carries neither number, and the log names the number to take. Which record moves is yours to choose, so no command renames one. `Fixes owner/repo#123` and the link to an issue count too; an edit of the description counts from the next push.
- **Fixed:** `python3 blueprint.py decisions --fix` fixes what only the index gets wrong, as the fix bot does on the branch of a pull request and suggests on one from a fork: the number of a row, the row of a renamed record, a row twice and the order of the rows.
- **The numbers:** the records up to 0181 took the next free number and keep it, so the numbers jump from there ([decision 1033](docs/decisions/1033-a-new-record-takes-the-number-of-its-pull-request.md)).

The records that the template gives a new repository, in `template/docs/decisions/`, have their test in `tests/test_decisions.py`.

## Checks

```sh
python3 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements-dev.txt
. .venv/bin/activate && bash scripts/check.sh
```

On Windows, run them in Git Bash, which comes with [Git for Windows](https://gitforwindows.org/), with `py -3` in place of `python3` and `.venv/Scripts/` in place of `.venv/bin/`. The Windows workflow runs them there as well: every week, and for each pull request that changes the code or the tests.

To run them before every push on its own, turn on the hook of the repository once:

```sh
git config core.hooksPath .githooks
```

Git runs the hook only when its file is executable. Windows has no such mode and adds the file as a plain one, which `scripts/check.sh` reports; `git update-index --chmod=+x .githooks/pre-push` and a commit make it executable.

The dev container in `.devcontainer/` has all of this set up, ShellCheck for the step *Shell scripts* as well, for VS Code and for GitHub Codespaces: open the repository in it, and `bash scripts/check.sh` runs.

## When a check fails

A check that fails explains itself: what it found, why that matters and how to fix it, with the commands to run.

- **Where:** in the summary of the check, as its annotation and in one comment of the PR coach on the pull request, also on one from a fork, which follows every push and says so once every check passes. On your machine, `scripts/check.sh` explains the step that stopped it in the same words.
- **At its line:** the pull request shows each finding of a tool at the line that it names, and the comment lists them: those of the text files, Ruff, ShellCheck, mypy and pytest, of PHP CS Fixer, Psalm and PHPUnit, and of Biome, the TypeScript compiler and the tests of Node.
- **What the merge makes:** on a pull request of a person, the same comment says the next version, the entry of the changelog, the coverage against that of `main`, file by file, and links the website that the check *docs* built, with the pages that it changes. A title that is no Conventional Commit gets one that passes.

The explanations are in [`.github/checks.toml`](.github/checks.toml). A new check, or a new step of `scripts/check.sh`, comes with its explanation there, in the same pull request: what it found, why that matters and how to fix it, with the commands and a link to read more. The step *Explanations of the checks* of `scripts/check.sh` fails for a required check or a step without one, and so does a test; `python3 blueprint.py coach verify` lists them. The coach runs no code of a pull request and shows the text of its checks only as code, as [decision 0022](docs/decisions/0022-every-check-explains-its-failure.md) describes.

Each step of `scripts/check.sh` in `.github/checks.toml` also says in `rerun` whether it can pass when it runs again without a change ([decision 0181](docs/decisions/0181-the-flaky-test-bot-looks-at-the-step-that-failed.md)):

- **`true`** for one that downloads, starts a browser or runs tests, which an outage or chance can fail. The flaky-test bot runs its job once more.
- **`false`** for one that only reads the files of the commit, such as *Text files*, *Ruff* or *Psalm*. When every job that broke failed in such a step, nothing runs again, and the branch bot moves its line on at once.

A new step of the blueprint comes with its `rerun`, which `python3 blueprint.py coach verify` and a test ask for. A step of `.github/checks.project.toml` may leave it out, and then runs again.

A check whose job failed without a single step, with an empty log, never ran: GitHub couldn't start it, as in its outage of 9 November 2026, which is no problem of the change. No bot runs it again while GitHub fails, so that an outage doesn't multiply its runs and their mails: run it again under **Actions** once [githubstatus.com](https://www.githubstatus.com) shows GitHub working, or push again ([decision 0136](docs/decisions/0136-an-outage-of-github-starts-no-bot-failure.md)).

## Pull requests fix themselves

What a command can fix, a pull request fixes by itself.

- **In the checks:** When a check fails, its job runs the commands of `autofix` from `.github/checks.toml` and `.github/checks.project.toml` on the head of the pull request, such as `ruff format .` or the fix of the text files, and keeps the files that they changed.
- **Committed or suggested:** After the checks, the fix bot commits them as one commit onto a branch of this repository, also one of Renovate, and the checks run again: pull the branch before you push again. On a pull request from a fork, it suggests the fixes at their lines, and **Commit suggestion** takes each.
- **`/fix`:** A maintainer, anyone with write access, comments `/fix` on a pull request, as the first line of a comment, for the bot to commit the fixes of its head onto its branch: also onto that of a fork whose author allows edits by maintainers, then only the files that the pull request changes and none that decides what a workflow runs; where GitHub refuses that commit, or the fork allows no edits, the fork gets the suggestions, and one comment says what the bot did.
- **Title and changelog:** A title that names its own type and differs only in its form the bot corrects on a branch of this repository, and it commits a draft of a missing entry of the changelog from the title, once for each pull request: read it, and say in its place what changes for users. A pull request with the label `no-bot-fixes` gets no commit of the bot unless someone asks for it with `/fix`.
- **On your machine:** `python3 blueprint.py fix run` runs the same commands, `python3 blueprint.py fix text` fixes the text files alone, and `python3 blueprint.py fix version` writes the version of the release bot back into each file where a hand changed it.
- **The manifest:** A pull request that changes `.release-please-manifest.json` itself gets no version written: only the release bot changes the manifest, so the check fails until the manifest has the version of `main` again; `python3 blueprint.py fix version --base origin/main` compares the same way on your machine, after `git fetch origin main`; on a fork, use the remote of the upstream repository, such as `upstream/main`.

What a new check, or a new step of `scripts/check.sh`, brings for this in `.github/checks.toml`; a test fails without it, and `python3 blueprint.py coach verify` lists the gaps:

- **`autofix`** says how the check fixes itself: the commands, a list in which `{blueprint}` stands for `python3` and the `blueprint.py` of the repository, or a sentence with the reason why no command can.
- **`writes`** names the globs of the paths that these commands write, such as `["**/*.py"]`, also for a check whose job keeps the artifact `fixes-<name>`. The bot takes a fix only where its check names the path.

The bot runs nothing of a pull request with a token that can write, and commits only text files that the commit has already, outside `.git` and the workflows, as [decision 0023](docs/decisions/0023-pull-requests-fix-themselves.md) describes. The draft of an entry, which it names and writes itself, is the one exception ([decision 0110](docs/decisions/0110-the-fix-bot-corrects-the-form-of-a-title-and-drafts-one-entry.md)).

When the tests fail because a pinned download, such as gitsign, disagrees with its sha256 in `.github/pins.toml`, the fix bot runs `python3 pins.py` too, by the autofix of `.github/checks.project.toml`, and commits what it writes outside `.github/workflows/`; a sha256 in a workflow still needs a person.

The tests also fail while the check *lint*, `scripts/markdownlint.sh` or the Variants workflow runs another tag or digest of the image of markdownlint-cli2 than the other two; Renovate moves it in all three in one pull request ([decision 1111](docs/decisions/1111-the-check-lint-runs-the-image-of-markdownlint-cli2.md)).

## Website

MkDocs builds the website of the blueprint from `mkdocs.yml` and the pages in `docs/`, which include the READMEs and the changelog. The check *docs* builds it strictly in every pull request, and then:

- lychee checks every link and anchor of the built pages, also those written in HTML, and the links of `llms.txt`, without asking a server.
- `python3 blueprint.py site-check site` checks what the hooks of the website promise, such as a sitemap in every folder of pages, that no page loads more than 1,200 KB at once on a phone, and that every page shows each picture of its Markdown.
- `scripts/check-site.sh`, where it exists, checks the website as this project alone does.

The Dashboard workflow publishes it with the dashboard, signs its provenance and asks the published website for its pages. To see it while you write, at <http://127.0.0.1:8000>:

```sh
python3 -m venv .venv-docs
.venv-docs/bin/pip install --require-hashes -r stacks/docs/requirements-docs.txt
.venv-docs/bin/mkdocs serve
```

On Windows, use `py -3` in place of `python3` and `.venv-docs/Scripts/` in place of `.venv-docs/bin/`; the dev container sets these tools up on its own. With them, `bash scripts/check.sh` builds the website strictly as well, checks what its hooks promise and, where it exists, runs `scripts/check-site.sh` with the folder of that build, as the check *docs* does, and without them it leaves that to the CI. The preview cards for social media come from the CI alone, because they need the Cairo library, which Windows doesn't have; where it is installed, `CI=true` before the command draws them too.

Pictures make the documentation easier to follow, and so do [diagrams](#diagrams):

- **Pictures** are files in `docs/images/`. A page of `docs/` names one as `images/…`, a README as `docs/images/…`, and a hook of the website (`.github/mkdocs_project.py`) shows it there too.
- **On the website**, the hook of every website (`.github/mkdocs_blueprint.py`) makes the pictures quick to load: the first one of a page loads first, every other one as the reader comes to it, and a PNG, a GIF or a WebP gets its width and height, so that the page doesn't shift.
  - A `<picture>` with a `<source media="(prefers-color-scheme: dark)">` becomes a picture for each theme, which follows the switch of the website and loads only in its theme.
  - A GIF with `NAME.mp4` beside it plays as that video, a third of its size, while it is in view, with `NAME.webp` or `NAME.png` until it plays. A reader who asks the system for less motion starts it.
  - The video is as wide as the GIF, or as the `width` that its `<img>` names, within the column. Of a GIF for each theme with a video beside each, only that of the reader's theme shows and plays.
- **The recording and the screenshots** of these pages come from `bash scripts/docs-pictures.sh`, with Docker:
  - `docs/images/copier-copy.gif`, with its video `copier-copy.mp4` and its last screen `copier-copy.webp`
  - `docs/images/dashboard.png`, the page of the dashboard of one day of its data in `.github/docs-pictures/dashboard.json`
  - `docs/images/social-preview.webp`, the social preview at a seventh of its size
  - the pictures of the pages of GitHub, such as `docs/images/github-release.png` and its `.dark.png`, by `.github/docs-pictures/github_pages.py`, from pages that no longer change
  - `docs/images/screenshots-difference.png`, by `.github/docs-pictures/difference_picture.py`
- **Renewed by a bot:** the Docs pictures workflow runs the script after every release that changed a file of `.github/docs-pictures/paths.txt`, and on demand, and keeps one pull request from `bot/pictures` with the pictures whose pixels changed, which merges itself.
- **A new question of `copier.yml`** needs its key in `.github/docs-pictures/copier-copy.tape`, or the recording waits for ever; a test says so.
- **To see what a change of yours changes,** run the script, then `python3 blueprint.py screenshots restore`, which gives every picture that looks the same its committed file back.

### Languages, search and search engines

The hook of every website, `.github/mkdocs_blueprint.py`, keeps each page in its language for readers, the search and search engines ([decision 0042](docs/decisions/0042-each-language-of-a-website-searches-and-describes-itself.md)):

- **The search** of a page looks only through the pages of its language: the hook writes `search/search_index.en.json` and `search/search_index.de.json` beside the index of every language, and a German page searches the German pages and the English ones that have no German version, at their address in `de/`. The sources of a diagram that a page still draws live, from a `mermaid` block, stay out of it, and so do the template of the decision records and a page with `robots: noindex` in its front matter.
- **A page that a further language shows untranslated,** such as `de/roadmap.html` without a `roadmap.de.md`, is a copy of the English page: its text says it is English, its canonical address is that of the English page, no search engine lists it, it names no versions, also when another further language has translated the page, and the English page doesn't name it as a version.
- **Every other page** names its versions in the other languages with their full addresses and `x-default`, and gets a description of its own from its first paragraph with words of its own, so not from a line of links such as the one to the other language, unless its front matter has `description:`; the home page of each language keeps the `site_description` of `mkdocs.yml`, and its preview card names the website, where it said *Home*. A canonical address that a hook of the project set, such as that of a page that moved, stays.
- **The date of a page** is that of the newest file it is made of: the guide, which includes `README.md` with a line `--8<--`, changes with the README. The sitemap gives search engines the same date.
- **The badges** of a README stay on GitHub: the website would show them as the build downloaded them. Buttons such as those of My Home Assistant, `…/badges/hacs_repository.svg`, show no status and stay.
- **The switch between light and dark,** the links of the footer and the 404 page have their words in German, Dutch, French and Spanish too, on the pages of a website in these languages.
- **Further languages beside German** work the same way, such as `docs/faq.nl.md` once `mkdocs.yml` names `nl`: the report of a pull request links each changed page at its address, `nl/faq.html`, for every locale of the i18n plugin. The hints at the spelling, in English and German, and at the style, in English, leave out a page in any other language; `.vale.ini` and `.github/prose/cspell.json` know it by the ending of its name, two letters such as `.nl.md`, a region such as `.pt-BR.md` or a script such as `.zh-Hans.md`.

### Accessibility

Every website meets WCAG 2.2 AA: the stylesheet of the blueprint, `.github/mkdocs-blueprint.css`, gives the theme the contrast that it asks for and underlines the links in the text, which a color alone doesn't set apart for every reader.

- **By keyboard alone:** On a window narrower than 1,220 px, such as that of a laptop whose reader enlarges the page to 125 %, the menu is a drawer, which the theme opens for a pointer alone. The script of the blueprint, `.github/mkdocs-blueprint.js`, gives its buttons to the keyboard and a screen reader, Escape closes it, and the stylesheet keeps the focus out of what is closed and below the sticky header.
- **Checked after each build:** The check *docs* proves it after each build: `.github/a11y/check.mjs` opens the pages in Chrome, in the light and the dark theme, at 1280 and at 320 px wide, as a desktop and the narrowest phone show them, opens every fold and runs [axe-core](https://github.com/dequelabs/axe-core) on them.
- **No sideways scrolling:** At 320 px, also the width of a page enlarged to 400 %, it measures the page: one that scrolls sideways breaks [WCAG 1.4.10](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html), the check names the widest element that overflows, and the fix is to let that wrap or to put it in a frame that scrolls on its own, with `overflow-x: auto` and `tabindex="0"`. The script of the blueprint gives the focus to a table or a block of code that scrolls in its frame, and the frame of a table the name of the heading above it, which a screen reader reads there.
- **Failures:** Each serious or critical violation fails the check, and shows in its summary and as an annotation at the Markdown of its page, or at `mkdocs.yml` for a page without one, with a link that explains the fix. A page that leads to another address, by its refresh or its script, such as a page of an old address, is checked as it shows before it leaves, with its own language and title, and the summary names where it leads.
- **Which pages:** A pull request opens only the pages that differ from `main`, by a digest that each run on `main` keeps in the cache, which takes seconds instead of minutes; a stylesheet, a script or an accepted violation counts for the pages that have it. A push to `main` does the same, and opens the pages that failed there again until they pass. Either opens every page when there is no digest yet or when `mkdocs.yml` or the tools of the check differ, and so does the run of each week.
- **Accepted violations:** A violation that has to stay goes into `.github/a11y-accepted.toml`, a file of the project, with its page, its rule and the reason; the check says when an entry finds nothing any more. The update that brings this file brings its line `baseline = true` too: the first run of every page on `main` writes what the website has there, so that no repository turns red, the fix bot brings that in a pull request, and from then on each new violation fails.

To run it on your machine after a build, with Google Chrome, or another Chrome or Chromium named in `CHROME`:

```sh
npm ci --prefix .github/a11y --ignore-scripts
node .github/a11y/check.mjs site
```

### The page of the automation

The page *Automation* of every website has no file in `docs/`: at every build, the hooks write it from `.github/workflows/` and the required checks of `.github/repository.toml` and `.github/repository.project.toml`, in English and, on a website in German, in German too.

- **Each workflow** shows with the comment at its top, which is why every workflow starts with one that says what it does. Below it stand what starts it, each schedule in words, the checks of it that `main` requires and the environments and secrets that it uses.
- **Its group** comes from a word of the name of its file, by `KEYWORDS` of `.github/mkdocs_blueprint.py`: checks, releases, bots, security or maintenance.
- **Its pictures** are those of two diagrams of the README, `how-a-repository-looks-after-itself` and `from-a-change-to-a-release`. Every repository gets them in `.github/mkdocs-blueprint-diagrams/`, which the template takes from `docs/images/diagrams/`.
- **A page of the project's own,** `docs/automation.md`, and `docs/automation.de.md` in German, takes its place.

### The reference

The pages of the reference, `docs/reference/questions.md` and `docs/reference/variables.md`, come from `reference.py`, which writes them from `copier.yml`, the workflows and `template/.github/repository.toml.jinja`, so that every question of Copier and every variable and secret is described and none drifts from its source. After a change of a question, of a variable or secret that a workflow reads, or of what the settings as code set, run `python3 reference.py` and commit the pages with it; `tests/test_reference.py` fails while a page differs from its sources. A new variable or secret needs its description, in the words of a user, in `ABOUT` of `reference.py`, and the test names each one that lacks it. The fix bot runs `python3 reference.py` when the tests fail, by the autofix of `.github/checks.project.toml`, and the Issue assistant sync writes the pages anew for each release of the assistant that it takes over.

`reference.py` writes `template/.github/blueprint/owned.txt.jinja` too, from the files of `template/` and the patterns of `_skip_if_exists`: each file that belongs to the blueprint in a repository made from it, with the condition of its name. So a new file of the template needs a run of `python3 reference.py` as well.

### Files that a release changes in a project

A file that belongs to the project, in `_skip_if_exists`, stays as it is in an update. When a release needs such a file changed ([decision 0143](docs/decisions/0143-a-step-that-the-changelog-asks-of-an-existing-repository-is-a-migration-a-line-of-the-checklist-or-a-note.md)):

- **A migration** in `MIGRATIONS` of `blueprint/migrate.py` makes the change, with a way for a project to decline it in the file. The step *Files of the project* of `scripts/check.sh` asks for it on the pull request of the update, and the fix bot commits it there ([decision 0111](docs/decisions/0111-a-release-moves-a-file-of-the-project-through-a-check-that-fixes-itself.md)). The bot commits it only in a file of `MOVABLE` of that module, which a path joins one release before its first migration.
- **A step of the checklist** in `blueprint/checklist.py` names what a person has to change, for a file that decides what a workflow runs, such as `.github/dependency-review.yml`.
- **The entry** of `changelog.d/` names the migration or the step, or says why no command can make it.

A file of the blueprint that a release removes or renames gets an entry in `MOVED` of `blueprint/migrate.py`, with the file that takes its place or `None` ([decision 1051](docs/decisions/1051-a-release-that-removes-a-file-of-the-blueprint-names-it-in-moved.md)). The job `update (kind)` of the Variants workflow fails a pull request without it. Once the update has deleted the file, `migrate` finds the lines of the project that still name it:

- A page of Markdown outside `.github/` fails the step until `migrate --fix` points it at the successor, which the fix bot commits onto the update.
- Every other line is a warning and a step of the checklist, and a line with `blueprint: keep` in a comment stays.

### The repositories that follow the blueprint

They are listed once, in [`.github/fleet.toml`](.github/fleet.toml): the name, the kind and the place in the Rollout of each, whether the Variants try every pull request on its answers (a canary), and what it is and does, in English and in German. `reference.py` writes from it, between the marks of each part:

- the showcase *Made with the blueprint* of both READMEs
- the section *A real repository* of each page of `docs/kinds/`
- the order of the Rollout in `.github/workflows/rollout.yml`, whose change a person commits, not the fix bot

A new repository takes one entry there and `python3 reference.py`. A canary takes its answers in `tests/answers/<name>.yml` too, which `python3 downstream.py --answers` writes, and `variants.py` makes its leg of the Variants workflow from them. When these answers differ from those of the repository, Downstream warns in a pull request and fails in its weekly run, whose fix the fix bot brings. The merge of that pull request runs Downstream on `main` again ([decision 1061](docs/decisions/1061-downstream-runs-on-main-after-a-push-of-new-answers.md)).

### Pages in one column

Pages have one column, so that they read well in the GitHub app and on a phone, which keep columns side by side and squeeze them until the text is a few words wide and the pictures tiny.

- **Tables:** A table holds tabular data, never a layout: no `<table>` that sets a picture beside text, and no `<td width="…">`.
- **Pictures and long lists:** A picture or a GIF comes at full width below the text that it illustrates, and a long list goes into `<details>` with a `<summary>` that names it.
- **Short cells and paragraphs:** A cell of a Markdown table holds a value, a name or a short sentence: one of more than 30 words is a paragraph, which goes into a list, or onto a page of its own that the table links, as the README links the pages of `docs/features/`. A paragraph or an item of a list stays below 150 words: a longer one is several screens of a phone without a break, in which a reader can't find the one fact that they look for, so it gets a short lead sentence with a list or headings below it.
- **Checked:** `scripts/check.sh` fails on such a table and such a cell in a README, a CONTRIBUTING file or a page of `docs/`, with its file and line, and warns of a cell of more than 30 words and of a paragraph or an item of a list of more than 150, outside the records of `docs/decisions/`, which fail nothing; `python3 blueprint.py pages --fix` puts the cells of a layout table one below the other, the text before its picture, and leaves out the widths. Each README stays below 3,000 words, which a test of the blueprint keeps.

## Diagrams

Diagrams are pictures of Mermaid sources, because the GitHub app and other renderers of Markdown show a `mermaid` block as code ([decision 0016](docs/decisions/0016-diagrams-as-pictures-of-their-sources.md)).

- **Sources and pictures:** A source is `docs/diagrams/<name>.mmd`, and `bash scripts/diagrams.sh` draws it, with Docker, as `docs/images/diagrams/<name>.svg` and `<name>.dark.svg`, which the Markdown shows with a `<picture>` and the website as well, the picture of the reader's theme, so that no page loads Mermaid for it ([decision 0058](docs/decisions/0058-every-website-shows-the-pictures-of-its-diagrams.md)); `bash scripts/diagrams.sh --extract` turns a `mermaid` block into a source and its picture.
- **Drawn by a bot:** The check *diagrams* draws the pictures anew in a pull request that changes a diagram or adds a `mermaid` block, and on a branch of this repository the diagram bot commits the sources and pictures that it made; on `main`, the Diagrams workflow keeps one pull request from `bot/diagrams` that fixes what is left and merges itself. You need no Docker for a diagram: change its source, push, and let the bot draw it.
- **Drawn before the push:** Where Docker runs, run `bash scripts/diagrams.sh` before the push; otherwise the check *diagrams* fails once, and the bot's commit starts a second round of checks. `scripts/check.sh` warns of a source that a page shows and that your branch changed without its two pictures, compared with the merge base of the default branch, uncommitted changes too. It only warns and fails nothing, and in a shallow clone or without the default branch it says nothing.
- **Their form:** Diagrams run from top to bottom (`flowchart TB`), so that they keep their size in the column of a page and on a phone, and have `accTitle` and `accDescr` for screen readers, which the `alt` of the picture repeats: `--extract` writes it from the source, and `scripts/check.sh` fails on an `alt` that the source doesn't say. Labels are text in the pictures: `<br>` breaks a line, and a label in `` "`…`" `` takes `**bold**` and `*italic*`. Their colors are tints that read in the light and the dark theme: blue (`#526cfe`) the blueprint and its bots, orange (`#f59e0b`) you and what is yours, green (`#16a34a`) what comes out. A diagram in a README comes in English and in German, the German one as `<name>.de.mmd`.

## Releases

The release bot keeps a pull request titled `chore: release x.y.z` with the next version, decided anew with every merge. A merge that changes its notes rebuilds it on `main` at once; after any other merge, it is rebuilt by the daily run and once more before it merges. Its checks run once, when it is about to merge: with auto-merge on, in the daily run and in a run of *Release* by hand; until then nothing can merge it (decision 1472). Its section of the changelog is the text of the fragments in `changelog.d/` and of Unreleased, and it deletes the fragments; without such text, it lists the pull requests. Merging it creates the release with its package, SBOM and signed provenance. New repositories copy the blueprint from its release tags, and the blueprint bot brings every repository made from it up to the new release.

The blueprint releases at most once a day (`RELEASE_MERGE = "daily"` in `.github/repository.toml`, decision 0180): the release bot merges the release pull request in its daily run, which GitHub starts from 02:25 UTC on, at present usually hours later, once its checks pass, and at once with the fix of a vulnerability, so don't merge it yourself; for a fix that can't wait, such as one for the repositories that a release broke, start the workflow *Release* by hand (`gh workflow run release.yml`), which releases at once.

A line `Release-As: 2.0.0-beta.1` in the description of a pull request sets the version of the next release, for a prerelease for example. After the merge, the release bot writes the title and such a line, or one of `BREAKING CHANGE:`, into the end of the description as an override in an HTML comment, which release-please reads instead of the squash commit, whose parser could fail on another line of the description. That counts only in a pull request of someone who belongs to the repository; of one of anyone else, only the title does. A prerelease leaves the fragments and the text of Unreleased to the release that follows it.

By contributing, you agree that your contribution is licensed under the MIT-0 license of this project.
