### Features

- **`blueprint.py website finish --nav mkdocs.yml` writes `llms.txt` from the menu of `mkdocs.yml`:** a build with another generator no longer needs a file of JSON with the menu of each language; the titles, their translations in each further language, the addresses and the descriptions come from the `nav`, the i18n plugin and the built pages, so `llms.txt` is the same as the one that the hooks of MkDocs write.

### Bug fixes

- **A strict build no longer fails on the script of Google's ads in the player of Zensical's theme:** the privacy plugin leaves `imasdk.googleapis.com` alone, which it couldn't download, and which no page loads, as no page plays ads; a build with MkDocs doesn't change.
