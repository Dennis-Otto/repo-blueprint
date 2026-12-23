---
description: "A template for a desktop app of Electron in TypeScript: the app started in Electron in every check, its installers for Windows, macOS and Linux built in the release pull request and attested in every release, from which the installed app updates itself."
---

# Electron app template with installers for Windows, macOS and Linux

A desktop app of Electron in TypeScript on Node 24, with the defaults of Electron's security checklist. The release pull request builds its installers on Windows, macOS and Linux and starts the installed app there, and every release carries them, attested like every other asset, with the files from which the installed app updates itself.

## Start one

```sh
uvx --from copier==9.19.1 copier copy --data project_type=electron-app gh:Dennis-Otto/repo-blueprint my-app
cd my-app
python3 .github/blueprint.py create
```

With [uv](https://docs.astral.sh/uv/) and the GitHub CLI, as [the quick start](../guide.md#start-a-repository) shows. Copier asks for the name, the owner and the other answers, and `create` makes the repository on GitHub, applies the settings as code and prints the checklist.

## What you get

- **The example:** a window that greets, in three parts, as Electron runs them: the main process in `src/main/`, the preload script in `src/preload/index.cts` and the page in `src/renderer/`, with code for all of them in `src/shared/`. Every page runs in the sandbox of Chromium, with context isolation and without Node, and reaches the app only through the calls of `window.app` that the preload script gives it. The pages come from `app://bundle/` rather than `file://`, under a Content Security Policy without inline script, and the app blocks every navigation away, every new window and every permission. `npm start` runs it. Replace the greeting with the real app; its tests show how to test the main process with fakes of Electron.
- **The steps of `scripts/check.sh` for this kind,** the same on your machine and in the CI: those of a Node package, the lock file, Biome, tsc and node:test with every line, branch and function covered, and then *App*. It builds the app and starts it in Electron with `scripts/e2e-app.mjs`, which fails when the page reaches `require`, `process` or anything else of Node, and then runs the end-to-end test of the project, `test/e2e.mjs`, against its window: the example's greets through it. A test that takes minutes can run in parts: `test/e2e.mjs` exports how many it has, such as `export const parts = 2`, and its default export gets the number of the part to run as its third argument, or 0 for the whole test. The CI then runs the parts side by side on the same runner, each in an app of its own on a virtual screen of its own; on Windows, on macOS and on your screen, the whole test runs in one app. The entries of the processes, `src/**/index.ts` and the preload script, which only Electron runs, are what this step covers. `npm ci --ignore-scripts` leaves out the download of Electron with the install script of its package, so `scripts/fetch-electron.mjs` runs that script on purpose, which checks the binary against the checksums of the locked package.
- **The installers:** `scripts/build-installers.sh` builds those of the system that runs it with [electron-builder](https://www.electron.build/), by `electron-builder.yml`: an `.exe` of NSIS for Windows, a `.dmg` and the zip of the updates for macOS on Apple silicon and on Intel, and an AppImage for Linux, each with the `latest*.yml` from which an installed app learns of a release. They are unsigned until the secrets of a signature are set; `docs/releases.md` of the new repository says how to open them and what a signature needs.
- **Workflows of this kind:** *Installers* (`installers.yml`), which builds the installers in the release pull request, and by hand for any branch, on Windows, macOS and Linux, starts the installed app there and keeps them for a week as artifacts, and the newest Node on `main` (`newest-node.yml`).
- **The steps of every kind:** the text files, the diagrams, the pages in one column, the files of the project, the fragments of the changelog, the accepted advisories, the lock files, the version, the Git hooks, ShellCheck for the shell scripts and the strict build of the website.
- **On your machine:** Node 24 or newer.
- **Everything that every repository gets:** the PR coach and the fix bot, the release bot, Renovate, the settings as code, the issue assistant, the website in English and German, the security checks and the blueprint bot, as [the guide](../guide.md#what-a-new-repository-gets) lists them.

## The checks that a pull request needs

The ruleset *Protect main* of `.github/repository.toml` lets a pull request merge once these checks pass:

- `check (node)`: `scripts/check.sh` with the tools of Node, the app started in Electron on Linux included.
- `installers`: the installers built on Windows, macOS and Linux, each in a job of its own, and the installed app started there; in the release pull request only, and skipped, which counts as passed, in that of a change. It needs those of the systems that the release needs, and only warns of another one, as the next section says.
- `lint`, `diagrams`, `docs`, `conventional title`, `codeql`, `dependency-review` and `gitleaks`, which every kind needs: every linter in one job, the pictures of the diagrams, the strict build of the website, the title of the pull request with its entry in the changelog, CodeQL, the review of new dependencies and the secret scan.

## Delivery

Merging the release pull request publishes the release. Its isolated build builds the installers from the signed tag, each on Windows, macOS and Linux, in jobs with a token that may only read and no secret, and starts the installed app on each. The job that attests the release then takes them, attests them with the SBOMs and the signed provenance of SLSA Build Level 3 and attaches them, and *Verify the release* checks that an installer of each system is there and that each `latest*.yml` names the version, installers of the release and the SHA-512 of each, without which an installed app refuses the update. An installed app reads them with [electron-updater](https://www.electron.build/docs/features/auto-update/) and updates itself: on Windows and Linux unsigned, on macOS only once the app is signed. Harden-Runner records the traffic of the builds on Windows and macOS, where it can't block. [Decision 1180](../decisions/1180-an-electron-app-ships-its-installers-in-its-release.md) records why.

### Systems that a release may go without

The release needs the installers of every system, unless the repository variable `INSTALLERS_REQUIRED` names some of `windows`, `macos` and `linux`, apart by spaces, under `[variables]` of `.github/repository.project.toml`, which the settings bot applies:

```toml
[variables]
INSTALLERS_REQUIRED = "windows"
```

The installers of another system are still built, in the release pull request and in the release, but may fail or find no runner, as the macOS runners of an account often don't: the check *installers* passes with a warning that names the system and why, such as *not acquired by Runner*, and the release takes the installers that are there, says in its notes which systems it goes without, and publishes. *Verify the release* checks each system whose installers the release has, and every system that it needs. An app installed on a system that a release goes without finds no `latest*.yml` for it there and stays on its version until a release brings them again. [Decision 1364](../decisions/1364-a-release-may-go-without-the-installers-of-a-system.md) records why.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-an-electron-app-reaches-its-users.dark.svg">
  <img src="../images/diagrams/how-an-electron-app-reaches-its-users.svg" alt="How an Electron app reaches its users: The release pull request builds the installers on Windows, macOS and Linux and starts the installed app on each. Merging it publishes the release, whose isolated build builds the installers from the signed tag on each system; the job that attests the release attests and attaches them with the files of the updates. Verify the release checks them, and the installed app updates itself from the latest release.">
</picture>

## Once by hand

`python3 .github/blueprint.py checklist` ticks off each step that it can see and names the rest, each with its link: the release app of the owner with its private key, as [your own account](../own-account.md) shows, the token of the issue assistant unless its AI is off, OpenSSF Best Practices, the REUSE API and the social preview.

This kind adds these steps:

- After the first release, try an installer by hand on each system that the app is for; they are unsigned until the secrets of a signature are set, and `docs/releases.md` of the new repository says how each system opens one.

GitHub can't see whether you tried them, so the checklist names it as a step that it can't tick off.

## A real repository

<!-- --8<-- [start:real-repository] -->

[Promptline](https://github.com/Dennis-Otto/promptline) is made from the blueprint: an AI-first vector editor for xTool lasers whose chat draws parametric designs.

<!-- --8<-- [end:real-repository] -->

How the blueprint compares with other templates: [the comparison](../compare.md).
