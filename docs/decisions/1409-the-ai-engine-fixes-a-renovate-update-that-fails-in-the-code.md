# The AI engine of the issue assistant fixes a Renovate update that fails in the code, as a pull request that merges itself

- Status: accepted
- Date: 2026-12-21

## Context

Renovate's pull requests merge themselves once every required check passes ([0150](0150-a-major-update-merges-by-itself-once-every-check-passes.md)). An update that changes how a dependency behaves fails a test, the lint or the types instead, and waits for a person: from 15 November to 20 December 2026, about 35 of the 464 pull requests of Renovate in the repositories of the blueprint failed that way, and the maintainer wrote about 26 pull requests by hand to let them pass, such as Dennis-Otto/paperless-sync#520, #563 and #654, Dennis-Otto/homedarts-for-autodarts#758 and #857 and Dennis-Otto/repo-blueprint#1126 and #1154. Most were a few lines in the code or a test, after a renamed function, a stricter type or a new default.

Every repository has the AI engine of the issue assistant, with its key in the environment `issue-assistant`, which only the default branch may use. A commit on Renovate's branch is no way: Renovate takes a branch with a commit of anyone else as no longer its own, and rebuilds it without the commit ([0104](0104-renovate-takes-the-commits-of-the-release-app-for-its-own.md)). The engine reads text that others wrote, the release notes of the update and the logs of its checks, so whatever it reads may try to steer it.

## Options

1. **Leave the failing updates to a person,** as before: no risk of a wrong fix, and a pull request that waits days for a few lines.
2. **The engine writes the fix into a draft pull request** that a person reviews and merges: safe, but it keeps the person in every update, which the maintainer doesn't want ("the pull requests should just show up, turn green and merge themselves").
3. **The engine writes the fix into a pull request of its own that merges itself** once every required check passes, behind a guard of what it may change; the checks are its review, as they are for every update.
4. **The engine also runs the tests** while it writes the fix: better fixes, but the code of the update would run in the job that holds the key of the engine.

## Decision

Option 3, which the maintainer chose on 2026-12-21. A job of `after-checks.yml` starts `renovate-fix.yml` when a required check of a pull request of Renovate failed for good, after the flaky-test bot ran its tests once more. Its three jobs keep apart what reads untrusted text from what may write:

- **decide** judges each job that broke by the rules of the flaky-test bot ([1096](1096-the-flaky-test-bot-reports-only-a-failure-of-the-code.md) and [1381](1381-a-registry-or-a-host-of-the-network-that-failed-is-outside-the-code.md)), ported to `blueprint/renovate_fix.py`, and acts only when one broke in the code and a required check of the run failed. It leaves alone a failed `dependency-review`, which no change of the code fixes, a refresh of the lock files whose check of the age hasn't passed, a check that passes again, an update with an open fix, a head that the engine tried already and a fifth try in 24 hours, and a failure that names only files of the blueprint, whose fix belongs in the blueprint. Then it writes the context: the task with its rules, the pull request as Renovate wrote it, and the errors and the end of the log of each job that broke.
- **engine** runs Claude Code in the environment `issue-assistant`, with its key, a token that only reads and no other secret, behind Harden-Runner, which lets through GitHub, npm and Anthropic alone. It may read and change the files of the checkout of the head and nothing else: no shell, no network tool and no file of `.git`. It keeps the files that it changed as an artifact.
- **apply** runs no code of the pull request and checks out `main` alone. It takes the files as data, only plain text of UTF-8 that `blueprint.py` lets through: no workflow, nothing that decides what a workflow runs or runs with its rights, as the fix bot keeps out of a pull request that nobody reads ([0142](0142-the-fix-bot-commits-nothing-that-runs-with-rights-where-nobody-reads-its-commit.md)), no file of the blueprint and at most 20 files and 600 lines. A change with any other file opens nothing, as the fix would fail without it. Otherwise the release app commits the fix onto `bot/renovate-fix/<name>`, a branch from the head of Renovate's, and opens its pull request, `fix(deps): let <package> <version> pass`, which merges the update and the fix in one squash once every required check passes. Renovate then closes its own pull request, as `main` has its version.

The fix runs only where the engine of `.github/issue-assistant/config.toml` is `claude`, the one engine whose step it has, and its key is set; the checklist names what is missing. The variable `RENOVATE_FIX` set to `off` turns it off, `ISSUE_ASSISTANT_AI` set to `off` as well, and the label `no-bot-fixes` keeps it away from one pull request.

## Consequences

- Most updates that failed in the code merge without a person, as the others do, and the summary of each run says why the bot left an update to a person.
- **The risk that the maintainer accepted:** a wrong fix that still passes every required check merges, as a wrong update that passes them does. Text in the release notes or a log that steers the engine can at most write a change that the guard lets through and that passes the checks, such as a weaker test; it can't change a workflow, a script of the CI or a file of the blueprint, can't run anything and can't reach a host beyond GitHub, npm and Anthropic. The rules of the task forbid a weaker test, and the coverage of each project still has to hold.
- The judgement is a copy of the bash and awk of the flaky-test bot in Python: a test keeps its words equal to those of `after-checks.yml`, but a new rule there has to come here too. A summing job that doesn't say that it only sums up the jobs that it needs counts as a failure of the code; another job that broke in the code still needs to be in the run for the engine to start.
- The flags of Claude Code and of its action, `--restricted`, the tools that write files and the start by the token of a job (`allowed_bots: github-actions`), are only proven by the first real run: an engine that stops there opens nothing and says so in a warning of its run, and a job that fails reaches the daily look of the bot-health bot.
- Each try costs a run of the engine on the key of the issue assistant, at most 4 in 24 hours for each repository.
- A fix that needs a workflow, a script of the CI or a file of the blueprint stays for a person, and so does an update that fails outside the code.
