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

- **decide** judges each job that broke by the rules of the flaky-test bot ([1096](1096-the-flaky-test-bot-reports-only-a-failure-of-the-code.md) and [1381](1381-a-registry-or-a-host-of-the-network-that-failed-is-outside-the-code.md)), ported to `blueprint/renovate_fix.py`, and acts only when one broke in the code and a required check of the run failed. It leaves alone a failed `dependency-review`, which no change of the code fixes, a refresh of the lock files whose check of the age hasn't passed, a check that passes again, an update that waits for its maintainer, as a refresh on a branch `renovate/review-` does, since its fix would merge by itself, an update with an open fix, a head that the engine tried already and a fifth try in 24 hours, and a failure that names only files of the blueprint, whose fix belongs in the blueprint. Then it writes the context: the task with its rules, the pull request as Renovate wrote it, and the errors and the end of the log of each job that broke.
- **engine** runs Claude Code in the environment `issue-assistant`, with its key, a token that only reads and no other secret, behind Harden-Runner, which lets through GitHub, npm and Anthropic alone. It may read and change the files of the checkout of the head and nothing else: no shell, no network tool and no file of `.git`. It keeps the files that it changed as an artifact.
- **apply** runs no code of the pull request and checks out `main` alone. It takes the files as data, only plain text of UTF-8 that `blueprint.py` lets through: no workflow, nothing that decides what a workflow runs or runs with its rights, as the fix bot keeps out of a pull request that nobody reads ([0142](0142-the-fix-bot-commits-nothing-that-runs-with-rights-where-nobody-reads-its-commit.md)), no file of the blueprint and at most 20 files and 600 lines. Nor does it take a change that weakens a check, as the maintainer's rule forbids that for a pull request to pass:
  - one more comment, mark or flag of the stacks of the blueprint that switches a check off or skips a test, in any file, such as `# noqa`, `# type: ignore`, `# pragma: no cover`, `pytest.mark.skip`, `@psalm-suppress`, `markTestSkipped(`, `biome-ignore`, `@ts-expect-error`, `test.skip`, `test.fixme`, `.only(`, `/* c8 ignore`, `# shellcheck disable`, `|| true` or `continue-on-error`, `SUPPRESSIONS` of `blueprint/renovate_fix.py`;
  - a file that decides what a check finds, `CHECK_SETTINGS`, such as `.coveragerc`, `ruff.toml`, `psalm.xml` and its baseline, `phpunit.xml`, `biome.jsonc`, `tsconfig*.json`, `vitest.config.*`, `playwright.config.*` or `osv-scanner.toml`; `pyproject.toml`, `package.json` and `composer.json`, which hold such settings besides the dependencies, stay out as a whole, since they decide what a workflow runs;
  - a test, by its folder `tests/`, `test/` or `__tests__/` or by its name, such as `test_*.py`, `*.test.*` or `*Test.php`, that ends with fewer lines of an assertion (`assert`, `expect…(`, `$this->assert…`, `pytest.raises(`) or of a test (`def test…`, `it(`, `test(`, `function test…`), or that loses a line without one in its place, other than a blank line or an import.

  The description of the fix has the words of the engine as a block of code, and a zero-width space in each number of an issue, footer and marker of an override: the description becomes the message of the squash commit, where a block of code means nothing, so that "pytest 9 fixes #12" would close an issue of this repository and `Release-As:` would set its next version.

  A change with any other file opens nothing, as the fix would fail without it. Otherwise the release app commits the fix onto `bot/renovate-fix/<name>`, a branch from the head of Renovate's, and opens its pull request, `fix(deps): let <package> <version> pass`, which merges the update and the fix in one squash once every required check passes. Renovate then closes its own pull request, as `main` has its version.

The fix runs only where the engine of `.github/issue-assistant/config.toml` is `claude`, the one engine whose step it has, and its key is set; the checklist names what is missing. The variable `RENOVATE_FIX` set to `off` turns it off, `ISSUE_ASSISTANT_AI` set to `off` as well, and the label `no-bot-fixes` keeps it away from one pull request.

## Consequences

- Most updates that failed in the code merge without a person, as the others do, and the summary of each run says why the bot left an update to a person.
- **The risk that the maintainer accepted:** a wrong fix that still passes every required check merges, as a wrong update that passes them does. The guard keeps out the ways to get green that it can tell from the text, a suppression, a skip, a changed setting of a check and a test with fewer assertions or tests, so what remains is a fix that is wrong in its meaning: an assertion changed in its place into a weaker one, such as `assert x == 1` into `assert x is not None`, a change of the code under test that a test passes for the wrong reason, a new test helper that hides a failure, and a way to switch a check off that `SUPPRESSIONS` doesn't know yet.

  Text in the release notes or a log that steers the engine can write no more than that either; it can't change a workflow, a script of the CI or a file of the blueprint, can't run anything and can't reach a host beyond GitHub, npm and Anthropic. The rules of the task forbid such a fix as well, and the coverage of each project still has to hold.
- The judgement is a copy of the bash and awk of the flaky-test bot in Python: a test keeps its words equal to those of `after-checks.yml`, but a new rule there has to come here too. A summing job that doesn't say that it only sums up the jobs that it needs counts as a failure of the code; another job that broke in the code still needs to be in the run for the engine to start.
- The flags of Claude Code and of its action, `--restricted`, the tools that write files and the start by the token of a job (`allowed_bots: github-actions`), are only proven by the first real run: an engine that stops there opens nothing and says so in a warning of its run, and a job that fails reaches the daily look of the bot-health bot.
- Each try costs a run of the engine on the key of the issue assistant, at most 4 in 24 hours for each repository.
- A fix that needs a workflow, a script of the CI or a file of the blueprint stays for a person, and so does an update that fails outside the code.
- So does a fix that truly needs a suppression, a new setting of a check or a test taken out, as when an update removes what a test checks, and one that only names such a marker in a comment: the guard reads text, not meaning, and refuses rather than guesses.

## Amendment of 2026-12-22

The engine no longer gets the release notes and the advisories that Renovate quotes, only its list of the updates. A log comes from the code of the update, which reaches `main` with it anyway, while the notes of a project hold the words of anyone whose pull request it merged, whom nobody chose to trust, and the fix that they could steer merges and ships by itself. The checks and the guard of the files see no difference between a good change of the code of a project and a bad one that the tests pass. The code of the project, the versions and the errors are what a person starts from too; an update whose fix needs the notes stays for a person.
