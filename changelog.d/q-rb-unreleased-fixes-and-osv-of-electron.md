### Bug fixes

- **An issue whose fix makes no release closes, whatever the lines of the fix's description say:** the workflow *Unreleased fixes* left an issue waiting for a release that never came when a line of its fix's description, wrapped in the merge commit, happened to start with a word and a colon, such as `fragment: no user sees a change.`. Such a line now keeps the issue waiting only when release-please makes a release of it, as for `fix: the crash` or `feat!: more`.
- **OSV-Scanner passes again for an Electron app:** the lock file of the Electron stack takes minimatch 11.0.10, which fixes its advisory, and accepts the two new advisories of tar 7 until 2027-01-05, as the other ones of tar 7: electron-builder still asks for tar 7, and only tar 8 fixes them.
