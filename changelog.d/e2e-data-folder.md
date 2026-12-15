### Bug fixes

- **The end-to-end test of an Electron app leaves no folder in the temp folder when it fails:** `scripts/e2e-app.mjs` shows the error and fails with exit code 1 once the app has closed, instead of ending Node at once, so that Playwright still removes the folder `playwright-artifacts-XXXXXX` that it made in the system's temp folder for the run. Before, each failed run left one behind.
