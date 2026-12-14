# The installed app has 15 minutes for the end-to-end test of the project

- Status: accepted, amends [1180](1180-an-electron-app-ships-its-installers-in-its-release.md)
- Date: 2026-12-14

## Context

[1180](1180-an-electron-app-ships-its-installers-in-its-release.md) builds the installers of an Electron app on Windows, macOS and Linux in every pull request, in the workflow *Installers*, and in every release, in the job *installers of the release* of `build-release.yml`. Both then run the step *Start the installed app*, which runs `node scripts/e2e-app.mjs --installed`: the whole end-to-end test of the project, `test/e2e.mjs`, against the installed app, under xvfb on Linux. The step ended after 5 minutes, and its job after 30.

That test is the project's own and grows with every feature that it tests. In Dennis-Otto/promptline, the one repository of the kind, the step passed on macOS in 230 to 280 seconds in December 2026, on Linux and Windows in about 3 to 4 minutes, and one pull request ran out of the 5 minutes at 313 seconds. A required check that runs out of time blocks the merge until it runs again, and a release whose installers fail stays a draft that nobody gets.

## Options

1. **Keep 5 minutes and run less of the test against the installed app,** such as only its start. The installed app is what users get, and the test of the build from the sources doesn't show a file that electron-builder left out or a package in the wrong list.
2. **A limit for each repository,** from a variable of the settings as code. Today the kind has one repository, and the workflow is the blueprint's, which a repository can't change.
3. **15 minutes for the step,** in both workflows. About three times the slowest passing runs on macOS, still within the job's 30 minutes: the other steps took about 4 to 5 minutes on macOS.

## Decision

Option 3. The step *Start the installed app* ends after 15 minutes in `installers.yml` and in `build-release.yml`, with a comment that says why, and the job keeps its 30 minutes. As [1132](1132-each-check-ends-after-a-limit-measured-against-its-slowest-runs.md) says of every limit, it is a measurement: when the test comes near it again, it is measured anew. `tests/test_template.py` renders an Electron app and reads 15 minutes in both steps, below the limit of their jobs.

## Consequences

- A slow macOS runner no longer cancels an end-to-end test that would pass, in a pull request or in the build of a release.
- A test that hangs holds its runner up to 10 minutes longer before it fails.
- A repository of the kind gets the limit with the update of the next release; the update pull request's own check already has it, since a run of a pull request takes the workflow of its merge.
