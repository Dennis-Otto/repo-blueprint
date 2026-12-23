# Downstream is a required check, which holds a change until the update of every repository passes

- Status: accepted, amended by [1430](1430-the-blueprint-bot-keeps-the-higher-version-of-a-pin-that-conflicts.md), with which an update that conflicts only in the versions of pins passes, since the blueprint bot keeps the higher version of each, and by [1458](1458-a-merge-takes-no-runner-for-what-its-pull-request-showed.md), with which the gate is skipped, and so passes, when the pull request changes nothing that a repository gets, and by [1466](1466-a-runner-goes-to-what-can-still-change-a-merge.md), with which the gate ends with a run that a newer push cancelled
- Date: 2026-12-21
- Amends [0039](0039-try-every-change-on-the-repositories-that-take-the-blueprint.md), [1061](1061-downstream-runs-on-main-after-a-push-of-new-answers.md), [1166](1166-downstream-runs-the-checks-of-each-repository-on-its-update.md), whose option 4 it takes, and [1169](1169-every-conflict-that-a-pull-request-brings-fails-downstream.md)

## Context

From 2026-11-15 to 2026-12-21, 22 of 308 update pull requests (`blueprint/update`) in the repositories that follow the blueprint needed a commit by a person before they could merge. About half added lines to a file of the project that a new step of the blueprint needed, the others resolved a conflict:

- homedarts-for-autodarts#762, issue-assistant#464, paperless-unified-search#488 and player-switch-for-autodarts#297, of release 1.21.0: the step *Make sure that Harden-Runner blocks* named the host of a lookup that failed, by [0171](0171-a-job-that-one-failed-lookup-stopped-says-so.md) (#1014), and the step in the workflows of each project had to change the same way, as a test of the project keeps it equal to the blueprint's.
- issue-assistant#667, paperless-unified-search#560 and player-switch-for-autodarts#361, of release 1.28.8: Harden-Runner 2.24.0 and the step that names the host that failed at both resolvers, by [1279](1279-every-workflow-pins-harden-runner-v2-24-0-at-least.md) (#1284), the same way; the record said only that the workflows of a project change in the project.
- dennis-otto.github.io#291, of release 1.26.0: a new file of the blueprint, `.github/github_anchors.py` (#1128), in the exclusions of the project's `ruff.toml`.
- homedarts-for-autodarts#852 and #839, player-switch-for-autodarts#344, issue-assistant#647, paperless-sync#639 and paperless-unified-search#548, of releases 1.28.4 and 1.28.6: conflicts in `SUPPORT.md` and `CONTRIBUTING.md` (#1240, #1246).

Since [1166](1166-downstream-runs-the-checks-of-each-repository-on-its-update.md) and [1169](1169-every-conflict-that-a-pull-request-brings-fails-downstream.md), every one of them was named before its release: Downstream failed on #1240, #1246 and #1284 for exactly the repositories that later needed the commit. All three merged with a red Downstream, since [1166](1166-downstream-runs-the-checks-of-each-repository-on-its-update.md) left it out of the required checks, and the release brought each failure to its repositories the next day. The jobs `update (kind)` and the adopted legs of the Variants passed each time: they render a project without the repository's own files, and its own tests don't run there. The older ones came before Downstream ran the checks of a repository.

One more way through: Downstream let the fixes of `fix run` mend a failure, as the fix bot mends it in the update pull request. The fix bot leaves a fix of a file that decides what a workflow runs to a person on an update, which merges unread ([0142](0142-the-fix-bot-commits-nothing-that-runs-with-rights-where-nobody-reads-its-commit.md)), and it adds or deletes no file, so a check that only such a fix mended passed in Downstream and stayed red in the update.

## Options

1. **Keep Downstream a warning,** as [1166](1166-downstream-runs-the-checks-of-each-repository-on-its-update.md) decided. Three releases in four weeks show that a red check that nothing requires merges.
2. **Let the release pull request wait for a run of Downstream without a base.** A run takes about 27 minutes of runners, and the release pull request is built anew after every merge, up to about 20 times a day; one repository whose own `main` changed would hold every fix of the release, and the failure would no longer name the pull request that brought it.
3. **Require a check of Downstream on every pull request.** Each pull request that changes what a repository gets waits until every update passes; with the rules of `main` up to date, `main`, and so the release, holds only changes that passed. A pull request that changes nothing of it, such as the release pull request, passes within a minute.
4. **Run the updated projects in the Variants.** The adopted legs would need the repositories' files and tools, which is what Downstream already does.

## Decision

Option 3. The job `downstream gate` of the Downstream workflow sums up the job `downstream` and each job `downstream (name)`, like the check `variants`, and the rules of `main` require it. Its run on a pull request has no filter of paths, which would leave a required check waiting for good; `GETS` of `downstream.py` holds what a repository gets from the blueprint, the paths of the filter before, and a commit that changes none of it ends before it clones anything, with every update unchanged, as the fuzzing does since [1074](1074-a-pull-request-that-changes-what-the-fuzzing-reads-waits-for-it.md).

The checks of a repository run on its update with only the fixes that the fix bot commits onto an update: after `fix run`, `downstream.py` takes back every fix of a file that the bot adds or deletes, of a path that it never writes, such as a workflow, and of a file that decides what a workflow runs outside `MOVABLE` of `blueprint/migrate.py`, and names each in the error. The run of the update to the base keeps every fix, since a failure that both have only warns, and a guard there could only let more failures through.

The reasons of [1166](1166-downstream-runs-the-checks-of-each-repository-on-its-update.md) against option 4 there no longer hold:

- A conflict can be the right change, and so can a step that a project's own files need. The way through is then the order of the changes, not a commit by hand after the release: the template keeps what the repository changed, a migration moves a file of `MOVABLE`, or the repository changes first, in a pull request of its own that passes with and without the update.
- The release doesn't wait: only the pull request that brings the failure does, and the release pull request passes in a minute.
- A repository whose `main` is red on its own fails no pull request, since a failure of the update to the base only warns, and a repository that can't be cloned without credentials is left out with a notice.

## Consequences

- A change that a project copies into its own files, such as a step of the blueprint that a test of the project keeps equal in its workflows, can no longer change the blueprint alone. It goes in two steps: the blueprint offers the step as a file of its own that the project's workflows run, the repositories take it, and then the step can change in one place.
- A migration of `BY_HAND` in `blueprint/migrate.py` fails the gate, as a person runs it after the update; there is none today, and a move such as that of [#872](https://github.com/Dennis-Otto/repo-blueprint/issues/872) needs one release that changes nothing yet, and a pull request in each repository.
- The cost: a pull request that changes what a repository gets ran Downstream already, about 10 to 12 minutes from the first to the last job and 27 minutes of runners for the seven repositories, the longest being issue-assistant with 8 to 11 minutes; each other pull request now runs it for about a minute, and the gate for a few seconds.
- The weekly run of `main` still finds what a repository changed on its own. A rule of the fix bot that `downstream.py` doesn't follow, such as the files that each check may write, can still let a fix pass there that the bot doesn't commit.
- The settings bot adds `downstream gate` to the required checks of `main` after the merge.
