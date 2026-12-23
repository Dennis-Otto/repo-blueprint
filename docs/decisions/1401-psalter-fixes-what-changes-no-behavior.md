# Psalter fixes what a newer Psalm finds in a docblock or a cast, and nothing that changes a declared type

- Status: accepted, amends [0023](0023-pull-requests-fix-themselves.md)
- Date: 2026-12-21

## Context

A new release of Psalm 7 reaches the Nextcloud apps almost every week, through Renovate's update of `vimeo/psalm` or the refresh of `composer.lock`, and often finds something new in code that hasn't changed, so `check (php)` fails and the pull request waits for a person. In Dennis-Otto/paperless-sync and Dennis-Otto/paperless-unified-search, nine such pull requests of Renovate from 2026-11-16 to 2026-12-14 needed eight made by hand, for findings such as `UnnecessaryVarAnnotation`, `RedundantCast`, `RedundantNullsafeOperator`, `InvalidNullableReturnType` and `MissingExtensionRequirement`. The explanation of the step *Psalm* had no `autofix`: only a person fixed what Psalm found.

Psalter, the fixer that comes with Psalm (`psalm --alter --issues=…`), can fix 27 issues in Psalm 7.39.0, by `--list-supported-issues`. On a pull request of Renovate the fix bot's commit merges without a person reading it ([0023](0023-pull-requests-fix-themselves.md)), so a fix there has to be right without a look.

## Options

1. **Every issue that Psalter can fix.** Its fix of `InvalidNullableReturnType`, `InvalidReturnType` or `LessSpecificReturnType` changes the declared return type, which the callers rely on; `MissingReturnType`, `MissingParamType` and `MissingPropertyType` add a native type, which PHP enforces at run time; `ClassMustBeFinal` makes a class final, which breaks its mocks; `UnusedMethod`, `UnusedProperty` and `UnusedVariable` delete code that Nextcloud may still call or that hints at a bug; `ParamNameMismatch` renames a parameter that a call may name; `RedundantCastGivenDocblockType` removes a cast that only a docblock makes redundant. Each of them can change what the app does, in a commit that nobody reads.
2. **Only the issues whose fix changes neither what the code does nor a type that it declares:** `UnnecessaryVarAnnotation` removes a `@var` of the type that Psalm infers itself, `RedundantCast` a cast of a value that the native types or a check already give that type, `LegacySyntax` writes `array{}` for the `list<empty>` that Psalm 8 reads otherwise, and `MismatchingDocblockParamType` and `MismatchingDocblockReturnType` write the docblock of the type that PHP enforces. They are what a newer Psalm, which infers more, finds most in code that hasn't changed.
3. **No autofix, as before:** every update of Psalm with a new finding waits for a person.

## Decision

Option 2. The `autofix` of the step *Psalm* in `.github/checks.toml` runs Psalter with those five issues, and with only those that the Psalm of the app knows how to fix, since Psalter fixes nothing when it is asked for one that it doesn't know, as `LegacySyntax` before Psalm 7.31.0. Its `writes` is `**/*.php`, as that of the coding standard, so the fix reaches a pull request of Renovate; the bot leaves a file of `.github/` to a person there, as for every fix. Psalter keeps a finding that `@psalm-suppress` silences.

The step *Let Psalter fix what a newer Psalm finds in a docblock or a cast* of Variants writes a class with a finding of each of the five issues into the new Nextcloud app and the one that the update brings, with the Psalm that it locks, and fails when Psalm no longer reports one of them or when the autofix leaves one behind, so that an update of Psalm in `stacks/php` shows a change of Psalter before a release.

## Consequences

- An update of Psalm whose only new findings are of the five issues gets the bot's commit, passes `check (php)` again and merges by itself.
- A finding of another issue, such as `InvalidNullableReturnType`, `RedundantNullsafeOperator` or `MissingExtensionRequirement`, still needs a pull request of a person, which the explanation of the step says.
- Each failed run of `check (php)` runs Psalter as well, about as long as one run of Psalm, and once more after a fix, to see that nothing is left.
- A new issue joins the list only with a finding in the step of Variants, which fails without one.
