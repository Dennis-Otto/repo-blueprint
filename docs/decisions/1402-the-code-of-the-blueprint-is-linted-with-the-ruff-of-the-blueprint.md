# The code of the blueprint is linted with the Ruff of the blueprint, and the Ruff of a project leaves it out

- Status: accepted
- Date: 2026-12-21

## Context

Every repository gets the Python code of the blueprint in `.github/`: `.github/blueprint.py`, the package `.github/blueprint/` and, with a website, `.github/github_anchors.py` and `.github/mkdocs_blueprint.py`. The Ruff of a Python project checked it in the step *Ruff* of `scripts/check.sh`, `.github/blueprint/` with the settings of the blueprint in `.github/blueprint/ruff.toml`, the other files with those of `pyproject.toml`, and always with the Ruff of the project, which Renovate moves on a week after its release.

Ruff 0.17.7 brought F402 for a loop variable in `.github/blueprint/cli.py`. Its updates in Dennis-Otto/homedarts-for-autodarts#936 and Dennis-Otto/issue-assistant#709 failed on that line, which neither project can change: a change of a file of the blueprint conflicts with the next update, and the fix bot leaves `.github/` of a pull request of Renovate to a person. The release of the blueprint with the fix reached the projects later than Renovate brought the new Ruff, and each such update waited for it or for a person.

## Options

1. **Keep it.** Every new rule of Ruff that the code of the blueprint breaks holds the update of Ruff in every Python project until a release of the blueprint and its update arrive.
2. **The Ruff of the project leaves the code of the blueprint out, with nothing in its place.** The updates of Ruff pass, but a change of a file of the blueprint in a pull request of the project, which the check *lint* only annotates, is checked by no linter.
3. **The blueprint lints its code with the newest Ruff.** The blueprint learns of a new rule sooner, but Renovate brings a new Ruff to a project as soon as to the blueprint, and the release with the fix comes after it, so the gap stays.
4. **The Ruff of the project leaves the code of the blueprint out, and the check *lint* checks it with the Ruff of the blueprint.** The pin of Ruff in `requirements-dev.txt` of the blueprint, with its hashes, reaches every repository as `.github/ruff-requirements.txt`, which the update brings with the code that this Ruff checked.

## Decision

Option 4. `.github/ruff.toml`, in a Python project, extends `pyproject.toml` and leaves out the code of the blueprint, which Ruff then skips as it walks the repository. `.github/blueprint/ruff.toml` stays a copy of the blueprint's own `blueprint/ruff.toml`; a hook of pre-commit, which names each file to Ruff, which then takes the settings of `.github/blueprint/`, leaves the folder out by its own `files` or `exclude`, as the hooks of Dennis-Otto/homedarts-for-autodarts do. The step *Lint the code of the blueprint* of the check *lint* installs the Ruff of `.github/ruff-requirements.txt` with uv, by its hashes, and checks the format and the rules of each Python file of `.github/blueprint/owned.txt` that the repository has, with the settings of `.github/blueprint/ruff.toml`, in every kind of project. The blueprint skips the step, since it has no `.github/ruff-requirements.txt`, and checks its code in `scripts/check.sh`.

## Consequences

- An update of Ruff in a project fails only on the code of the project, which the fix bot fixes by the autofix of the step *Ruff*, and merges by itself.
- The code of the blueprint stays checked in every repository, by the Ruff and the settings with which the blueprint released it, also in the kinds without a Ruff of their own; a pull request that changes it fails the check *lint* on a finding.
- The file has a name that neither Renovate nor the refresh of the lock files takes for a lock file of pip-compile, whose names begin with `requirements`, so only an update of the blueprint moves it.
- The same gap stayed for the other tools of a project that reach a file of the blueprint. [Decision 1420](1420-the-biome-of-a-project-leaves-the-files-of-the-blueprint-to-the-biome-of-the-blueprint.md) closes it for the Biome of a Node project, with a lock of the blueprint of its own and a part of the same step, and finds that no other tool of a lock of a project checks a file of the blueprint: the php-cs-fixer of a Nextcloud app, for one, reads neither `.github/psalm/` nor `.php-cs-fixer.dist.php`.
