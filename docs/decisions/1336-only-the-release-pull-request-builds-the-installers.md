# Only the release pull request builds the installers, and the installed app has 15 minutes for the end-to-end test

- Status: accepted, amends [1180](1180-an-electron-app-ships-its-installers-in-its-release.md), amended by [1466](1466-a-runner-goes-to-what-can-still-change-a-merge.md), with which the check `installers` ends with a run that a newer push cancelled, and by [1472](1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md), with which the release pull request builds them once, when it is about to merge
- Date: 2026-12-14

## Context

[1180](1180-an-electron-app-ships-its-installers-in-its-release.md) builds the installers of an Electron app on Windows, macOS and Linux in every pull request and after every push to main, in the workflow *Installers*, whose job *installers* is a required check, and in every release, in the job *installers of the release* of `build-release.yml`. Both then run the step *Start the installed app*, which runs `node scripts/e2e-app.mjs --installed`: the whole end-to-end test of the project, `test/e2e.mjs`, against the installed app, under xvfb on Linux. The step ended after 5 minutes, and its job after 30.

That test is the project's own and grows with every feature that it tests. In Dennis-Otto/promptline, the one repository of the kind, the step passed on macOS in 230 to 280 seconds in December 2026, on Linux and Windows in about 3 to 4 minutes, and one pull request ran out of the 5 minutes at 313 seconds. A required check that runs out of time blocks the merge until it runs again, and a release whose installers fail stays a draft that nobody gets.

The same repository merges several pull requests of features a day, each of which, and each update of its branch, waited for three more runners, among them the macOS runners, of which an account gets the fewest, while its check already ran the whole end-to-end test against the build from the sources, in the step *App* on Linux. Its owner asked for the installers in the release pull request alone.

## Options

### The limit of the step

1. **Keep 5 minutes and run less of the test against the installed app,** such as only its start. The installed app is what users get, and the test of the build from the sources doesn't show a file that electron-builder left out or a package in the wrong list.
2. **A limit for each repository,** from a variable of the settings as code. Today the kind has one repository, and the workflow is the blueprint's, which a repository can't change.
3. **15 minutes for the step,** in both workflows. About three times the slowest passing runs on macOS, still within the job's 30 minutes: the other steps took about 4 to 5 minutes on macOS.

### Where the installers are built

1. **In every pull request, as before.** A change that breaks an installer fails in its own pull request, but every pull request waits for the three systems.
2. **In a pull request that changes what the installers hold,** by the paths of `electron-builder.yml`, `package.json`, the lock file and the scripts of the build. Every change of `src/` changes what they hold as well, so the paths would spare few pull requests, and a required check that a filter of paths leaves out never reports, which blocks the merge.
3. **In the release pull request alone, and by hand.** Every release passes them before it merges, and the pull request of a change waits only for its own checks.

## Decision

Option 3 of each.

The step *Start the installed app* ends after 15 minutes in `installers.yml` and in `build-release.yml`, with a comment that says why, and the job keeps its 30 minutes. As [1132](1132-each-check-ends-after-a-limit-measured-against-its-slowest-runs.md) says of every limit, it is a measurement: when the test comes near it again, it is measured anew.

*Installers* starts on each pull request and by hand, no longer after a push to main. Its legs run only in the release pull request, from the branch of the release bot in this repository, and in a run by hand, `gh workflow run installers.yml --ref BRANCH`, which builds them for any branch. Its required check *installers* is skipped with them in the pull request of a change, which GitHub counts as passed, as *fuzz* in the release pull request. The release pull request is built anew on main before it merges, so its installers are those of the release. The PR coach and `docs/releases.md` of a repository name the run by hand for the fix of a failed build of a release.

`tests/test_template.py` renders an Electron app and reads both: 15 minutes in both steps, below the limit of their jobs, and the condition of the release pull request on the legs and on the required check.

## Consequences

- A pull request of a change no longer waits for the installers of three systems, nor does the merge of the next one; the account's macOS runners stay free for the other checks.
- A change that breaks an installer, or the installed app on Windows or macOS only, fails in the next release pull request instead of its own, which then names no culprit: the run by hand on the branch of a suspect finds it.
- A slow macOS runner no longer cancels an end-to-end test that would pass, in the release pull request or in the build of a release.
- A test that hangs holds its runner up to 10 minutes longer before it fails.
- A repository of the kind gets both with the update of the next release; the update pull request's own run already has them, since a run of a pull request takes the workflow of its merge.
