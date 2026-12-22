### Features

- **A place for the project in three more files:** `SECURITY.md`, `GOVERNANCE.md` and `.gitignore` have two marked lines each, between which a repository writes its own: what a report of a vulnerability is about, what its decisions weigh and the files that only it ignores. Every update keeps them, and a pull request that changes only them gets no notice. An existing repository moves the lines that it wrote elsewhere in these files between the marked ones once, after the update.
- **Playwright in one pull request:** Renovate brings the image of Playwright together with the package of Node or Python that drives its browsers, which fail apart. Rules of the project for the same packages still win.

### Bug fixes

- **Chrome extension:** `scripts/load-extension.mjs` no longer raises a high alert of CodeQL, which stopped the first pull request of every new extension, and `scripts/chrome-for-testing.sh` downloads a Chrome again that a stopped run left in part.
- **Electron app:** the step *App* of `scripts/check.sh` runs the app with a folder of its own for its data, so it neither reads nor changes the settings of the installed app on the same machine. A repository that did this by hand in `scripts/e2e-app.mjs` can take the script of the blueprint.
- **Nextcloud app:** the tests have no limit on their memory on your machine, as in the CI; PHP stopped those of a larger app at 128 MB.
- **`SECURITY.md`:** the commands that verify a release without a package name its SBOM instead of `<asset>`, which the shell takes for a redirection.
- **New repositories:** the guide of an Electron app opens an unsigned app as macOS 15 asks for, the README of a Python package that no registry carries says how to install it, and npm and PyPI link the website of a package.
- **Git ignores what coding agents keep on the machine:** the worktrees of Claude Code and the notes of the Playwright MCP server.
