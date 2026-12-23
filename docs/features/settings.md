# Settings as code

The settings of a repository as a file that a pull request changes.

The settings of the repository as code: merges, rulesets, security, Actions, environments, variables, labels, GitHub Pages, and every file of the community standards of GitHub; the settings bot applies them after every change and every week.

**How:** `.github/repository.toml` and `blueprint.py`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-settings-as-code.dark.svg">
  <img src="../images/diagrams/the-settings-as-code.svg" alt="The settings as code: The settings of a repository live in .github/repository.toml, with those of the project alone and the labels. blueprint.py settings apply, run by an administrator, and the settings bot, after every change and every week, make GitHub match them; settings check shows what differs.">
</picture>

`.github/repository.toml` holds the settings of a repository; `blueprint.py settings check` compares them with GitHub and `settings apply` makes GitHub match:

- **Repository:** squash merges with the title of the pull request, auto-merge, branch updates, deleted branches, signed-off web commits, no wiki or projects.
- **Security:** immutable releases, private vulnerability reporting, Dependabot alerts with the security updates of Renovate, secret scanning with push protection and with the generic patterns of private keys, connection strings and passwords.
- **Actions:** read-only tokens by default, no approvals of pull requests by workflows, actions pinned to commit hashes, only the actions of GitHub and those of the list in `[actions.selected]`, approval for the workflows of every outside contributor.
  - `settings check` follows every action that a workflow runs, also inside a composite action or a reusable workflow, and names each one that the list lacks. Until it is listed, `settings apply` only adds to the list on GitHub, so no workflow stops.
  - The check *lint* of every pull request does the same from the files alone: an update of an action that runs a new one in turn fails its pull request with the pattern to add, not the workflows after the merge.
  - A step that runs an image with `docker://` is an action too, which no pattern allows: `settings check` names it with the `docker run` that replaces it.
- **Event policy** ([decision 0138](../decisions/0138-an-event-policy-lets-the-bots-of-pull-requests-start-on-pull-request-target.md)): since 2 December 2026, GitHub blocks every workflow that starts on `pull_request_target` in a public repository, unless an Actions event policy allows it. The settings keep one, *Allow pull_request_target*, which lets exactly the workflows start on it that `pull_request_target` of `[actions]` lists. They need a token that writes, or the release app, also for a pull request of a fork, and run nothing of it, as [the page of the bots](bots.md#the-bots-of-pull-requests-from-forks) says.
  - `settings check` shows when the policy differs, also once a workflow changes its events, and names a workflow on `pull_request_target` that the list lacks, as the check *lint* does.
  - A project adds a workflow of its own in `.github/repository.project.toml`, or starts it on `pull_request`.
  - A private repository on GitHub Free gets no policies and needs none, as GitHub blocks nothing there: the run names it and fails nothing.
- **Rulesets:** *Protect main* (pull requests only, squashed, linear history, signed commits, every required check, no new alert of CodeQL of high or critical severity and none of zizmor, no deletion or force push), *Release tags* (`v*.*.*` never moves) and *Release tag creation* (only the release app, whose App ID `RELEASE_AUTOMATION_APP_ID` names, creates a `v*.*.*` tag, which the release workflow signs); for a GitHub Action (`PUBLISH_TO` is `github-action`) also *Major tag* (only the release app moves a tag such as `v1`, which the users of the action follow). A classic branch protection of `main`, which an existing repository may still have from before, is named with what it requires and the command that removes it, also as a step of the checklist; the settings never remove it themselves, as a person may have set it on purpose.
- **Reviews** ([decision 0157](../decisions/0157-the-reviews-of-main-bind-people-and-the-branch-bot-merges-the-bots-past-them.md)): *Protect main* asks for no review, which is right for one maintainer. A team sets `required_approvals` (0 to 10) and `code_owner_review` of `[branch]` in `.github/repository.project.toml`, which make the ruleset *Reviews of main*.
  - It asks for that many approvals of each change of a person, for the code owners of `.github/CODEOWNERS` where `code_owner_review` is true, and for a new approval after every push, by someone else than who pushed.
  - Only the release app passes it: the branch bot merges a pull request whose every commit is a signed one of the bots, once its required checks passed, so the updates still merge by themselves.
  - The variable `REVIEWS_OF_MAIN` says what GitHub has: `on` only while *Reviews of main* is there.
  - `settings check` also names a default branch without a `CODEOWNERS` file, as without the code owners there the rule binds nobody.
- **Variables and environments:** `PUBLISH_TO`, the release app (`RELEASE_APP`, `RELEASE_AUTOMATION_CLIENT_ID` and `RELEASE_AUTOMATION_APP_ID`), and environments that only `main` may use, whose rules bind the administrators too, with the secrets they need. The required reviewers and the wait timer that a person set on such an environment stay.
  - **An empty value** says that the repository has no such variable: GitHub keeps none with an empty value, so an apply deletes it.
  - **A repository without the release app,** which GitHub refuses as the bypass actor of a ruleset where it isn't installed, says so under `[variables]` in `.github/repository.project.toml` with `RELEASE_APP = ""`, `RELEASE_AUTOMATION_CLIENT_ID = ""` and `RELEASE_AUTOMATION_APP_ID = ""`. Then no ruleset names the app, the environment `release` asks for no private key, `settings check` is clean, and `blueprint.py checklist` ticks the release app off as left out by choice instead of asking to register and install it.
- **Pages:** GitHub Pages publishes the website that the Docs workflow builds, unless the answer [`homepage`](../reference/questions.md#homepage) is empty: then the settings leave GitHub Pages as it is.

`blueprint.py` needs Python 3.12 and GitHub CLI 2.48 or later, signed in as an administrator, and nothing else. It never reads or prints the value of a secret. Every repository has a copy in `.github/blueprint.py` and `.github/blueprint/`, and the settings bot (`settings.yml`) compares its settings with the settings as code every week, after every change of them and after every update of its own code, so that no repository drifts.

- **What GitHub refuses** fails the run, which names the part, GitHub's own reason and the permission of the release app that it needs. Each ruleset, variable, environment, label and switch goes by itself, so one that GitHub refuses keeps no other from being set.
- **When GitHub itself fails,** a 5xx or a call without an answer, a request tries again three more times, 10, 20 and 40 seconds apart, and after a rate limit once more, after the wait that GitHub asks for. An outage that outlasts these tries ends the part, and the next run sends what was left ([decision 0136](../decisions/0136-an-outage-of-github-starts-no-bot-failure.md)).
- **What GitHub doesn't offer,** or accepts and keeps off, as it does with the generic patterns of secret scanning on a repository of a user, fails nothing: the run names it with the line of `.github/repository.project.toml` that stops asking for it, and asks again every time, so that a repository whose plan gains the switch gets it ([decision 0055](../decisions/0055-what-github-does-not-do-for-a-repository-fails-no-settings-run.md)).
