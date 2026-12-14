### Bug fixes

- The installed app of an Electron app has 15 minutes instead of 5 for the end-to-end test of the project, in the check *installers* of a pull request and in the build of a release: the test grows with the project, and a slow macOS runner no longer cancels one that would pass.
