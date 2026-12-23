### Features

- **A release is out sooner, and the next one waits less.** On a busy day, each job waits a quarter of an hour for a runner, so the release waits for fewer of them: the job for a project's own assets runs only where the project has a `scripts/release-assets.sh`, and the verification and the bots after a release have a run of their own, *Release verification*, for which no other release waits. By the last 28 releases, one is public after 24 minutes instead of 38, and the next can start after 37 instead of 64.
- **Fewer runners that find nothing to do:** the job *dependabot alerts* runs every day and after a change of an `osv-scanner.toml`, no longer after every merge, *Unreleased fixes* only after a pull request that may have fixed an issue without a release, and the bot-health bot no longer for a run that a newer one replaced. On a busy day, that is some 750 jobs less in nine repositories.
- **The checklist says what comes first.** `python3 .github/blueprint.py checklist` listed some twenty steps, the badges between the secrets. Now it has three groups, *Needed for the bots and the releases*, *Once, as only a person can* and *Nice to have*, each with the count of what is left, and ends with the step that comes next.
- **An answer changes on Windows in a large repository too:** `python3 .github/blueprint.py answer` failed with `[WinError 206]` where a project has some 600 files of its own, as Copier names each of them on one command line. The command keeps them aside while Copier runs now.
- **The end-to-end test of an Electron app can run in parts side by side:** with `export const parts = 2` in `test/e2e.mjs`, the CI starts the app twice on the same runner, each part on a virtual screen of its own.
- **The fix of a vulnerability merges first.** The branch bot takes the pull requests that wait for auto-merge in the order in which it was turned on, so such a fix of Renovate waited behind every other one of the hours before. It goes to the front of the line now.

### Bug fixes

- **A title at which GitHub starts no workflow fails the check of the title.** With `[skip ci]` or one of its four other forms in the title or the description of a pull request, its merge would start neither the checks of `main` nor the release. For a description, such as release notes that Renovate quotes, the check warns.
- **A delivery to npm that npm answered with an error passes at its second try,** when npm took the version all the same: the job looks whether npm has the very same file.
