### Features

- An Electron app builds its installers on Windows, macOS and Linux only in its release pull request, and by hand for any branch with `gh workflow run installers.yml --ref BRANCH`: the pull request of a change no longer waits for three more systems, as its check already runs the end-to-end test of the project, and its required check *installers* is skipped there, which counts as passed.

### Bug fixes

- The installed app of an Electron app has 15 minutes instead of 5 for the end-to-end test of the project, in the check *installers* and in the build of a release: the test grows with the project, and a slow macOS runner no longer cancels one that would pass.
