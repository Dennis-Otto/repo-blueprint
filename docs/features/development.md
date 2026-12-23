# Community and development

The files of the community, the dev container and the rules for coding agents.

## Community

- **For contributors:** the README, the contributing guide with the coding standards and the rule that every change brings its tests, the code of conduct, issue forms and the template of pull requests.
- **For security:** the security policy with how to verify a release and an assurance case, and the security design of the software in `docs/security.md`.
- **For the project itself:** the governance with the roles and the continuity of the project, and the records of the decisions that shape it in `docs/decisions/`.
- **For questions:** the ways to get support, and discussions with forms for questions and ideas and an announcement of every release.
- **For those who look around:** a sponsor button and the social preview.

**How:** `README.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `GOVERNANCE.md`, `SUPPORT.md`, `.github/ISSUE_TEMPLATE/`, `.github/DISCUSSION_TEMPLATE/`, `.github/FUNDING.yml`.

## Development

A dev container for VS Code and GitHub Codespaces with the tools of the checks and of the website, and a hook that runs them before every push, on Linux, macOS and Windows: `scripts/check.sh` fails when Git would skip it. No image of a dev container has ShellCheck, so the container installs it as it is created, pinned with its hashes in `.devcontainer/shellcheck-requirements.txt`, and `scripts/check.sh` checks the shell scripts there with that version, the one that the blueprint's own checks run. In a Nextcloud app, the container builds the PHP extension intl last, which its image lacks and the PHP of the CI has, so that Psalm finds there what it finds in the CI.

**How:** `.devcontainer/`, `.githooks/pre-push`.

## Coding agents

The rules of the repository for Claude Code, Codex, GitHub Copilot and Cursor: the commands of the checks and tests of its kind, the titles of pull requests and the versions they make, the changelog, the sign-off and the signature, when to push and who brings a pull request up to date with `main`, and which files belong to the project and which to the blueprint, a list that a test of the blueprint keeps equal to the files an update never overwrites; the notes of the project join them from a file of its own.

An agent runs `scripts/check.sh` and then pushes once, since every push starts every check again and cancels the runs that are still going. It turns on auto-merge and leaves the update to the branch bot, which brings one pull request after the other up to date, so that each runs its checks once, on the head that merges. It merges `main` into its branch only for a conflict, or for a required check that fails and whose fix `main` holds, in the same push as its fix. A test of the blueprint keeps these rules the same in its own `AGENTS.md` and in that of every kind of project, and `CONTRIBUTING.md` says them in the same words.

**How:** `AGENTS.md`, `CLAUDE.md`, `.github/agents.project.md`.

## Tools in every repository

- `bash scripts/check.sh`: the checks of the CI, locally.
- `bash scripts/diagrams.sh`: draws every diagram of `docs/diagrams/` that a page shows as its pictures in `docs/images/diagrams/`, with Docker, and leaves the other sources alone; `--extract` first turns every `mermaid` block of the Markdown into a source and its picture and writes the `alt` of each picture from its source, and `--check` checks without Docker what `scripts/check.sh` checks.
- `bash scripts/social-preview.sh`: renders `.github/social-preview.html` into the 1280×640 image that GitHub shows for links to the repository; upload it under *Settings → Social preview*. A new repository's page shows a drawing of its kind of project, made from its answers, such as the `uses:` of an action or the `pip install` of a package, which the project replaces with itself, as `blueprint.py checklist` reminds. Once the picture is committed, the checklist compares the upload with it, and the bot-health bot keeps the issue *Upload the new social preview* open until GitHub shows the new one; a private repository waits with both until it is public, since GitHub shows the social preview only for a public one.
