### Bug fixes

- An issue whose every fix makes no release, such as a `docs`, `chore` or `ci` change, no longer waits for good with `fixed-in-next-release`: right after Issue lifecycle, the new workflow *Unreleased fixes* closes it, with a line that says why. A fixed issue of a template, such as the blueprint, still waits for its release.
- The weekly check of the entry on bestpractices.dev also compares its license with the one of `REUSE.toml`, and its issue gives a differing license a line of its own and a link that proposes it.
- When the update of a repository fails its checks in Downstream, the headline names what failed in the step that failed, such as its first `FAIL:` line, not the hint of the PR coach at the end of the output.
