### Bug fixes

- The step *App* and the checks of the installers of an Electron app no longer expect the greeting of the example: `scripts/e2e-app.mjs` checks that the window opens and that its page reaches nothing of Node, and then runs the end-to-end test of the project, `test/e2e.mjs`, which a new app gets with the greeting of the example and changes with its own window. An existing app gets the file with the update, and replaces its test once it replaces the greeting.
