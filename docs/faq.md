---
description: "Answers to the common questions about Repo Blueprint: your own account or organization, the AI of the issue assistant, updates that merge themselves, private repositories and the cost of Actions, the files a project may change, a second maintainer, another name or owner of the repository, and how to leave the blueprint."
---

# Questions and answers

The questions that come up most when a repository takes the blueprint. What to do when something doesn't work is on the page [Troubleshooting](troubleshooting.md), every question of Copier and every variable and secret in the [reference](reference/questions.md).

## Is the blueprint for my one small project?

Yes, when you want its tests, its releases and its updates to look after themselves: a repository of the blueprint is made for one maintainer with little time. You answer a few questions, run one command, confirm one page for the app that your bots act as, and from then on you review and merge pull requests, as [the walkthrough](own-account.md) shows. You need to know none of the tools before.

- **What you see:** more than 30 workflows in the tab *Actions*, and pull requests of bots, most of which merge themselves once their checks pass.
- **What it costs:** nothing for a public repository. A [private one](#can-a-repository-be-private-and-what-does-it-cost) uses the minutes of your plan, and on GitHub Free it lacks a good part.
- **What it asks of you:** changes as pull requests, also your own, and commits that are [signed](troubleshooting.md#a-commit-has-no-verified-signature). Your code stays yours, every file can be changed, and [you can leave](#how-do-i-leave-the-blueprint) by deleting one file.

No, when you want a copy of a few files and nothing after it, or no app of your own: [the comparison](compare.md#where-another-tool-fits-better) says which tool fits better.

## What do the words mean?

- **Copier** makes a new repository from a template and asks you the questions of it. Later it merges the changes of the template into your files.
- **The release app** is a GitHub App that belongs to you alone. Your bots act as it, because the token of a workflow may not do what they need ([why](#why-do-the-bots-need-a-release-app)).
- **Renovate** looks for new versions of your dependencies and opens a pull request for each.
- **A ruleset** is GitHub's rule for a branch or a tag, such as *only pull requests whose checks pass reach `main`*.
- **An environment** is where GitHub keeps a secret for the few jobs that may use it.
- **An SBOM** lists everything that a release contains, with its versions, so that a scanner can tell whether a known vulnerability is in it. An **OpenVEX** document says which of these findings don't affect the release, and why.
- **Provenance** is a signed statement of which workflow built a file, and from which commit. **SLSA Build Level 3** asks that this build runs on its own, where nothing else can reach its signature.
- **A fragment** is a small file in `changelog.d/` with the changelog entry of one pull request.

## Does the blueprint work for my own account or organization?

Yes, for every account and organization on GitHub. A repository made from it names nothing of the blueprint's owner but the links to the blueprint, and every bot acts as an app of yours. You bring two things: a **release app**, once for all of your repositories, which the checklist helps you register, and **your defaults** in Copier's settings file, so that each new repository asks only what is new. Renovate runs in a workflow of each repository or as the Mend Renovate app, by the answer [`renovate_runner`](reference/questions.md#renovate_runner). The page [Your own account](own-account.md) walks through every step, from the copy to a checklist without a cross.

## Why do the bots need a release app?

What a workflow does with the token that GitHub gives it, `GITHUB_TOKEN`, starts no other workflow: a release or update pull request that it opened would run no checks, and a merge with it would start no release. The bots act as a GitHub App of yours instead, whose token starts the checks, may change workflows and creates the release tags, which only this app may create. Only the owner of an app has its private key, so the blueprint can't lend its own. Until the app is there, the bots say in their summary what is missing, rather than fail at a token.

## How do I switch the AI of the issue assistant off?

Change the answer [`issue_assistant_ai`](reference/questions.md#issue_assistant_ai) and merge [the pull request](#how-do-i-change-an-answer-later) that the command opens:

```sh
python3 .github/blueprint.py answer issue_assistant_ai=false
```

The settings bot then sets the variable [`ISSUE_ASSISTANT_AI`](reference/variables.md#issue_assistant_ai) to `off`, the environment `issue-assistant` asks for no secret, and `SUPPORT.md` tells reporters that no AI reads their issues. Labels, reminders, closing with the release and the commands of the maintainer work as before. Deleting the secret `CLAUDE_CODE_OAUTH_TOKEN` stops the AI at once as well, but the checklist then asks for it again. `issue_assistant_ai=true` turns the AI on later. The README is yours, so the update leaves the badge of the issue assistant in it: take out its line `[![issues: triaged by issue assistant](…)](https://dennis-otto.github.io/issue-assistant/)` by hand, and copy it back from the [README of the issue assistant](https://github.com/Dennis-Otto/issue-assistant#show-that-you-use-it) when you turn the AI on again.

## How do I stop the updates of the blueprint from merging themselves?

Set the repository variable [`BLUEPRINT_AUTOMERGE`](reference/variables.md#blueprint_automerge) to `off`: every update of the blueprint then waits for you, with its notes and the files it changes in its description. Set it in `[variables]` of `.github/repository.project.toml`, which the settings bot applies, or under *Settings → Secrets and variables → Actions → Variables*. To let them merge themselves again, set it to `on` there, or delete the variable on GitHub, with `gh variable delete BLUEPRINT_AUTOMERGE` or on that page: the settings bot sets variables but never deletes one, so a line removed from the file leaves `off` in place. An update with conflicts always waits, and so does one whose auto-merge you switched off, which stays off.

The other bots that merge their own pull requests have switches of their own:

- **The upstream bot of a Nextcloud app** waits with [`UPSTREAM_AUTOMERGE`](reference/variables.md#upstream_automerge) set to `off`.
- **Renovate** merges what the rules of `.github/renovate.json5` let it, which a rule with `"automerge": false` stops for the packages that it names; the weekly refresh of the lock files merges by itself only from versions at least a week old, and that of Composer merges by itself with versions of any age, as nothing dates them ([decision 0174](decisions/0174-the-refresh-of-composer-merges-by-itself-with-versions-of-any-age.md)).

## How soon does a release of the blueprint arrive?

In a repository of the release app of the blueprint's owner, within minutes: the Rollout starts its blueprint bot right after the release. In every other one, such as one of another owner, within a day: the nightly look of the bot-health bot starts the blueprint bot once the blueprint has a newer release than `.copier-answers.yml` names and the pull request of the bot doesn't bring it yet. The bot also runs every week. For a release that can't wait, start it by hand, with `gh workflow run blueprint-update.yml` or under *Actions → Blueprint update*.

## Can a repository be private, and what does it cost?

Yes: `python3 .github/blueprint.py create --private` creates a private repository. Public repositories run GitHub Actions for free. A private one on GitHub Free has 2,000 minutes a month, and GitHub rounds every job up to a whole minute:

- **The schedules** and the runs that they start come to about 20 runs a day, about 600 a month.
- **Renovate as a workflow of the repository** (`renovate_runner` is `self`) is due twelve times a day, one to two minutes each time, with a short run of the bot-health bot after it: up to about 1,000 minutes a month more, though GitHub starts only a part of them. Answer `mend` for a private repository on GitHub Free: the [Mend Renovate app](https://github.com/apps/renovate) uses none of your minutes.
- **The checks of the pull requests** cost more than the schedules, which is why the blueprint runs a check only where it can change a result and keeps the jobs few (decisions [0009](decisions/0009-run-a-check-only-where-it-can-change-a-result.md) and [0027](decisions/0027-few-jobs-that-each-run-several-checks.md)).

Some of what the blueprint turns on is free only for public repositories, and the blueprint makes do without it ([decision 0082](decisions/0082-a-private-repository-passes-its-checks-without-what-its-plan-lacks.md)):

| Part | Public | Private, Free | Private, Pro or Team | With Code Security |
| --- | --- | --- | --- | --- |
| Actions | free | 2,000 minutes | 3,000 minutes | by the plan |
| Rulesets for `main` | yes | no | yes | yes |
| Auto-merge | yes | no | yes | yes |
| Website | Pages | artifact | Pages | Pages |
| Code scanning | yes | no (CodeQL skipped) | no (CodeQL skipped) | yes |
| Dependency review | yes | OSV-Scanner | OSV-Scanner | yes |
| Secret scanning | yes | gitleaks | gitleaks | with Secret Protection |
| Private reports of vulnerabilities | yes | no | no | no |

GitHub Code Security and GitHub Secret Protection are for organizations on GitHub Team or Enterprise. Without them, every required check still runs and passes where nothing is wrong:

- **`settings apply`** reads whether the repository is private and has GitHub Code Security. Without it, it sets the variables [`CODE_SCANNING`](reference/variables.md#code_scanning) and [`DEPENDENCY_REVIEW`](reference/variables.md#dependency_review) to `off`, and the ruleset of `main` no longer waits for an analysis of code scanning. What GitHub doesn't offer the repository, such as the rulesets, auto-merge and GitHub Pages on GitHub Free, or the private reports of vulnerabilities and the approval of the runs of a fork, which are for public repositories alone, it names as a notice, which fails nothing; it sets them once the repository is public or on a plan that has them, and sets the variables back to `on`.
- **CodeQL** doesn't analyze: its terms allow it on private code only with GitHub Code Security or Advanced Security. The check *codeql* passes with a notice that says so, so the required checks stay as they are.
- **zizmor** fails on each finding, with an annotation at its line; **OSV-Scanner** keeps its findings in its check. The **Scorecard** is skipped, since its action supports a private repository only with Code Security.
- **The dependency review** leaves the vulnerabilities to the check *osv-scanner (pull request)*, which compares the lock files of the pull request with those of its base. The licenses of new dependencies go unchecked.
- **The website** of every run on `main` is, on GitHub Free, the artifact `website`, as that of a pull request is.
- **Secret scanning** is the check *gitleaks* of every pull request; GitHub's push protection, which stops a secret before it is pushed, is missing.
- **Environments** and their secrets, which the release and the bots use, work on GitHub Free too: GitHub takes them from `settings apply` for a private repository, although its documentation names them only from GitHub Pro on.

On GitHub Free nothing protects `main`: a push goes past the checks, so keep to pull requests. `python3 .github/blueprint.py checklist` shows a private repository's step *GitHub Code Security on*.

## Which files may a project change?

Every file, and each change survives the updates:

- **The files of the project,** such as the README, the changelog, the code, the tests, the manifests and the pages of the website, are never overwritten by an update, and one that you delete, such as a file of the sample code, stays deleted. The [reference](reference/questions.md#the-files-of-a-project) lists their patterns, from `_skip_if_exists` of `copier.yml`.
- **The files of the blueprint,** such as the workflows and `scripts/check.sh`, take the changes of each update: `copier update` merges them with the changes of the repository, line by line, and marks a conflict only where both changed the same lines.

So that updates rarely conflict, a project adds its own beside the blueprint's files rather than in them. Every update keeps these places:

- **Settings:** `.github/repository.project.toml`.
- **Checks:** `scripts/check-project.sh`, and for the built website `scripts/check-site.sh`; their explanations in `.github/checks.project.toml`.
- **Workflows:** files of their own in `.github/workflows/`.
- **Notes for coding agents:** `.github/agents.project.md`.
- **Hosts and files of the issue assistant:** `.github/issue-assistant/config.project.toml`.
- **Answers of OpenSSF Best Practices:** `.github/bestpractices.project.toml`, never `.bestpractices.json`.
- **Your words in a page of the blueprint,** between the two marked lines of a part of it:
  - your requirements, checks, website and releases at the end of `## Requirements for changes`, in `## Checks`, at the end of `## Website` and in `## Releases` in `CONTRIBUTING.md`
  - your support and your issues below the first paragraphs and above the list of `SUPPORT.md`
  - your security in `SECURITY.md`, and [further maintainers](#how-do-i-maintain-the-repository-with-a-second-person) and your decisions in `GOVERNANCE.md`
- **Files that only you ignore:** between the two marked lines of `.gitignore`.
- **A finding of zizmor that you accept:** at the line of its workflow, with `# zizmor: ignore[<audit>]` and the reason, never in `.github/zizmor.yml`.

[What belongs to a project](features/updates.md#what-belongs-to-a-project) says more about each. A fix that every repository needs belongs in the blueprint, whose next release brings it to all of them.

A pull request hears about this when it happens. The check *lint* annotates each changed file of the blueprint, as `.github/blueprint/owned.txt` lists them, and the report of the PR coach names them with the places above, links a new issue in the blueprint filled in with the files and adds the label `blueprint-file`. It stays a notice and fails nothing, since such a change can be right; set the repository variable [`BLUEPRINT_OWNERSHIP`](reference/variables.md#blueprint_ownership) to `fail` to make it a failure. The update of the blueprint and the pull requests of the other bots get no notice.

## How do I change an answer later?

With one command in the folder of the repository, such as for the topics:

```sh
python3 .github/blueprint.py answer 'topics=python, pypi, cli'
```

It opens a pull request with the change and brings you back to your branch; merge it once its checks are green. The settings bot then applies what the answer changes in `.github/repository.toml`, such as a variable or the topics.

- **What stays:** every other answer, and the release of the blueprint that the repository is on. A file of the project that you deleted, such as one of the sample code, stays deleted.
- **What it needs:** uv, pipx or a Copier of your own, GitHub CLI, and a key that signs your commits, as [the troubleshooting](troubleshooting.md#a-commit-has-no-verified-signature) sets it up. It checks them first and changes nothing while one is missing.
- **A conflict** stops it before the commit, and it names the files and the commands that are left.
- **On Windows,** `copier update` by hand fails with `[WinError 206]` in a large repository, with some 600 files of its own or more. The command works there too: it keeps the files of the project aside while Copier runs, and brings them back however it ends.
- **Several answers at once** go into one pull request, each as `name=value`; [the reference](reference/questions.md) explains the names.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/how-an-answer-changes.dark.svg">
  <img src="images/diagrams/how-an-answer-changes.svg" alt="How an answer changes: You run python3 .github/blueprint.py answer with the new answer, such as the topics or, after a move, the owner. The command checks what it needs, starts a branch at the main of GitHub and has Copier update the repository on the release that it is on. Then it does what a person would have to see in the diff: a file of the sample that you deleted stays deleted, your code stays when the sample goes, and the addresses in your files follow another owner or name. A conflict stops it before the commit, with the files and the commands that are left. Otherwise it commits, signed, pushes and opens the pull request. You merge it once its checks are green, and the settings bot applies what the answer changes in the settings.">
</picture>

`--dry-run` shows the commands that it runs. By hand, or on a release of the blueprint that has no `answer` yet, they are:

```sh
git fetch origin main
git switch --force-create change-the-answers FETCH_HEAD
uvx --from copier==9.19.1 copier update --defaults --vcs-ref=:current: --data 'topics=python, pypi, cli'
git add --all
git commit --signoff --message 'chore: change the answers of the blueprint'
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push --set-upstream origin HEAD
gh pr create --fill
```

With pipx in place of uv, the Copier line starts `pipx run --spec copier==9.19.1 copier update`, and with a Copier of your own, `copier update`. Copier writes the files of the sample that you deleted anew, so look at `git status` before `git add` and delete them again. Without `commit.gpgsign`, add `--gpg-sign` to the commit.

## My code replaced the sample: how do I stop the updates from treating it as the sample?

Answer no to [`sample_code`](reference/questions.md#sample_code), and merge the pull request:

```sh
python3 .github/blueprint.py answer sample_code=false
```

Copier deletes each file that only the sample brought, such as `docs/index.md` and your own code in `src/`, because the new answer no longer renders it, and the command takes each one back. The pull request changes only `.copier-answers.yml` and the pages that speak of the sample, such as `CONTRIBUTING.md`. From then on the files are yours alone, and no update of the blueprint touches them.

## How do I maintain the repository with a second person?

1. **Invite them** on GitHub, under *Settings → Collaborators*, after the review that `GOVERNANCE.md` of your repository asks for. In the repository of a personal account, a collaborator pushes branches, reviews and merges, and only you change the settings and the secrets. An organization gives a role of your choice, up to administrator.
2. **Name them** in `GOVERNANCE.md`, between the two marked lines below the table of the maintainers, which every update keeps, such as `- **[@octocat](https://github.com/octocat)**, maintainer: reviews and merges`.
3. **Ask for each other's review,** if you want one, with `required_approvals = 1` under `[branch]` of `.github/repository.project.toml`. Every pull request of a person then waits for the approval of another one, also while that one is away; those of the bots merge without it, as [the settings](features/settings.md) say.

## How do I rename the repository, or move it to another owner?

GitHub leads links and git from the old address to the new one, but not the visitors of the website on GitHub Pages, and the settings, the badges and the release app still belong to the old one.

1. **Rename or transfer it** on GitHub, under *Settings → General*, and point your clone at it: `git remote set-url origin https://github.com/NEW-OWNER/NEW-NAME.git`.
2. **Change the answers** and merge the pull request: `python3 .github/blueprint.py answer owner=NEW-OWNER` for another owner, `project_slug=NEW-NAME` for another name, or both at once. The pull request also moves the address of the website, and that of the repository in your own files, such as the badges of the README; the changelog stays as it was written.
3. **Give another owner a release app of their own.** A private app works only for the account that owns it, so the answer takes the old one out, and no release goes out until there is another. On `main`, `python3 .github/blueprint.py app register` makes one, and `app connect --key-file FILE` takes one that the owner has already, as [the walkthrough](own-account.md#3-register-the-release-app) shows.
4. **Apply the settings** as an administrator, on `main`: `python3 .github/blueprint.py settings apply`, then `checklist`.
5. **Tell the registries.** PyPI and npm publish only from the repository that the trusted publisher names, so add the new one there before the next release. The images of a container go to `ghcr.io` under the new owner, and the old ones stay with the old one.

## A workflow of mine can't be started (404)

When `gh workflow run` answers `HTTP 404: workflow … not found on the default branch` for a workflow whose file is on `main`, GitHub hasn't registered it, and then not even its schedule starts it. A run registers its workflow, and a push that changes its file does; the first push of a new repository may register none ([#652](https://github.com/Dennis-Otto/repo-blueprint/issues/652)), so a workflow that only a schedule, a release or a person starts can stay unknown, such as the blueprint bot, which the Rollout then can't start. `python3 .github/blueprint.py checklist` names each one, and in the folder of the repository, run:

```sh
python3 .github/blueprint.py workflows register
```

It opens a pull request with one commit that GitHub signs, which adds a comment to the end of each workflow that GitHub doesn't know. Merge it once its checks are green: the merge is a push that changes them, which registers them. Then run the command again, and it opens the pull request that takes the comments out, so that the files are the blueprint's once more. `create` does the first step by itself when GitHub still doesn't know a workflow a minute after its push ([guide](guide.md#what-create-checks-after-its-push)).

## How do I leave the blueprint?

Delete `.github/workflows/blueprint-update.yml`, and no update of the blueprint comes any more; the Rollout of the blueprint leaves a repository without the blueprint bot out, and no pull request hears any more that a file belongs to the blueprint. Everything else stays and works as it is, since it is a file of your repository: the workflows, the checks, the settings as code with `.github/blueprint.py` and the other bots. The license of the blueprint, [MIT No Attribution](https://github.com/Dennis-Otto/repo-blueprint/blob/main/LICENSE), asks nothing of what you keep, not even a notice. Keep `.copier-answers.yml` if you might come back: `copier update` starts from the release that it names.

To pause the updates rather than leave, set [`BLUEPRINT_AUTOMERGE`](reference/variables.md#blueprint_automerge) to `off` and leave the update pull request open; a newer release moves it on.
