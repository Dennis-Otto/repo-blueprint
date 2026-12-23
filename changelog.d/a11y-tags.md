### Bug fixes

- **The update of the blueprint passes CodeQL in a repository that analyzes JavaScript:** the update to 1.34.0 stopped at a new alert in `.github/a11y/check.mjs`. The accessibility check now reads the tags of a page as a browser does, also those in upper case and an end tag with a space, so a page that loads a stylesheet or a script with such a tag is checked when that file changes.
