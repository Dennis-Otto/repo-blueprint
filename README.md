# Repo Blueprint

[![Documentation](https://img.shields.io/badge/docs-dennis--otto.github.io-526cfe?logo=materialformkdocs&logoColor=white)](https://dennis-otto.github.io/repo-blueprint/)
[![CI](https://github.com/Dennis-Otto/repo-blueprint/actions/workflows/ci-python.yml/badge.svg)](https://github.com/Dennis-Otto/repo-blueprint/actions/workflows/ci-python.yml)
[![Variants](https://github.com/Dennis-Otto/repo-blueprint/actions/workflows/variants.yml/badge.svg)](https://github.com/Dennis-Otto/repo-blueprint/actions/workflows/variants.yml)
[![CodeQL](https://github.com/Dennis-Otto/repo-blueprint/actions/workflows/codeql.yml/badge.svg)](https://github.com/Dennis-Otto/repo-blueprint/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/repo-blueprint/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/repo-blueprint)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/15284/badge)](https://www.bestpractices.dev/projects/15284)
[![REUSE](https://api.reuse.software/badge/github.com/Dennis-Otto/repo-blueprint)](https://api.reuse.software/info/github.com/Dennis-Otto/repo-blueprint)
[![License: MIT-0](https://img.shields.io/badge/license-MIT--0-blue)](https://github.com/Dennis-Otto/repo-blueprint/blob/main/LICENSE)
[![issues: triaged by issue assistant](https://img.shields.io/badge/issues-triaged%20by%20issue%20assistant-blue)](https://dennis-otto.github.io/issue-assistant/)
[![Sponsor](https://img.shields.io/badge/sponsor-%E2%99%A5-db61a2?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/Dennis-Otto)

<!-- --8<-- [start:pitch] -->

**GitHub repositories that test, release, secure and update themselves — from one `copier copy`.**

Repo Blueprint is a [Copier](https://copier.readthedocs.io/) template for ten kinds of projects: Home Assistant integrations, Nextcloud apps, GitHub Actions, Python and Node packages, Chrome extensions, Electron apps, Cloudflare Workers, container images and repositories without a build. A new repository starts with more than 30 workflows, and a bot brings it up to every new release of the blueprint.

<!-- --8<-- [end:pitch] -->

**[Start a repository](#start-a-repository)** · [Made with it](#made-with-the-blueprint) · [Compare](https://dennis-otto.github.io/repo-blueprint/compare.html) · [Guide](https://dennis-otto.github.io/repo-blueprint/guide.html) · [Dashboard](https://dennis-otto.github.io/repo-blueprint/dashboard/) · [Deutsch](https://github.com/Dennis-Otto/repo-blueprint/blob/main/README.de.md)

<!-- --8<-- [start:points] -->

What the PR coach says on every pull request:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/github-pr-coach.dark.png">
  <img src="docs/images/github-pr-coach.png" alt="The comment of the PR coach: no check has failed, the change makes no release by itself, its coverage beside that of main, and the page of the website that it changes">
</picture>

- **Tested on every change.** `scripts/check.sh` runs the same checks on your machine and in the CI, with full coverage of the code. The PR coach explains every check that fails, and the fix bot commits what a command can fix.
- **Released and signed by a bot.** Merging the release pull request publishes the release with SBOM and signed provenance of SLSA Build Level 3, container images too, then verifies it as users can.
- **Secure from the first commit.** CodeQL, OpenSSF Scorecard, a secret scan and an audit of the workflows run from the start, every action is pinned to a commit hash, and about 100 answers of OpenSSF Best Practices and of its OSPS Baseline are filled in.
- **Up to date by itself.** Renovate updates the dependencies, the settings bot keeps the settings as code, and every release of the blueprint arrives as a pull request that its checks test before it merges.

<!-- --8<-- [end:points] -->

The [website of the blueprint](https://dennis-otto.github.io/repo-blueprint/) has the guide, a page for each group of what a new repository gets and each kind of project, and the reference.

<sub>💛 If the blueprint is useful to you, you can [support its development](https://github.com/sponsors/Dennis-Otto).</sub>

## Start a repository

<!-- --8<-- [start:quick-start] -->

Git [with signing](https://dennis-otto.github.io/repo-blueprint/troubleshooting.html), Python 3.12 or later, [uv](https://docs.astral.sh/uv/) and GitHub CLI 2.48 or later, signed in as an administrator of the account or organization that will own the repository (`gh auth login`):

```sh
uvx --from copier==9.19.1 copier copy gh:Dennis-Otto/repo-blueprint my-project
cd my-project
python3 .github/blueprint.py create
```

![copier copy in the terminal: Copier clones the blueprint and asks for the name Paperless Sync, the repository, a description, the kind of project, Python package, and the owner Dennis-Otto, takes the defaults for the rest, including the release app, writes the files and names the one command after it; the new repository has its community files, its checks and its workflows, and a dry run of python3 .github/blueprint.py create shows the commands that make it the repository on GitHub](docs/images/copier-copy.gif)

With pipx in place of uv, the first line is `pipx run --spec copier==9.19.1 copier copy gh:Dennis-Otto/repo-blueprint my-project`, and a Copier of your own, Copier 9.8 or later, runs `copier copy gh:Dennis-Otto/repo-blueprint my-project`; on Windows, `py -3` runs Python in place of `python3`. Copying runs no code of the blueprint: the template has no tasks, migrations or Jinja extensions, so Copier needs no `--trust`.

Copier asks for the name, a one-sentence description, the kind of project, the GitHub account or organization that owns it, the license (MIT, MIT-0, BSD-3-Clause, Apache-2.0, GPL-3.0-or-later or AGPL-3.0-or-later), a few details of the kind and the release app of the owner, which may stay empty until `app register` registers it. The homepage is the website that the Docs workflow publishes on GitHub Pages, unless you name another or none, and the README, the About box, the issue forms and the manifests link it; each kind starts with topics of its own, such as `home-assistant, hacs`, which HACS needs. Copier refuses an answer that would break a file, such as a name with `"""` or a backslash, or that GitHub or the App Store wouldn't take.

`create` makes the repository of the copy, with no checkout of the blueprint: every copy brings `blueprint.py` in `.github/`. It takes the owner and the name from the answers of Copier, and its preflight first checks Python, Git and its signing, GitHub CLI and its sign-in, owner and name; a finding marked with ✘ stops it before anything is made, with the command that fixes it. Then `create` runs `git init --initial-branch=main`, commits the files with a sign-off, the scripts and the hook as executable on Windows too, creates the repository with `gh repo create` and pushes to it, public unless you add `--private` ([green on GitHub Free too](https://dennis-otto.github.io/repo-blueprint/faq.html#can-a-repository-be-private-and-what-does-it-cost)), has GitHub register every workflow ([why](https://dennis-otto.github.io/repo-blueprint/guide.html#what-create-checks-after-its-push)), then applies the settings as code and prints the checklist: what is left for a person, such as the release app and the secrets, and which steps are done.

<!-- --8<-- [end:quick-start] -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/how-a-new-repository-starts.dark.svg">
  <img src="docs/images/diagrams/how-a-new-repository-starts.svg" alt="How a new repository starts: copier copy writes the files of the project and runs no code of the blueprint. python3 .github/blueprint.py create, which every copy brings, makes the first commit on the branch main with a sign-off, creates the repository with gh repo create and pushes to it, applies the settings as code and shows the checklist. You take the steps that only a person can take, such as the release app and the secrets, and then the checks and the bots run.">
</picture>

## Made with the blueprint

<!-- --8<-- [start:made-with] -->

Eight public repositories follow the blueprint, each with code of its own and the checks and bots of the blueprint; every release of the blueprint reaches them as a pull request:

- **[HomeDarts for Autodarts](https://github.com/Dennis-Otto/homedarts-for-autodarts)**, a Home Assistant integration: local real-time board control, games, tournaments and statistics, without a cloud account. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/homedarts-for-autodarts/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/homedarts-for-autodarts)
- **[Player Switch for Autodarts](https://github.com/Dennis-Otto/player-switch-for-autodarts)**, a Chrome extension in TypeScript: a shared Autodarts display where everyone plays under their own account and a tap on a tile switches players, without signing in again. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/player-switch-for-autodarts/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/player-switch-for-autodarts)
- **[Issue assistant](https://github.com/Dennis-Otto/issue-assistant)**, a GitHub Action: a first analysis of every new issue by an AI that only reads, checked by a job without AI before it posts. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/issue-assistant/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/issue-assistant)
- **[Paperless Sync](https://github.com/Dennis-Otto/paperless-sync)**, a Nextcloud app: the documents of Paperless-ngx in Nextcloud Files, by correspondent, type and year. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/paperless-sync/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/paperless-sync)
- **[Paperless Unified Search](https://github.com/Dennis-Otto/paperless-unified-search)**, a Nextcloud app: the full-text search of Paperless-ngx in the unified search of Nextcloud. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/paperless-unified-search/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/paperless-unified-search)
- **[Repo Pager](https://github.com/Dennis-Otto/repo-pager)**, a Cloudflare Worker in TypeScript: a private Telegram pager that each maintainer runs for their own repositories, which tells them only what needs them and acts on it with a button. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/repo-pager/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/repo-pager)
- **[dennis-otto.github.io](https://github.com/Dennis-Otto/dennis-otto.github.io)**, a repository without a build: the website with every project of its owner. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/dennis-otto.github.io/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/dennis-otto.github.io)
- **[Promptline](https://github.com/Dennis-Otto/promptline)**, an Electron app: an AI-first vector editor for xTool lasers whose chat draws parametric designs. [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Dennis-Otto/promptline/badge)](https://scorecard.dev/viewer/?uri=github.com/Dennis-Otto/promptline)

[The dashboard](https://dennis-otto.github.io/repo-blueprint/dashboard/) shows each of them at a glance: the release of the blueprint it is on, its checks, its releases and its Scorecard.

<!-- --8<-- [end:made-with] -->

## Why Repo Blueprint

<!-- --8<-- [start:why] -->

- **Rather than a template repository of GitHub:** *Use this template* copies the files once, without the settings, and nothing follows them later. The blueprint sets the rulesets, the security and the environments as code, and brings every improvement as a pull request.
- **Rather than Cookiecutter and cruft:** the hooks of a Cookiecutter template run code on your machine, and `cruft update` waits until someone runs it. Copier runs none of the blueprint's code, so it needs no `--trust`; `blueprint.py create`, which you run next, is a file of the copy that you can read first. And the bot of the blueprint updates every repository by itself.
- **Rather than another Copier template,** such as copier-uv or scientific-python/cookie, which serve Python projects well: the blueprint brings one standard to Home Assistant, Nextcloud, GitHub Actions, Node and containers too, with signed releases of SLSA Build Level 3, SBOMs and VEX, and tests each release on every kind and the real repositories before rollout.
- **Rather than projen:** projen writes the files of a project from code that runs at every synthesis, above all for TypeScript, AWS CDK and jsii. The blueprint needs no code of its own in the project: it keeps its own files current and leaves those of the project to you.

[The comparison](https://dennis-otto.github.io/repo-blueprint/compare.html) puts them side by side, also where another tool fits better.

<!-- --8<-- [end:why] -->

## Kinds of projects

<!-- --8<-- [start:kinds] -->

| Kind | Stack | Checks | Delivery |
| --- | --- | --- | --- |
| [Home Assistant integration](https://dennis-otto.github.io/repo-blueprint/kinds/home-assistant.html) | Python 3.14, pytest-homeassistant | Ruff, mypy, tests, HACS, hassfest | a zip asset for HACS, verified as HACS installs it |
| [Nextcloud app](https://dennis-otto.github.io/repo-blueprint/kinds/nextcloud-app.html) | PHP 8.2 and newer, the tools on PHP 8.3, Composer | php-cs-fixer, Psalm with its taint analysis, PHP 8.2 for the code and its packages, PHPUnit in random order with full coverage | signed package to the App Store |
| [GitHub Action](https://dennis-otto.github.io/repo-blueprint/kinds/github-action.html) | Python 3.12 of the runner, composite action | Ruff, mypy, tests, a run of the action | release tags and a moving major tag |
| [Python package](https://dennis-otto.github.io/repo-blueprint/kinds/python-package.html) | Python 3.12, Hatchling | Ruff, mypy, tests, build | PyPI, trusted publishing |
| [Node package](https://dennis-otto.github.io/repo-blueprint/kinds/node-package.html) | Node 24, TypeScript | Biome, tsc, node:test with full coverage, pack; npm without install scripts | npm with provenance |
| [Chrome extension](https://dennis-otto.github.io/repo-blueprint/kinds/chrome-extension.html) | Manifest V3, TypeScript | Node's, the manifest, Chrome for Testing | Chrome Web Store, without a stored secret |
| [Electron app](https://dennis-otto.github.io/repo-blueprint/kinds/electron-app.html) | Electron, TypeScript | Node's, the app in Electron, installers on each system | attested, self-updating installers |
| [Cloudflare Worker](https://dennis-otto.github.io/repo-blueprint/kinds/cloudflare-worker.html) | TypeScript, Wrangler | Biome, tsc, Vitest in workerd | Cloudflare, without a key in GitHub |
| [Container image](https://dennis-otto.github.io/repo-blueprint/kinds/container.html) | Alpine by digest | Hadolint, build, self-test | GHCR, multi-arch, with SBOM and provenance |
| [Repository without a build](https://dennis-otto.github.io/repo-blueprint/kinds/generic.html) | | text files, shell scripts | releases only |

Every kind starts with a working example and its tests, and has a page of its own on the website: what it gets, its checks, its delivery and the one line that copies it.

<!-- --8<-- [end:kinds] -->

![Repo Blueprint for GitHub repositories: ten kinds of projects with one standard, and a terminal with copier copy, the checks and bots that arrive, and copier update for every new release](docs/images/social-preview.webp)

## How a repository looks after itself

<!-- --8<-- [start:loop] -->

Every change, yours or a bot's, is a pull request that merges once every check passes, and the release bot makes a signed release of what reaches `main`; three bots keep the repository current on their own. In the pictures, blue is the blueprint and its bots, orange is you and what is yours, and green is what comes out.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/how-a-repository-looks-after-itself.dark.svg">
  <img src="docs/images/diagrams/how-a-repository-looks-after-itself.svg" alt="How a repository looks after itself: copier copy makes a repository from the blueprint. Every change, yours or a bot's, is a pull request that merges once every check passes, and the release bot makes a signed release of what reaches main. Renovate, the blueprint bot and the settings bot keep the repository current on their own.">
</picture>

Every repository's website shows all of it on the page *Automation*, written from the workflows at every build: what each one does and what starts it, which checks a pull request needs, and which workflows hold a secret.

<!-- --8<-- [end:loop] -->

## What a new repository gets

Each group has a page of its own with the details.

### [Checks and the PR coach](docs/features/checks.md)

- **Checks:** `scripts/check.sh` runs the tests with full coverage, the types, the lint and the packaging, the same locally and in the CI.
- **Lint:** The workflows, the license of every file, the Markdown, and the spelling and style of the changed documents.
- **Coverage:** The report of a pull request compares the coverage of each file with that of `main`.
- **Fast checks:** A scanner runs only in the pull requests that change what it reads, and the rest of the scans every week.
- <a id="the-pr-coach"></a>**PR coach:** Failed checks and unsigned commits say what is wrong, why that matters and how to fix it, in one comment following every push, also on forks.

### [Fix bot and self-healing](docs/features/self-healing.md)

- **Fix bot:** A failing check fixes what it can: a stale lock file, a title's form, a missing changelog entry; weekly on `main` too, and on a fork's branch at a maintainer's `/fix`.
- **Flaky tests:** Failed test jobs run once more, unless their step can't pass again; one passing then is reported in one issue.
- **Cancelled checks and failed releases:** A required check that a late run or its time limit cancelled starts again, as do the failed jobs of a release that failed for a moment.
- **Renovate updates:** The AI engine fixes one that fails in the code; the fix merges itself.
- **Bot health:** A bot that fails on `main` tries once more where that helps, else keeps one issue per workflow open, unless the workflow keeps its own.

### [Mutation tests, fuzzing and property tests](docs/features/tests.md)

- **Mutation tests:** Every week, thousands of small changes of the code show which the tests don't notice.
- **Fuzzing:** A Python package or a GitHub Action fuzzes every target in `fuzz/`, in pull requests and every week.
- **Property tests:** Python and Home Assistant projects run them every night with new random inputs.

### [Releases and security](docs/features/releases.md)

- **Releases:** A pull request with the next version and its changelog, and signed releases with provenance and SBOMs.
- **Security:** CodeQL, OpenSSF Scorecard, the review of the dependencies and the scanners of each kind of project.
- **App Store:** A Nextcloud app registers its id with its certificate, once, by hand.

### [Dependencies and updates](docs/features/updates.md)

- **Dependencies:** Renovate updates the dependencies a few times a day, as the release app of the owner.
- **Updates:** Within a day of every release of the blueprint, and weekly, the blueprint bot opens a `copier update` pull request.
- **Upstream:** A Nextcloud app gets a pull request that raises `max-version` once a new major version of Nextcloud passes every check.

### [Bots, their cost and the dashboard](docs/features/bots.md)

- **Issues:** The issue assistant, an AI that only reads, analyses every new issue, labels it and finds duplicates.
- **Welcome:** A person's first pull request gets a comment with what helps it along.
- **Area labels:** Every pull request gets the labels of the areas whose files it changes.
- **Branches:** The branch bot brings pull requests that wait for auto-merge up to date, one at a time.
- **Replaced commits:** Runs of a replaced commit give their runner back.
- **Clean-up:** Every week, merged branches and the caches of closed pull requests go.
- **Dashboard:** One page shows each repository, its blueprint release and checks, also [other owners' copies](https://dennis-otto.github.io/repo-blueprint/dashboard/); the topic `repo-blueprint-unlisted` hides yours.

### [Website, diagrams and screenshots](docs/features/website.md)

- **Website:** The documentation in `docs/` as a website with search and a light and a dark theme, in English and German.
- **Diagrams:** Every diagram is a picture of its Mermaid source, so that the GitHub app shows it too.
- **Screenshots:** A bot renews the pictures of the project only when a change shows, and frames each change in red.

### [Settings as code](docs/features/settings.md)

- **Settings:** Merges, rulesets, security, Actions, environments, variables and labels in `.github/repository.toml`, which the settings bot applies.

### [Community and development](docs/features/development.md)

- **Community:** README, contributing guide, code of conduct, security policy and the security design of the software.
- **Development:** A dev container for VS Code and Codespaces, and a hook that runs the checks before every push.
- **Coding agents:** The rules of the repository for Claude Code, Codex, GitHub Copilot and Cursor, in `AGENTS.md`.
- **Tools:** `scripts/check.sh`, `scripts/diagrams.sh`, `scripts/markdownlint.sh` and `scripts/social-preview.sh`, alike in every repository.

## Set up a repository

What a person does once: the release app of the account and its defaults, the secrets and the delivery of each repository, and the way an existing repository takes the blueprint. [The guide](https://dennis-otto.github.io/repo-blueprint/guide.html#set-up-a-repository) walks through each of them.

## How the blueprint works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/the-path-of-a-release.dark.svg">
  <img src="docs/images/diagrams/the-path-of-a-release.svg" alt="The path of a release of the blueprint: A pull request merges into main of the blueprint, and the Release workflow keeps the release pull request with the next version. Its merge, by the release bot once a day, publishes the release with a signed tag and verifies it. The Rollout workflow then starts the blueprint bot of every repository that takes the blueprint. Each bot verifies the release, runs copier update and keeps one update pull request as the release app, so that the checks of the repository run. Without conflicts it merges itself once they pass; with conflicts, or with BLUEPRINT_AUTOMERGE set to off, it waits for the maintainer. The dashboard shows the release of the blueprint that each repository is on.">
</picture>

[The architecture](https://dennis-otto.github.io/repo-blueprint/architecture.html) shows how the blueprint is built, from `copier.yml` and `template/` to the workflows and tests that it shares with every repository, and the path of a release to each. The reference describes [every question of Copier](https://dennis-otto.github.io/repo-blueprint/reference/questions.html) and [every variable and secret](https://dennis-otto.github.io/repo-blueprint/reference/variables.html), written by `reference.py` from their sources, so that they can't drift. When something is unclear or doesn't work, see [the questions and answers](https://dennis-otto.github.io/repo-blueprint/faq.html) and [the troubleshooting](https://dennis-otto.github.io/repo-blueprint/troubleshooting.html).

Where the blueprint is heading: [the roadmap](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/roadmap.md). What it protects and trusts: [its security design](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/security.md).

Contributions are welcome: see [CONTRIBUTING.md](https://github.com/Dennis-Otto/repo-blueprint/blob/main/CONTRIBUTING.md). Questions and problems: [SUPPORT.md](https://github.com/Dennis-Otto/repo-blueprint/blob/main/SUPPORT.md). Report vulnerabilities privately, as [SECURITY.md](https://github.com/Dennis-Otto/repo-blueprint/blob/main/SECURITY.md) describes.

## License

[MIT No Attribution](https://github.com/Dennis-Otto/repo-blueprint/blob/main/LICENSE): repositories made from the blueprint owe it nothing, not even a notice. Every file names its license in the machine-readable form of [REUSE](https://reuse.software).
