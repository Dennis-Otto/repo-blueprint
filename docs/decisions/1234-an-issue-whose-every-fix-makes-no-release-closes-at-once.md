# An issue whose every fix makes no release closes at once

- Status: accepted, amended by [1480](1480-what-follows-a-public-release-has-a-run-of-its-own.md), with which the merge of a type that makes a release and that of a bot start no look
- Date: 2026-12-06

## Context

When a merged pull request names an issue with a closing keyword, the issue assistant labels the issue `fixed-in-next-release` with a notice that it closes with the next release, and only a published release closes it (`close_with_release` of its `config.toml`). `SUPPORT.md`, `AGENTS.md`, `CONTRIBUTING.md` and the pull request template promise the same in every repository.

release-please makes no release of a change whose title is of a type that its notes hide: `docs`, `chore`, `build`, `test`, `ci`, `refactor` and `style`. An issue that only such a change fixes waits until some unrelated `feat` or `fix` comes along, and the release that closes it then shipped nothing for it ([#1234](https://github.com/Dennis-Otto/repo-blueprint/issues/1234)). Three issues of two repositories waited that way for up to two weeks, behind 48 and 32 commits that made no release.

The issue proposed a job of `issue-lifecycle.yml` after the assistant's own. That workflow is the issue assistant's template, though: the step *Check the issue assistant's set-up* of Lint keeps it equal to the template of the assistant's release, and only the refs of its actions may differ, so a job of the blueprint there fails Lint in every repository.

## Options

1. **A release for such a change:** the title decides whether a release comes, and it should stay that way.
2. **A check that rejects a closing keyword in such a title:** a docs fix does fix an issue.
3. **GitHub's own closing at the merge:** it would also close the issues whose fix still waits for its release.
4. **Another label that ends the wait:** the issue would stay open with nothing left to wait for.
5. **A job in `release.yml`:** it would race with the label, which a workflow of the same merge sets, and its failure would turn a release run red.
6. **A job in `issue-lifecycle.yml`, `needs: lifecycle`:** what the issue proposed, which the assistant's check refuses.
7. **A workflow of its own after each run of Issue lifecycle (`workflow_run`):** the run comes right after the label, the daily sweep of Issue lifecycle starts it too, and Issue lifecycle stays the assistant's template.

## Decision

Option 7, the workflow *Unreleased fixes* with `blueprint.py unreleased-fixes`. After a run of Issue lifecycle that passed, and not after a start of it by hand, which may be a dry run, it reads the open issues with the label and closes each, as completed, with one line such as "`#5` is the whole fix and is on `main`. A `docs` change makes no release, so this issue closes now.", and takes the label off, when:

- `close_with_release` is on in `config.toml` and not off in `config.project.toml`;
- at least one pull request of this repository that GitHub lists as its fix (`closedByPullRequestsReferences`) was merged into the default branch, and no open one names it; a fix that a closing by a release, or by this command, came after before the issue was last reopened doesn't count, as in the issue assistant, while a reopening after GitHub closed the issue at the merge of its fix keeps it;
- the message that release-please reads of each of them, the override of its description (`BEGIN_COMMIT_OVERRIDE`) or else its merge commit, has a title that parses, of a hidden type, without `!`, `BREAKING CHANGE:` or `Release-As:`, and no line below that title makes a release: such a line, a further commit of an override or a line of the description in a merge commit, keeps the issue waiting only when release-please makes a release of it, a type that its notes show (`feat`, `fix`, `perf`, `revert`) or a `!` (`matters()`). release-please reads every such line as a commit and makes no release of a type that it doesn't show, known or not, so a wrapped line of a description that starts with a word and a colon, such as `fragment: no user sees a change.`, makes none either ([#1280](https://github.com/Dennis-Otto/repo-blueprint/issues/1280));
- no word before a closing keyword that names the issue, such as *not* or *partly*, may deny the fix. The issue assistant reads such words more finely (`denies_closing`); here any doubt leaves the issue waiting.

A title that doesn't parse, a fix without a merge commit and more fixes than one query reads leave the issue waiting, as before. A start by hand takes its own `dry_run`.

**In a template, such as the blueprint, every fixed issue waits for its release.** A `ci`, `docs` or `chore` change of `template/`, or of a file that the template includes, reaches the other repositories only with a release, as their update bots take only released versions; #1036, a `ci:` title with 18 workflows of `template/`, is one. The command closes nothing in a repository with `copier.yml` at its root. That is smaller than a list of the paths that reach other repositories, which would have to follow every `[% include %]` of the template and read the files of each pull request, and it fails safe: an issue waits as it did. The cost is that a fix of the blueprint's own website waits too, until the next release, which comes with the next `feat` or `fix` of the blueprint.

## Consequences

An issue fixed by a change without a release closes within minutes of the merge, or with the next run of Issue lifecycle, which also closes the issues that waited before the release of this change. The notice of the assistant, that the issue closes with the next release, stays above the line that closes it: the assistant has no option for one comment in its place.

Each run of Issue lifecycle starts one run of *Unreleased fixes*, whose job skips after a failed run or a start by hand.
