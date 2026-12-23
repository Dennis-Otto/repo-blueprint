# The packages of Playwright come without a release age, like its images

- Status: accepted, amended by [0172](0172-a-young-version-of-main-stays-in-the-refresh-and-a-refresh-that-takes-one-back-holds.md), with which a refresh that takes a Playwright of `main` back holds until Renovate builds it anew, and by [1399](1399-the-refresh-moves-only-what-no-update-of-its-own-moves.md), with which the refresh of npm takes no Playwright of `main` back any more
- Date: 2026-11-17

## Context

Each image of Playwright on mcr.microsoft.com, such as `mcr.microsoft.com/playwright/python` or `mcr.microsoft.com/playwright`, holds the browsers of one release of Playwright, and only the package of the same release starts them: the npm packages `playwright`, `playwright-core` and `@playwright/test`, or the package `playwright` of PyPI. Every repository that runs such an image therefore keeps the two in one group of Renovate, and a test of the project fails while their versions differ.

mcr.microsoft.com gives Renovate no date of a release, so since [0148](0148-an-image-without-a-date-comes-without-a-release-age-and-its-new-digest-in-a-branch-of-its-own.md) an image of Playwright comes at once, while its package waits the week of `minimumReleaseAge: "7 days"`, and with `internalChecksFilter: "strict"` Renovate takes the newest version that is a week old. Playwright 1.65.0 came out on 9 November 2026 on PyPI, 1.65.1 on 11 November and 1.65.2 on 14 November; on 17 November the group of each repository put the image of 1.65.2 beside the package of 1.65.0. The update of Playwright failed its checks in five repositories at once: the blueprint's #977, homedarts-for-autodarts#750, paperless-sync#509, paperless-unified-search#464 and player-switch-for-autodarts#289. It would have stayed red until the package of the newest patch was a week old, and Playwright brings a patch every few days after a minor release.

## Options

1. **Wait:** the group heals once the package of the newest image is a week old, but every patch of Playwright in the meantime starts the wait again, and each red run sends a mail.
2. **A date for the image:** Renovate takes the date of an image only from its registry, and mcr.microsoft.com gives none; `minimumReleaseAgeBehaviour: "timestamp-required"` would hold the image for good, as before 0148.
3. **Only versions `x.y.0`, by `allowedVersions`:** image and package meet, but no patch of Playwright, which fixes its bugs, would ever come.
4. **No release age for the packages of Playwright:** the package comes at once, as its image does, and the group takes the same newest release for both.

## Decision

Option 4. The rules of Renovate that every repository shares give the packages `playwright`, `playwright-core` and `@playwright/**` of npm and PyPI `minimumReleaseAge: null`, right after the rule of the images.

The week protects against a version published from a hijacked account. For Playwright, the image of the same release, with the code of that release, already runs at once, but the packages are published with other credentials than the images on mcr.microsoft.com: a release of the package alone, published from a hijacked account of npm or PyPI, now reaches every repository that uses it at the next Monday run of Renovate, also one that runs no image of Playwright and installs its browsers with `playwright install`.

The owner accepts that risk, so that an update of Playwright merges at all; the accessibility check of the blueprint, whose `playwright-core` drives the Chrome of the runner beside no image, keeps the week by a rule of its own in `.github/renovate.json5`. A test of the template keeps the rule in every kind of project, after the rule of the images and with no later rule of the blueprint that gives the package a week again.

## Consequences

An update of Playwright brings the image and the package of the same release in one pull request and merges once its checks pass. When the image of a new release comes a few hours after its package, the group splits for one run of Renovate and heals in the next.

A project that runs Playwright from npm and from PyPI at once, such as player-switch-for-autodarts, still meets a release that Microsoft publishes only for Python, as 1.65.2: its own test decides which version it follows. The packages of Playwright no longer wait the week, also in a repository without its image; every other package still does.

