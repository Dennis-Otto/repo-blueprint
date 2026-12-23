# One command changes an answer, and keeps the files of the project as they are

- Status: accepted
- Date: 2026-12-23

## Context

An answer of `.copier-answers.yml` changes only through `copier update`, on the release that the repository is on, and `main` takes a pull request of signed commits only. The FAQ and the checklist listed seven commands for that, the ones that `app register` runs.

Copier treats the files of the project by two rules that fit no repository that is in use. It writes each file of `_skip_if_exists` anew that is missing, so a file of the sample that somebody deleted came back with the change of the topics, and `git add --all` of the recipe committed it. And with `sample_code=false` it deletes each file that only the sample brought, the code of the project among them. The blueprint bot leaves deleted files away since release 1.35.0, by what the release before had rendered, which a person doesn't have at hand.

Another owner or another name of the repository changed only the files of the blueprint. The answer `homepage`, the release app of the owner before and some hundred addresses in the README, the manifests and the issue forms stayed, and no page said what a move takes.

## Options

1. **Better recipes:** a step more in each, such as a look at `git status`. Whoever misses it commits the files again, and a move stays work by hand.
2. **Migrations of Copier** (`_migrations`): they run code of the template in the update, for which Copier asks for `--trust`, which the blueprint never does.
3. **A command of the tool** that every repository has, which runs the same steps and settles the files between Copier and the commit.

## Decision

Option 3. `blueprint.py answer NAME=VALUE …` runs the steps of `answer_steps`, on a branch named after the answers, and `blueprint/project_files.py` settles what Copier leaves:

- A new file of the project that the history of the repository deleted goes again, unless the answer asks for the sample. A file that `.github/blueprint/owned.txt` lists stays, since another answer brings it back, such as the Renovate workflow. `app register` and `app connect` do the same.
- With `sample_code=false`, each file that Copier deleted comes back.
- With another `owner` or `project_slug`, `homepage` follows where it was the address on GitHub Pages, `release_app` becomes empty with another owner, and the address of the repository and of its website changes in every text file of the project but the changelog and the records of decisions, which tell the past.

A conflict stops the command before the commit: it names the files and the commands that are left, so that no marker reaches a commit.

`scripts/check.sh` got a first step for the same reader, *Tools*, which names what the machine lacks with the commands that set it up. A tool that the kind can't do without fails it, and one that only some checks need still leaves these to the CI: now also Psalm on a PHP that it refuses, and an image where Docker lacks buildx.

## Consequences

The recipe by hand stays in the FAQ, for a repository on an older release, with a word on the deleted files. The command needs the history of the repository: a shallow clone knows no deleted file, and Copier's come back there as before.

Copier names each file of the project that differs from the sample on one command line of git, which Windows cuts off, so that in a repository of some 600 files of its own the command only runs in WSL 2 or on Linux. The blueprint bot runs on Linux and never sees this.
