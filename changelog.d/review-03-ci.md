### Bug fixes

- **A beta of a package for npm or PyPI is delivered:** with `BETA_CHANNEL`, the package had the version of the last release, which npm and PyPI refuse. It gets the version of the beta now, as a beta for HACS, the Chrome Web Store and Nextcloud does already, and a package of another version stops the release while it is still a draft.
- **A release that is built a second time holds only what the second build made:** an asset that only the first build had, such as the installer of a system whose job failed this time, stayed in the draft without a provenance, and the verification of the public release failed. The line about missing installers no longer stands twice in the notes.
- **The clean-up keeps the branch that an open pull request merges into,** such as one for an older version. It fails when GitHub refuses its list, rather than saying that there is nothing to clean up, and goes on when a cache is gone already.
- **`/fix` says so when the fix bot ran out of its time,** instead of answering with an empty comment.
- **The issue of a failing bot closes also when dozens of pushes came after the run that fixed it:** the nightly look reads every run of its page, no longer five.

### Performance

- **Hundreds of jobs a day less:** a bot that passes after a push starts no job of the bot-health bot any more. An issue of a bot that works again after a merge closes with its next scheduled run or in the nightly look, or at once when you start *Bot health* by hand.
- **The check `home-assistant` runs no longer a second time after a merge,** only in pull requests and each week.