In a project of npm, the weekly refresh of the lock files of [0137](0137-the-refresh-of-the-lock-files-merges-by-itself-from-versions-a-week-old.md) resolves a range such as `^1.65.0` from the versions a week old and so can take a Playwright younger than the week back to the one before; its check dependency-review then holds the refresh until that Playwright is a week old. Nothing breaks, and that wait of up to a week is accepted.

## Amendment of 2026-11-17: the images of Playwright have no release age either

Renovate gives npm the `minimumReleaseAge` of the first update of a branch as `--before`, and the first of a group is often the image, which kept its week, only without a date to hold it. In the group of paperless-sync, image and `playwright-core` of 1.65.1, npm found no `playwright-core@1.65.1` older than a week, installed it again without `--before`, and Renovate warned in every run that `--before` could not be enforced, which reached the issue *Renovate logs problems* ([#998](https://github.com/Dennis-Otto/repo-blueprint/issues/998)).

The rule right after that of the packages gives the images `mcr.microsoft.com/playwright` and `mcr.microsoft.com/playwright/**` `minimumReleaseAge: null` as well, so that a group of Playwright has no update with a week and npm gets no `--before`, whichever comes first:

- **The image:** it came at once already, as it has no date, so nothing about when it comes changes.
- **The lock file of the update:** it is what npm wrote after the warning before. An exact version of `playwright-core` or `@playwright/test` changes only the packages of Playwright, which depend on each other by exact versions.
- **Other packages in such a group:** a group of a project that puts other packages of npm beside the image of Playwright installs them without `--before` as well, though their own update still waits its week.
- **The warning:** it stays a warning. Where a branch still gives npm the week, such as the weekly refresh of the lock files, it means that the refresh brings versions younger than that, which the check dependency-review holds.

A test of the template keeps every package and image of Playwright without the week, every other one with it, and no remap of that warning.

## Amendment of 2026-12-13: the packages of Playwright have a group of their own

A group of npm that puts a package of Playwright beside other packages gives npm the week of another update as `--before`. In promptline, the group *the npm tools* brought Biome, Electron and `@types/node` beside `playwright-core` 1.66.0, three days old: npm found no `playwright-core` of that version a week old, installed every tool again without `--before`, and Renovate warned of it ([#1278](https://github.com/Dennis-Otto/repo-blueprint/issues/1278)). Without `--before`, the indirect packages of the other tools could come younger than the week too.

In every kind of npm, the minor and patch updates of `playwright`, `playwright-core` and `@playwright/**` now go into the group *Playwright*, right after the groups of the npm packages and tools: every update of that branch comes without the week, so npm gets no `--before`, and the other tools keep theirs. The blueprint's own `stacks/electron` does the same with the group *Playwright of the Electron apps*. A project that runs an image of Playwright keeps its own group of image and package in its `.github/renovate.json5`, whose rules come after the shared ones.

## Amendment of 2026-12-22: an image of Playwright moves with its package in every repository

paperless-sync, paperless-unified-search, player-switch-for-autodarts and homedarts-for-autodarts each wrote the group of image and package by hand, once their first update had failed in two pull requests, and a new repository would meet the same failure. The shared rules group them now, in every kind of project and for a major version too, as the last rules of the blueprint, so that the groups of the images, of the npm tools and of the Python tools don't win:

- **Playwright:** `mcr.microsoft.com/playwright` with `playwright`, `playwright-core` and `@playwright/**` of npm, which takes the place of the group of npm alone.
- **Playwright for Python:** `mcr.microsoft.com/playwright/python` with `playwright` of PyPI. A group of its own, as player-switch-for-autodarts found: Python has releases that Node never had, such as 1.65.2, so one group of all four held two versions and every update.

The image of `.github/social-preview/Dockerfile` stays in the group of the images: the blueprint brings it with the package that drives it, so in a repository it would only be one more pull request. The groups of a project in its `.github/renovate.json5` still win, and one that only repeats these can go.
