# A refresh that takes out a needless override of npm passes the check of its age

- Status: accepted, amends [0137](0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md)
- Date: 2026-12-13

## Context

Two rules of the blueprint met in Renovate's weekly refresh of the lock files, #1268 ([#1297](https://github.com/Dennis-Otto/repo-blueprint/issues/1297)). The refresh moved `ws` in `stacks/worker/package-lock.json` to 8.23.1, which made the override `"ws@>=8.0.0 <8.23.0": "^8.23.0"` of #1235 needless, and Renovate's task `blueprint.py npm-overrides --fix` took it out of `stacks/worker/package.json`, as [decision 1112](1112-renovate-removes-an-override-of-npm-that-an-update-made-needless.md) says. The step *Check the age of what the refresh of the lock files brings* of dependency-review fails on every changed file that is no lock file of pip-compile or npm ([decision 0137](0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md)), so it held the refresh: `stacks/worker/package.json: the refresh changes it, and the check can't date the versions of such a file.` Such a refresh could never merge by itself, and the next one would meet the same wall.

## Options

1. **Leave it:** each refresh that makes an override needless waits for a person, and so do the lock files of every other folder in it.
2. **Let every change of a `package.json` pass:** a range that the refresh raises, or an override that it adds or changes, would pass unread.
3. **Let a `package.json` pass that only loses entries of `overrides`,** with a `package-lock.json` beside it.

## Decision

Option 3. `added()` of `blueprint/lock_age.py` lets a changed `package.json` pass when the only difference between the base and `HEAD` is that entries of its `overrides` are gone: the whole object, some of its entries, or entries nested below a package, while every other key stays the same and no entry comes or changes. A `package-lock.json` must be beside it in `HEAD`. Taking out an override adds no version by itself: each version that npm takes without it is in that lock file, whose versions the check dates as before, and `npm-overrides --fix` keeps a removal only when npm brings no version that the lock file lacked. Any other change of a `package.json`, a file that isn't JSON or no object of JSON, a new `package.json` and one without a lock file beside it hold the refresh as before.

## Consequences

A refresh that makes an override needless merges by itself, once its versions are a week old, and takes the override out on the way. The check reads a `package.json` only as JSON and doesn't judge what it says: a person still reads a refresh that changes a `package.json` in any other way.
