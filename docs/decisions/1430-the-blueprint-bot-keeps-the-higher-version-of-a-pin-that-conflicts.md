# The blueprint bot keeps the higher version of a pin that conflicts

- Status: accepted
- Date: 2026-12-21
- Amends [1169](1169-every-conflict-that-a-pull-request-brings-fails-downstream.md) and [1410](1410-downstream-is-a-required-check.md)

## Context

The blueprint pins every action to a commit, with its version in a comment, and every image to its digest; Renovate moves them, in the blueprint and in each repository that follows it. On 2026-12-21, release 1.33.0 met five repositories whose own Renovate had moved some actions past it that evening: dennis-otto.github.io#367, issue-assistant#717, player-switch-for-autodarts#401, paperless-unified-search#607 and paperless-sync#701 each came with conflict markers and waited for a person. Every hunk had the same shape, one line on each side that pinned the same action at another version, the repository's line before the divider and the blueprint's after it:

```text
        uses: github/codeql-action/init@536ab0cf… # v4.39.7
        uses: github/codeql-action/init@81959589… # v4.39.6
```

The others were `analyze` and `upload-sarif` of the same action in `codeql.yml`, `scorecard.yml` and `ci.yml`, and `googleapis/release-please-action` v5.0.3 against v5.0.2 in `release.yml`. Each was resolved by hand, to the higher version. The check *downstream gate* of [1410](1410-downstream-is-a-required-check.md) couldn't see it: the run of the pull request of the update came before the repositories moved, and the release pull request changes nothing that a repository gets.

## Options

1. **Keep every conflict for a person.** About one rollout in three meets a repository whose Renovate is a day ahead or behind, and every repository waits for the same mechanical choice.
2. **Let the repositories' Renovate leave the files of the blueprint alone.** The updates of the actions in a repository's own workflows would wait for the release of the blueprint, and Renovate would no longer move a pin that the blueprint is behind on.
3. **Resolve a conflict that is only about the version of a pin, to the higher version,** in the bot, and in Downstream the same way.

## Decision

Option 3. After `copier update`, `resolve_pins` of `blueprint/update.py` looks at each text file of the update with conflict markers, and resolves each hunk between `<<<<<<< before updating`, `=======` and `>>>>>>> after updating` whose two sides have as many lines, the same but for at least one pair of lines that pin the same thing at the same place and differ in its version:

- an action pinned to a commit, `uses: owner/repo[/path]@<sha> # v1.2.3`, also without the `v`, as `shivammathur/setup-php` writes its version;
- an image pinned to its digest, with its version as its tag, `name:v1.2.3[-suffix]@sha256:<digest>`, or such a version alone behind a key, as `renovate-version: 45.47.0@sha256:<digest>`.

Everything but the version and the commit or digest must be the same on both lines of a pin, the indentation, the key and the suffix of the tag too. The versions compare as numbers, part by part, so 4.39.10 comes after 4.39.9, and the line with the higher one stays.

Most hunks are one line on each side; `git merge-file`, which Copier runs, joins two conflicts fewer than three lines apart into one, such as the pins of Harden-Runner and of the checkout at the start of a job, with the lines between them on both sides, and such a hunk resolves pin by pin.

A hunk with a pin whose versions are equal, as two commits of v4.39.7 or v4 against v4.0.0, a version that can't be read, as `main` or the tag `ubuntu-24.04`, more on a line than the pin, or any other line that differs stays a conflict, as before.

The bot names each resolved pin in the description of the pull request, under *Pins kept at the higher version*, in its log and in the summary of its job, as `file: action v4.39.7 (repository) vs v4.39.6 (blueprint) -> kept v4.39.7`, and an update with no conflict left merges itself.

Downstream updates each repository with the same function, so a conflict of a pin fails neither the update there nor the check *downstream gate*, and the checks of each repository run on the file with the higher version, as its update pull request will have it.

## Consequences

- No check gets looser: the resolved line is a change of the update pull request like any other, which the repository's own checks check before it merges, and a version that the blueprint doesn't know yet is one that the repository's Renovate already brought to its `main`.
- A joined hunk resolves only where every line that differs is a pin: a pin beside a change of the repository stays a conflict, and so does the pin in it.
- The bot of a repository runs the code of its own `main`, before the update, so a repository resolves pins this way from the update after the one that brings this change. Downstream runs the blueprint's code at once, so for that one release it may pass an update whose pull request still waits for a pin.
- A pin that the blueprint lowers on purpose, such as a version taken back for a bug, loses against a higher one in a repository: the release that lowers it says so in the changelog, and the repository takes it back by hand or with its Renovate.
