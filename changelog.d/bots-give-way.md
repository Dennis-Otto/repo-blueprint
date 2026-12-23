### Features

- **New pictures give way to your work.** The pull request of the screenshot bot no longer merges in front of a pull request or a release whose checks are nearly done, which then had to run all of them again. It waits for a day at most, and merges at once while nothing else is about to.

### Bug fixes

- **Auto-merge that you turn off stays off.** A bot turned it on again with every update of its pull request: the bots of the screenshots, the diagrams, the fixes of `main`, a new Nextcloud and the update of the issue assistant. Now each turns it on once, when it opens the pull request, and after that you decide.
- **The line of the pull requests no longer stands still after a new render** of the screenshots that `main` had overtaken: the screenshot bot starts the branch bot.
- **`.tsx`, `.mts`, `.jsx` and `.cjs` files are indented by two spaces,** as `.ts` and `.js` files are, in every editor and by Biome. When a project has such files with four spaces, the fix bot formats them anew in the pull request of this update.
- **A release reaches the Chrome Web Store although GitHub fails for a moment** when the workflow asks for the state of its tag: it asks three times now, and says so when a tag that you typed doesn't exist.
- **The diagram bot takes pages whose names have blanks or umlauts,** such as `docs/Über uns.md`. It stopped at them with the message that they were no page of Markdown.
- **A closed Dependabot alert names the new end of its acceptance** once you extended it in `osv-scanner.toml`; its comment kept the date that had passed.
- **A tag with a wrong signature is called one** also when Sigstore didn't answer the first try; it was told as a tag that could not be checked. The update stopped either way.
