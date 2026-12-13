### Bug fixes

- The check with the newest Node gives an Electron app its screen and its sandbox, as the CI does: a start of the app without Playwright, such as a second start that hands a file to the app that runs, no longer ends by a signal on Ubuntu 24.04.
