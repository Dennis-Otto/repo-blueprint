### Changed

- **A closed pull request of the upstream bot stays closed:** when the maintainer of a Nextcloud app closes the pull request for a new major version of Nextcloud, the bot opens no second one for that version every week, and comes back with the next one.
- **Release verification of an Electron app:** each `latest*.yml` must name the SHA-512 of the installers that the release has, by which an installed app accepts its update. A release whose installer changed after them fails the check, instead of leaving every installed app without the update.

### Bug fixes

- **The upstream bot finishes what a failed run left:** a pull request that it opened without auto-merge gets it in the next run. A pull request of a fork whose branch has the same name no longer stops the bot, and an `appinfo/info.xml` in which it can't raise `max-version` fails the run instead of announcing the support alone.
- **Release verification on npm:** it waits up to two and a half minutes for npm to show the version that was just published.
- **`blueprint.py adopt`:** it reads every tag of a repository, not only the first hundred, takes `beta.10` for newer than `beta.2`, and names a `.github/labels.toml` that it can't read instead of ending with a traceback. It also says when Git signs no commit, before the pull request of the adoption waits for a signature.
- **`blueprint.py app`:** it no longer asks you to sign in again when GitHub only didn't answer.
- **`blueprint.py best-practices`:** a link to a heading in angle brackets counts, and the bot writes only into an issue that a bot or someone of the repository opened.
- **Annotations of Node tests:** a test file with a `%` in its name gets its annotation at the line.
- **Binary files:** the icon of a macOS app, `.icns`, passes as a picture, and so do `.heic`, `.jxl`, `.aac` and `.eot`.
- **Welcome comment:** its link to `CONTRIBUTING.md` works in the mail and in the app of GitHub too.
