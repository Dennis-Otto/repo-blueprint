# Guide

How to start a repository, the kinds of projects, what every repository gets, and what a person sets up once.

## Start a repository

--8<-- "README.md:quick-start"

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-a-new-repository-starts.dark.svg">
  <img src="images/diagrams/how-a-new-repository-starts.svg" alt="How a new repository starts: copier copy writes the files of the project and runs no code of the blueprint. python3 .github/blueprint.py create, which every copy brings, makes the first commit on the branch main with a sign-off, creates the repository with gh repo create and pushes to it, applies the settings as code and shows the checklist. You take the steps that only a person can take, such as the release app and the secrets, and then the checks and the bots run.">
</picture>

### What create checks first

`create` starts with a preflight, which only asks and changes nothing:

- **Your tools:** Python 3.12 or later, GitHub CLI 2.48 or later, and Git with the name and the email address of the first commit.
- **Your sign-in:** GitHub CLI with the scopes `repo` and `workflow`, and `read:org` for an organization.
- **The repository:** an owner where your account may create it, and a name that GitHub doesn't have yet.
- **Your signature:** whether Git signs every commit, which `main` asks for after the first one.
- **The name of a package** that goes to PyPI or npm: whether somebody has it there already.

A finding marked with ✘ stops `create` before anything is made and names the command that fixes it, such as `gh auth refresh --hostname github.com --scopes workflow`. One marked with · only warns, such as the taken name of a package or a Git that signs no commit: [set up a key](troubleshooting.md#a-commit-has-no-verified-signature), once. [The troubleshooting](troubleshooting.md#create-stops-at-its-preflight) explains each finding.

- **The preflight alone:** `python3 .github/blueprint.py doctor`. `create --dry-run` prints the preflight and the commands, and runs none.
- **A run that stopped midway,** at the push or at the settings: run `create` again. In a folder whose `origin` pushes to the repository on GitHub, it goes on from the first step that is left. It refuses a folder that pushes to another repository.
- **The branch:** every workflow runs on `main`, so `settings check` names a repository whose default branch has another name.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-create-checks-first-and-goes-on-where-it-stopped.dark.svg">
  <img src="images/diagrams/how-create-checks-first-and-goes-on-where-it-stopped.svg" alt="How create checks first and goes on where it stopped: python3 .github/blueprint.py create starts with its preflight, which only asks: Python, Git and the identity of the first commit, the GitHub CLI and its sign-in with the scopes repo and workflow, the owner and the name. A finding marked with ✘ stops it before anything is made and names the command that fixes it; python3 .github/blueprint.py doctor shows the same alone. A new copy then gets git init, its first commit and gh repo create with the push. A folder whose origin pushes to the repository on GitHub already, from a run that stopped midway, gets only the push when GitHub has no branch main yet. Both end with settings apply and the checklist.">
</picture>

### What create checks after its push

GitHub starts a workflow only once it has registered it, and the first push of a new repository may register none ([#652](https://github.com/Dennis-Otto/repo-blueprint/issues/652)). A run registers its workflow, so those that a push or a pull request starts come to be known by themselves. One that only a schedule, a release or a person starts can stay unknown, such as the blueprint bot: `gh workflow run` answers 404 for it, not even its schedule starts it, and the Rollout can't bring it a release.

So after its push, `create` asks GitHub for up to a minute whether it knows every workflow of `.github/workflows/`. For those that it doesn't, it runs this command, which repairs an older repository the same way:

```sh
python3 .github/blueprint.py workflows register
```

1. The command opens a pull request from the branch `bot/register-workflows` with one commit that GitHub signs. It adds a comment of three lines to the end of each unknown workflow.
2. Merge it: the merge is a push that changes these workflows, which registers them.
3. Run the command again, and it opens the pull request that takes the comments out, so that the files are the blueprint's again. While one of the two is open, it names that one.

The checklist names each workflow that GitHub doesn't know and each comment that is left. The check of the blueprint's files gives neither pull request a notice, since the branch is one of a bot.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-github-comes-to-know-every-workflow.dark.svg">
  <img src="images/diagrams/how-github-comes-to-know-every-workflow.svg" alt="How GitHub comes to know every workflow of a new repository: GitHub starts a workflow only once it has registered it, and the first push of a new repository may register none; a run registers its workflow, so those that only a schedule, a release or a person starts stay unknown. After its push, python3 .github/blueprint.py create asks GitHub for up to a minute whether it knows every workflow of .github/workflows/. For each that it doesn't, create runs python3 .github/blueprint.py workflows register, which opens a pull request of one commit that GitHub signs, with a comment at the end of each such workflow. Its merge is a push that changes them, which registers them. Run again, the command opens the pull request that takes the comments out, and the files are the blueprint's again. Then every workflow starts on its push, its schedule, its release or by hand.">
</picture>

## Kinds of projects

--8<-- "README.md:kinds"

## What a new repository gets

Each of these pages describes a group of what every repository gets: what runs, the files that run it and the details.

- [Checks and the PR coach](features/checks.md): What runs in every pull request and on `main`, how long it takes, and how a check that fails explains itself.
- [Fix bot and self-healing](features/self-healing.md): What a repository fixes by itself: the findings that a command can fix, tests that fail once, checks that stop, releases and bots that fail.
- [Mutation tests, fuzzing and property tests](features/tests.md): The tests beyond the checks of a pull request: whether the tests notice a change of the code, and inputs that nobody wrote down.
- [Releases and security](features/releases.md): How a change becomes a signed release, and the security checks of every repository.
- [Dependencies and updates](features/updates.md): How the dependencies and the files of the blueprint stay current, and which files belong to the project.
- [Bots, their cost and the dashboard](features/bots.md): The bots of issues and pull requests, what starts them and what they cost, and the dashboard of every repository.
- [Website, diagrams and screenshots](features/website.md): The website of the documentation, and the diagrams and screenshots that keep themselves current.
- [Settings as code](features/settings.md): The settings of a repository as a file that a pull request changes.
- [Community and development](features/development.md): The files of the community, the dev container and the rules for coding agents.

## Set up a repository

What a person does once: the release app of the account and its defaults, the secrets and the delivery of each repository, and the way an existing repository takes the blueprint.

### Your own account

The blueprint works for every account and organization on GitHub, and a repository made from it names nothing of the blueprint's owner but the links to the blueprint. Each owner brings two things of their own:

- **A release app,** once for all of their repositories. The bots act as a GitHub App of the owner: its token starts the checks of the release and update pull requests, may change workflows and creates the release tags, which the token of a job can't. Only the owner of an app has its private key, so the blueprint can't lend its own. Copy the blueprint with the question of the release app left empty, and after `create` one command registers it on your account or organization, with its name and permissions filled in and without a webhook:

  ```sh
  python3 .github/blueprint.py app register
  ```

  You confirm one page on GitHub. The command sets the private key, which no file holds, and opens the pull request that names the app in `.github/repository.toml`, where only it may create release tags; you install the app and merge the pull request, as [the walkthrough](own-account.md#3-register-the-release-app) shows. `app connect --key-file FILE` does the same for an app that exists, such as for a further repository. Until then every bot that acts as the app checks for it first and says in its summary what is missing, the variable or the private key, rather than fail at a token: a bot whose work is what the app does, such as the blueprint bot, the settings bot or Renovate, fails, and one that only helps a pull request along, such as the fix bot or the branch bot, warns and goes on without it.
- **Your defaults,** so that every new repository asks only what is new. Copier's [settings file](https://copier.readthedocs.io/en/stable/settings/) takes the answers that stay the same, on Windows in `%LOCALAPPDATA%\copier\settings.yml` and on macOS in `~/Library/Application Support/copier/settings.yml`:

  ```yaml
  # ~/.config/copier/settings.yml, or the file that COPIER_SETTINGS_PATH names
  defaults:
    owner: octo-org
    author: Octo Org
    release_app: octo-org-release-automation
    release_app_client_id: Iv23liExample
    release_app_id: "123456"
  ```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-an-owner-gets-a-release-app.dark.svg">
  <img src="images/diagrams/how-an-owner-gets-a-release-app.svg" alt="How an owner gets a release app: You copy the blueprint with the question of the release app left empty. python3 .github/blueprint.py app register registers the app on your account or organization: you confirm one page, it sets the private key, and it opens the pull request that names the app. You install the app and merge the pull request. Then settings apply sets the variables and the ruleset of the release tags, and the bots run as your app; until then each bot that acts as it says in its summary what is missing.">
</picture>

Two more answers decide what runs for you, and the page [Your own account](https://dennis-otto.github.io/repo-blueprint/own-account.html) walks through every step:

- **Renovate,** by the answer `renovate_runner`. The blueprint's owner keeps `hub`, the Renovate workflow of the blueprint, which runs it for each of the owner's repositories. Every other owner gets `self`: `.github/workflows/renovate.yml`, the same workflow with the same Renovate, pinned by its digest, which runs it every two hours as the release app, with a token for that repository alone, and names the bot user of the app as the author of its commits. In a pull request that changes the rules or a lock file, its check *renovate rules* shows whether Renovate accepts the rules and reads every file, and explains a failure through the PR coach, as every other check does. With `mend`, the owner installs the [Mend Renovate app](https://github.com/apps/renovate) instead, which comes at every push and needs no workflow. Every way reads the same rules, and `checklist` ticks Renovate off once it has opened a pull request.
- **The AI of the issue assistant,** by the answer `issue_assistant_ai`: without it, the variable `ISSUE_ASSISTANT_AI` is `off`, the environment `issue-assistant` asks for no secret, `SUPPORT.md` says that no AI reads the issues, and the README of a new repository shows no badge of the issue assistant; labels, reminders, closing and the commands of the maintainer go on, and the checklist passes without a token of Claude.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/who-runs-renovate.dark.svg">
  <img src="images/diagrams/who-runs-renovate.svg" alt="Who runs Renovate: The answer renovate_runner decides who runs Renovate for a repository. The blueprint's owner keeps the hub, the Renovate workflow of the blueprint, which runs it for each of the owner's repositories on which the release app is installed. Every other owner gets a Renovate workflow in the repository itself, which runs it every two hours as the release app, for that repository alone, with the same Renovate and the same rules; or installs the Mend Renovate app, which needs no workflow and comes at every push. Each way reads the rules of .github/renovate.json5 and opens the updates as pull requests, whose checks decide whether they merge.">
</picture>

### Once per repository

- **The release app** of the owner opens the release and update pull requests, so that their checks run. Register it once for the account, as [your own account](#your-own-account) shows, install it on the repository, and set its private key as the secret `RELEASE_AUTOMATION_PRIVATE_KEY` of the environment `release`.
- **Its permissions:** `app register` fills them in, *Actions*, *Administration*, *Commit statuses*, *Contents*, *Dependabot alerts*, *Issues*, *Pages*, *Pull requests*, *Variables* and *Workflows* (read and write), and *Checks* and *Environments* (read). With them the settings bot applies the settings as code, Renovate updates the dependencies, and the Rollout starts the blueprint bot after a release. The Release workflow closes the Dependabot alerts of the advisories that an `osv-scanner.toml` accepts.
- **Narrower tokens:** no bot gets all of these permissions at once ([decision 0075](decisions/0075-the-settings-bot-asks-for-only-what-it-needs-and-environments-bind-administrators.md)).
  - Renovate gets a token without *Administration*.
  - The settings bot gets one with only *Administration*, *Issues*, *Pages* and *Variables* (read and write) and *Actions*, *Contents* and *Environments* (read), which can neither push a commit nor change a workflow. GitHub refuses that token to an app that lacks one of them, and the summary of the run says which permissions to grant.
- **The settings app** is optional: a second app that takes the administration over, so that the release app can give it up. [Your own account](own-account.md#8-the-settings-app-optional) sets it up.
- **Release tags:** the release workflow creates every release tag with the app, and the ruleset *Release tag creation* lets nobody else create one. The variables `RELEASE_APP`, `RELEASE_AUTOMATION_CLIENT_ID` and `RELEASE_AUTOMATION_APP_ID` in `.github/repository.toml` name the app, from the answers `release_app`, `release_app_client_id` and `release_app_id`. A project with another app than its answers name sets them in `.github/repository.project.toml`.
- **The issue assistant** needs `CLAUDE_CODE_OAUTH_TOKEN` in the environment `issue-assistant`, unless the answer `issue_assistant_ai` switched its AI off.
- **Delivery:** what the kind of project needs once, on its own page and in the checklist:
  - a [Python package](kinds/python-package.md#once-by-hand): trusted publishing on PyPI
  - a [Node package](kinds/node-package.md#once-by-hand): trusted publishing on npm
  - a [Nextcloud app](kinds/nextcloud-app.md#once-by-hand): its certificate and its registration in the App Store
  - a [Home Assistant integration](kinds/home-assistant.md#once-by-hand): its submission to HACS
  - a [container](kinds/container.md#once-by-hand): the package of its image made public, after the first release
  - a [Cloudflare Worker](kinds/cloudflare-worker.md#once-by-hand): the Worker created with a first deploy, and its repository connected with Workers Builds
  - a [Chrome extension](kinds/chrome-extension.md#once-by-hand): the first version uploaded by hand, and the sign-in to Google without a stored secret
  - an [Electron app](kinds/electron-app.md#once-by-hand): an installer of the first release tried on each system
- **The social preview** and the entry on **OpenSSF Best Practices** have sections of their own below.

`python3 .github/blueprint.py checklist` shows which of these steps are done, and prints the `gh secret set` commands. You type the value into the prompt of the GitHub CLI, and it appears nowhere else.

### The social preview

The social preview is the picture that GitHub and chats show for a link to the repository. A new repository starts with a drawing of its kind of project in `.github/social-preview.html`, made from its answers, such as the `uses:` of an action, the `pip install` of a package or the entities of an integration ([decision 0127](decisions/0127-a-new-social-preview-draws-its-kind-of-project.md)).

1. Replace that panel, which `data-default-panel` marks, with the project itself: a screenshot of what it shows, or a faithful drawing of what it produces.
2. Render the picture with `bash scripts/social-preview.sh`.
3. Upload `.github/social-preview.png` under *Settings → General → Social preview*: no API of GitHub takes it.

The checklist names the steps until they are done. A picture that changes later needs another upload: the checklist's step *Social preview uploaded and current* compares the upload with the committed picture, byte for byte, and the nightly look of the bot-health bot keeps the issue *Upload the new social preview* open until GitHub shows it. A private repository waits with this until it is public, since GitHub shows the social preview only for a public one ([decision 0132](decisions/0132-the-bot-health-bot-asks-for-the-upload-of-a-new-social-preview.md)).

### OpenSSF Best Practices

[bestpractices.dev](https://www.bestpractices.dev/) gives a project a badge for the practices of the OpenSSF, and another for its OSPS Baseline. About 100 of the answers are in `.bestpractices.json` already, each with the file that shows it, since the blueprint guarantees them for the kind of project.

1. **Add the project** [on the site](https://www.bestpractices.dev/en/projects/new), with the URL of the repository.
2. **Take in the answers of the blueprint:** *Save (and continue) 🤖* fills them in on each level, but only for the questions that are still open.
3. **Answer the rest,** what only your software and your people can say, in `.github/bestpractices.project.toml`, a file of your project that no update touches: a table for each criterion, with its status and its justification, or with only the justification of one that `.bestpractices.json` answers. A step of `scripts/check.sh` checks the file.
4. **Add both badges** to the README, as the checklist shows.

From then on, change an answer in the files, not on the site. The weekly run of *Links* compares the public entry with them, and where they differ, it keeps the issue *The entry on bestpractices.dev differs from the answers of the repository* open. The issue gives a link for each level that fills in exactly what differs: open it while signed in, check the highlighted fields and save. [The page of the bots](features/bots.md#the-entry-on-bestpracticesdev) has the details.

The blueprint can't give these answers for you ([decision 0129](decisions/0129-the-blueprint-answers-what-it-guarantees-of-the-baseline-and-of-gold.md)):

- **Your people:** two-factor authentication of everybody with access (OSPS-AC-01.01, *secure_2FA*), a second person who approves each change of `main` (OSPS-QA-07.01, *two_person_review*), contributors of different organizations (*contributors_unassociated*) and a security review (*security_review*). Never claim a second reviewer for a project of one maintainer; a team requires one with `required_approvals` of `[branch]`, as [the settings](features/settings.md) show.
- **Your other repositories:** N/A for OSPS-QA-04.01 and OSPS-QA-04.02 when every release builds from this repository alone. Otherwise list the repositories whose code goes into a release, for example in the README, each with checks as strict as these.
- **Your files:** a copyright and a license statement in each source file (*copyright_per_file*, *license_per_file*), which `REUSE.toml` gives for every file at once instead; the coverage of the tests (*test_statement_coverage80*, *test_statement_coverage90*, *test_branch_coverage80*), which your project sets for the code that it measures; and a reproducible build (*build_reproducible*), N/A when nothing is built.

### An existing repository

An existing repository takes the blueprint on a branch, in one pull request:

1. **Copy the blueprint over it,** in its folder, with the answers that fit the repository, such as its description, topics and homepage as they are on GitHub, so that `settings apply` changes nothing there. `sample_code=false` leaves the sample code and tests of a new repository out:

   ```sh
   uvx --from copier==9.19.1 copier copy --overwrite --vcs-ref vX.Y.Z --data sample_code=false gh:Dennis-Otto/repo-blueprint .
   ```

   Copier takes a name of lowercase letters, digits and hyphens: rename a repository with another name first, and GitHub leads its old address to the new one. The files of the project (README, changelog, code, tests, manifests, labels, issue forms, icons) stay as they are.
2. **Look at the diff** of every file of the blueprint and put back what belongs to the project only: sections of SECURITY.md or CONTRIBUTING.md, rules of Renovate (in `.github/renovate.json5`), the hosts and files of the issue assistant (into `.github/issue-assistant/config.project.toml`), ignore rules. `copier update` keeps these changes from then on.
3. **Run `python3 .github/blueprint.py adopt`,** which writes what the files of the project still lack for the bots, and only that. `--dry-run` shows it first, and a second run finds nothing more.
   - **The version** of the latest release on GitHub, into `.release-please-manifest.json`, and into `version.txt` where the kind of project keeps its version there. It stops for a repository that has the tag of a version but no latest release, such as only a draft: name the version with `--version X.Y.Z`. A tag other than `v1.2.3`, as release-please writes it, gets a warning.
   - **The heading** `## Unreleased` above the first release of `CHANGELOG.md`.
   - **The labels of the bots** that `.github/labels.toml` lacks: those of the group `release` in the [`labels.toml` of the template](https://github.com/Dennis-Otto/repo-blueprint/blob/main/template/.github/labels.toml.jinja), `maintenance`, and `no-bot-fixes`, which keeps the fix bot away from a pull request.
   - **A list** of the workflows that the blueprint doesn't bring, for the next step. Before it writes, `adopt` checks that `origin` pushes to the repository of the answers, as the preflight of `create` does.
4. **Move the checks of the project alone,** such as its end-to-end tests, into `.github/repository.project.toml` and `scripts/check-project.sh`, with the patterns of the actions that its own workflows run, which `blueprint.py settings check` names. Keep or remove each workflow that `adopt` listed, and remove the scripts and tests that the blueprint replaces. A repository without `docs/` has no website until it writes `docs/index.md`; `mkdocs.yml` shows how German pages join it.
5. **Commit and open the pull request,** with `git commit -s -S`: `main` takes signed commits only once the settings are applied. Once its new checks pass, `blueprint.py settings apply` switches the required checks, the variables and the labels, and the pull request can merge. A classic branch protection of `main` from before, which `settings apply` names, keeps waiting for the old checks or an approval: remove it, since the rulesets protect `main` now.

The configuration of the checks belongs to the blueprint and looks for the code where a new project of the same kind has it. Every file it names comes with the blueprint, also without the sample code:

- **Nextcloud app:** the code in `lib/`, the PHPUnit tests in `tests/Unit/`. The blueprint brings `psalm.xml` and `phpunit.xml`, with the `tests/bootstrap.php` and `tests/stubs/` that they load.
- **Node package:** the code in `src/`, built into `dist/`, the tests in `test/`; the `npm test` of a new project runs `test/**/*.test.ts`. The blueprint brings `tsconfig.json` and `tsconfig.build.json`, which need `typescript` and `@types/node` in the `package.json` of the project, and `biome.jsonc`, whose step *Lint and format* runs once `@biomejs/biome` is there too.
- **Chrome extension:** as a Node package, with the code built into `extension/lib/`, and `extension/` with `manifest.json` and `_locales/`. `tsconfig.json` knows the DOM and `@types/chrome`. The step *Extension* needs `extension/manifest.json`, `store/permissions.json` and a `store/listing.<language>.md` for each language.
- **Electron app:** as a Node package, with the main process in `src/main/`, the preload script in `src/preload/` and the page in `src/renderer/`. The tests leave out the entries `src/**/index.ts` and `src/**/*.cts`, which the step *App* starts. That step and the check *installers* need `electron`, `electron-builder` and `playwright-core` in `package.json`, an `electron-builder.yml` and the `main` of `package.json`.
- **Cloudflare Worker:** the code in `src/`, with the main module that `wrangler.jsonc` (or `wrangler.json`, `wrangler.toml`) names, the tests in `test/**/*.test.ts`, run in workerd. The blueprint brings `vitest.config.ts`, `tsconfig.json` and `scripts/deploy-worker.sh`, the deploy command of Workers Builds. They need `wrangler`, `vitest`, `@vitest/coverage-istanbul` and `@cloudflare/vitest-plugin` in `package.json`, and the script `typecheck` as `wrangler types && tsc`.

The other kinds set these places in files of their own, such as `pyproject.toml`. What lies in `tests/` belongs to the project: the copy and every update add only the files that are missing there, so an app with its own bootstrap keeps it.
