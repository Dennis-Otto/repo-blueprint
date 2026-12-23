# The Biome of a Node project leaves the files of the blueprint to the Biome of the blueprint

- Status: accepted, amends [0043](0043-a-node-package-lints-with-biome-and-installs-without-scripts.md) and follows up [1402](1402-the-code-of-the-blueprint-is-linted-with-the-ruff-of-the-blueprint.md)
- Date: 2026-12-21

## Context

[Decision 1402](1402-the-code-of-the-blueprint-is-linted-with-the-ruff-of-the-blueprint.md) left the code of the blueprint out of the Ruff of a project and checks it in the check *lint* with the Ruff of the blueprint, because a newer Ruff that Renovate brought failed on code that the project can't change. It named the same gap for the other tools of a project. Every kind of project, rendered from the template, shows which tool of a lock of the project's own, `package-lock.json`, `composer.lock` or `requirements*.txt`, reads a file that `.github/blueprint/owned.txt` lists:

- **Biome, in the four kinds of Node,** read every file of the blueprint outside `.github/` that it knows: `tsconfig.json` and `tsconfig.build.json`, `.bestpractices.json`, `.devcontainer/devcontainer.json` and its lock, `.markdownlint-cli2.jsonc`, `release-please-config.json`, `biome.jsonc`, the scripts of a Chrome extension and of an Electron app in `scripts/`, and the `vitest.config.ts` of a Worker. It formats and lints them, with the rules of its version. A new minor version of Biome can fail on them: Biome 2.6 began to format Markdown and YAML, which the blueprint renders in a format of its own, and the refresh of the lock files that brought it to the blueprint (#487) had to leave both out of `biome.jsonc`; a project whose refresh brought it first failed on files that only an update of the blueprint could change.
- **PHP CS Fixer, in a Nextcloud app,** reads none: `.php-cs-fixer.dist.php` takes the folder of the app with the finder of Symfony, which leaves out files and folders whose names begin with a dot, so `.github/psalm/` and `.php-cs-fixer.dist.php` itself stay out; `php-cs-fixer list-files` names only `lib/` and `tests/`.
- **Psalm** analyses `lib/`, the `projectFiles` of `psalm.xml`. Its second run analyses the canary in `.github/psalm/canary/` with the plugin `.github/psalm/NextcloudTaintPlugin.php`, on purpose with the Psalm of the app: the canary proves that the Psalm that guards the app still finds every path of tainted input that it expects, and no other.
- **PHPUnit, tsc, node:test and Vitest** read only the code and the tests of the project: `tsconfig.json` takes in `src` and `test`, without JavaScript, so tsc never reads the scripts of the blueprint or `vitest.config.ts`.
- **mypy and pytest** read only the code and the tests of the project, by `files` and `testpaths` of `pyproject.toml`.
- **The Electron app, the Worker, the container and the GitHub Action** add electron-builder and Wrangler, which read the settings of the project, `electron-builder.yml` and `wrangler.jsonc`; hadolint, which lints the `Dockerfile` of the project in the image that the workflow of the blueprint pins; and the tools of a Python project.
- **No lock of a project has ESLint.** The other linters of every kind, such as actionlint, REUSE, markdownlint and zizmor, come pinned from the workflows and the lock files of the blueprint, and ShellCheck from the image of the runner.

A tool reads its own settings, which no other version can read in its place: `biome.jsonc`, `tsconfig.json` and `tsconfig.build.json`, `vitest.config.ts`, `phpunit.xml`, `psalm.xml`, `.github/psalm/canary.xml` and `.php-cs-fixer.dist.php`, and the plugin of Psalm. Of them, only `biome.jsonc` was also formatted and linted, by its own Biome.

## Options

1. **Keep it.** A new version of Biome that formats or flags a file of the blueprint holds its update in every Node project until a release of the blueprint arrives.
2. **The Biome of the project leaves out the files of the blueprint, with nothing in their place.** The updates pass, but a pull request that changes such a file passes with any format.
3. **It leaves out the files that Biome reads today, by their extensions, and the check *lint* checks them with the Biome of the blueprint.** A newer Biome that learns a new language, as 2.6 learned Markdown and YAML, reaches the other files of the blueprint again.
4. **It leaves out every file of the blueprint outside `.github/` by name, and the check *lint* checks them with the Biome of the blueprint**, from a lock of the blueprint that the update brings with the files.

## Decision

Option 4. `biome.jsonc` lists each file of the blueprint outside `.github/` other than its Markdown and YAML, which it leaves out by their kind already, from the same list as `.github/blueprint/owned.txt`, so a new file of the blueprint stays out without a change of the settings. Biome reads `biome.jsonc` in any case, so an override turns its formatter, its linter and its assist off for that file alone: the Biome of the project only takes its settings from it.

The step *Lint the code of the blueprint* of the check *lint*, which checks the Python code of the blueprint with its Ruff, gets a part for Biome, which runs where the lock of that Biome is: it installs the Biome of `.github/biome-package.json` and `.github/biome-package-lock.json` with `npm ci --ignore-scripts`, which checks the hash of each package, outside the checkout, and checks every file of the blueprint outside `.github/` with the settings of `.github/biome-blueprint.jsonc`: the rules of `biome.jsonc` and the indentation of `.editorconfig`, which Biome finds only beside its settings, so the file states it.

The template takes the Biome of that lock, with its packages and hashes, from the lock of the blueprint's Node stack, with which the tests of the blueprint check these files before its release; Renovate moves it there with the other tools of the Node packages. The names keep both files from Renovate, the refresh of the lock files and the dependency graph of GitHub, which read files named `package.json` and `package-lock.json`, so only an update of the blueprint moves them.

The settings of the other tools stay where they are, and so does the canary of Psalm. A newer tool of the project can fail on its settings only when they no longer mean what they meant, which these tools do in a major version, and then the project needs new settings from the blueprint for that version in any case. The canary would lose its point with another Psalm.

## Consequences

- An update of Biome in a Node project fails only on the code of the project, which the fix bot fixes by the autofix of the step *Lint and format*, and merges by itself.
- The files of the blueprint stay checked in every Node project, by the Biome and the rules with which the blueprint released them; a pull request that changes one fails the check *lint* on a finding.
- A new version of Biome that fails on a file of the blueprint fails first in the update of the Node stack of the blueprint, whose tests run the Biome of the blueprint on the files of every kind of Node, and the release brings the fix with that Biome.
- A file of the project's own keeps the Biome and the settings of the project, in `scripts/` and beside the files of the blueprint as well.
- A new version of Psalm whose taint analysis changes still fails the canary of a Nextcloud app, until the blueprint follows its plugin or its expectations: by design, since the analysis of the app changed too.
