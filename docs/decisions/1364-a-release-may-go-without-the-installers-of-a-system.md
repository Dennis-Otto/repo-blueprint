# A release may go without the installers of a system that INSTALLERS_REQUIRED leaves out

- Status: accepted, amends [1180](1180-an-electron-app-ships-its-installers-in-its-release.md)
- Date: 2026-12-14

## Context

[1180](1180-an-electron-app-ships-its-installers-in-its-release.md) builds the installers of an Electron app on Windows, macOS and Linux, and [1336](1336-only-the-release-pull-request-builds-the-installers.md) does so in the release pull request alone. The workflow *Installers* has a leg for each system, `installers (windows)`, `installers (macos)` and `installers (linux)`, and the one required check *installers*, which passes only when `needs.build.result` is `success`. The release builds them again in `build-release.yml`, in the legs *installers of the release* with `fail-fast`, and its job *assets*, which attests and attaches them, runs only when no job that it needs failed; the job *publish the release* of `release.yml` then needs the whole build to pass.

In December 2026 GitHub gave Dennis-Otto/promptline, the one repository of the kind, no macOS runner for its release pull requests, again and again: the leg of macOS waited 20 minutes and ended with the annotation *The job was not acquired by Runner of type hosted even after multiple attempts*. The API names its conclusion `cancelled` with no step and no runner, and `needs.build.result` read `abandoned`, so *installers* failed although Windows and Linux had passed, and every release waited. Its owner asked for macOS and Linux to be optional, as for now only Windows matters.

A required check can't be a leg itself: in the pull request of a change the legs are skipped and named `installers (${{ matrix.system }})`, which no rule of `main` could ask for.

## Options

1. **`continue-on-error` on the legs of the optional systems, alone.** GitHub's own way for a leg that may fail: its failure fails neither the run nor its `fail-fast`, and `needs` reads `success`. But a leg that no runner took never fails; it ends as `abandoned`, which `continue-on-error` doesn't cover, and the sum of the legs says nothing of which system ended how, so the check could name no reason.
2. **The result of each leg from the API.** The required check lists the jobs of its attempt of the run, with `actions: read`, which keeps the legs that passed in an earlier attempt, and reads the annotation of a leg that ran no step, with `checks: read`. It knows each system, its conclusion, the step that failed and what GitHub said. The release, though, can't publish by a check: its build is a reusable workflow, which fails as a whole by any of its jobs.
3. **The artifacts.** Each leg keeps its installers as the artifact `installers-<system>`, with the `latest*.yml` of its system, and only one that passed has it. The job *assets* of the release takes them all into the folder of its assets already, and the `latest.yml`, `latest-mac.yml` and `latest-linux.yml` there say which systems built them, whatever became of the legs. A folder for each artifact would say it by name, but the pinned `actions/download-artifact` leaves a single artifact without its folder.

## Decision

The repository variable `INSTALLERS_REQUIRED` names the systems whose installers a release needs, apart by spaces, such as `windows`; without it, every one, as before. A project sets it under `[variables]` of `.github/repository.project.toml`, which the settings bot applies. Each place reads the names in any case and apart by spaces or commas, as the `contains()` of the expressions does, and a name that is no system, or a value that names none, fails the check and the build.

Each part takes the option that fits it, all three together:

- **The legs** of both workflows have `continue-on-error: ${{ !contains(vars.INSTALLERS_REQUIRED || 'windows macos linux', matrix.system) }}`. A failed leg of an optional system fails no run, so the flaky-test bot doesn't run it and the required check again, and in the release it cancels no other leg; a leg that the release needs still cancels the others there.
- **The required check *installers*** reads each leg from the API (option 2): a system that the release needs and whose leg didn't pass fails it, with the step that failed or GitHub's annotation, and with the words of a job that only sums up the others, which the flaky-test bot doesn't count; another system writes a warning and a line of the summary with the same reason. Should GitHub not list the jobs three times, the sum of the legs decides, in which an optional leg that failed reads as passed.
- **The release** decides by the artifacts (option 3). The job *assets* runs once the assets of the project are built, whatever became of the installers, and its step *Check the installers of each system*, right after the download, looks for the `latest*.yml` of each system: one that the release needs and lacks fails it, another one is a warning, and the notes of the release name the systems that it goes without. The build says in its output `attached` whether the job *assets* passed, and *publish the release* runs when the build passed or `attached` is `true`, as a leg that no runner took may fail the build as a whole after its assets are attached.
- **The verification** checks each system whose installers or `latest*.yml` the release has, in full, and each system that it needs; one that `INSTALLERS_REQUIRED` leaves out may lack them all.

The update of an installed app stays as it was for every system that the release has: each `latest*.yml` names only installers of the same release. An app on a system that the release goes without finds no `latest*.yml` for it in the latest release, which electron-updater reports as an error that the app of the template only logs, and it stays on its version until a release brings its installers again. Copying the files of an earlier release would give them the provenance of a build that didn't make them.

`tests/test_installers.py` runs the step of the required check and those of the job *assets* with the fake gh, `tests/test_verify_release.py` the verification with and without the variable, and `tests/test_template.py` reads the conditions in an Electron app.

## Consequences

- A release pull request whose macOS runner never comes merges once the systems of `INSTALLERS_REQUIRED` passed, and its release publishes with the installers that it has.
- A user of a system that a release goes without finds no installer of that version, and an app installed there no update, until a release brings them again; the notes of the release say so.
- A failure of an optional system shows only as a warning of the check, a red leg that no rule waits for and a line in the notes, so nobody needs to fix it at once, and nobody may notice that it stays broken.
- The required check needs `actions: read` and `checks: read`, which only read the jobs of its own run.
- A run of the release whose optional leg no runner took may still end red while its release is public, which the bot for failed releases leaves alone, as that leg ended without a step.
- A repository of the kind gets this with the update of the next release; without the variable, nothing changes for it.
