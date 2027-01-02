# The fix of an indirect package keeps the week of the refresh

- Status: accepted, amends [0005](0005-renovate-instead-of-dependabot.md) and follows up [0137](0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md); amended by [1537](1537-the-fix-of-a-vulnerability-raises-the-range-of-the-manifest.md), with which the fix of a package that a manifest names raises its range there, also in `overrides`
- Date: 2026-12-13

## Context

A fix of a vulnerability reaches a repository on one of two paths ([#1286](https://github.com/Dennis-Otto/repo-blueprint/issues/1286)):

- **A package that a manifest names,** such as `package.json`: Renovate's security update comes at once, on any day, in a pull request of its own, with `minimumReleaseAge: null` and `schedule: ["at any time"]` in its block of `.github/renovate-blueprint.json5`, and merges once every required check passes.
- **An indirect package** comes with the weekly refresh of the lock files, or with an override while the packages that ask for it allow no fix. Since [0137](0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md), the refresh of npm, and of pip-compile where the blueprint's command runs, keeps to versions a week old: npm's `--before=` comes from `minimumReleaseAge` of the rule of the refresh, `blueprint.py locks --refresh` compiles the lock files of pip-compile again with `--exclude-newer=` a week before the start of the day in UTC, and the step of dependency-review that checks the age fails on a younger version. Renovate builds the refresh only on Mondays, so the fix comes on the first Monday when it is a week old: one to two weeks after its release, and later while dependency-review holds the refresh ([0172](0172-a-young-version-of-main-stays-in-the-refresh-and-a-refresh-that-takes-one-back-holds.md)). The refresh of Composer brings it on the next Monday at any age ([0174](0174-the-refresh-of-composer-merges-by-itself-with-versions-of-any-age.md)); that of pip-compile under the Mend Renovate app, and that of any other package manager, waits for the maintainer.

0137 described the first path, and the docs said of the second only that an indirect package comes with the refresh: no page said that the refresh keeps its week for a fix too, how long that can take, or that this is intended.

## Options

1. **Keep both paths as they are,** and say so in the rules of Renovate and in the docs.
2. **Let a fix of an indirect package skip the week of the refresh,** such as by a refresh of its own for an advisory.
3. **Make the direct security update wait a week as well,** so that both paths agree.

## Decision

Option 1, as the owner of the blueprint decided on 2026-12-12. The refresh moves every indirect package at once, not only the one that a fix needs, and its week guards against a version published minutes before, perhaps from a hijacked account ([the threat model](../security.md)): a fix of an indirect package can't take a way past that week without taking every other version of the refresh with it. The direct security update moves one package that the project chose and comes at once, as [0137](0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md) keeps it.

The top comment of the rules of Renovate, the comments of their security block and of the rule of the refresh of npm and pip-compile, *Dependencies and updates*, the home page, the threat model and *Troubleshooting* now say how long a fix of an indirect package waits, and that this is intended. An override stays the way for a fix that the packages that ask for the indirect package don't allow yet.

## Consequences

A fix of an indirect package reaches `main` one to two weeks after its release, and later while dependency-review holds the refresh; OSV-Scanner keeps naming its advisory in the meantime. An override, or a change by hand, stays possible; this record promises no faster path and no date for one.
