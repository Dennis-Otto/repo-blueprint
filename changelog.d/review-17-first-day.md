### Features

- **A package whose name is taken:** the preflight of `create`, and `python3 .github/blueprint.py doctor`, ask PyPI or npm whether somebody has the name of a new package already, and warn. Before, only the first release found out, and until then the README told everybody to install the package of somebody else.
- **The bug form of a new repository asks for what a bug depends on:** the version of Home Assistant, of Nextcloud and PHP, of Python or Node, the browser, the system, the runner or the container engine, by the kind of project. Its field *Area*, which offered nothing but *Other*, starts with *Documentation*, and `.github/labels.toml` shows how to add an area. The forms belong to the project, so an existing repository keeps its own. `SUPPORT.md` of an Electron app asks for the system, that of a Chrome extension for the browser.
- **A form for questions:** a repository without discussions gets the issue form *Question*, and `SUPPORT.md` leads to it. Before, nobody could ask one there.

### Changed

- **No website without its address:** a repository whose answer `homepage` is empty no longer turns GitHub Pages on, which published the first page of the website although the answer said none. A website that is published already stays.
- **Home Assistant integrations:** an update of the `requirements` in the `manifest.json` merges itself once every required check passes, as every other update does. It waited for the maintainer, although the check *home-assistant* installs the requirements on the oldest Home Assistant that `hacs.json` names.

### Bug fixes

- **The first checks of a new repository:** a name that ends with a punctuation mark, such as *Hello!*, failed the check *lint*, and a description with a tag, a star or a link of Markdown, such as "Converts <xml> files", lost words in the README or failed the check *docs*. Both show as they were typed.
- **Electron apps:** a new app whose name or owner consists of digits, such as `2048`, builds its installers.
- **Chrome extensions:** the page that sets up the Chrome Web Store names a provider that Google takes also for a name of fewer than four characters or one that starts with `gcp-`.
- **Nextcloud apps:** tests that hang with the newest or the oldest PHP open the issue of the workflow *Newest PHP*. Until now the run was red, and nobody heard of the PHP with which the tests hang. A package for the App Store leaves the `osv-scanner.toml` of the project out, and Psalm checks an app whose oldest PHP is 8.3 or newer for that PHP, no longer for 8.2, by the lowest PHP that its `composer.json` requires.
- **A project named by a word of Python,** such as *Import*, gets a package that Python can import, `py_import`, and Copier refuses such a name for the package and for the domain of an integration.
- **Containers:** without Docker, or while its engine doesn't run, `scripts/check.sh` says so and goes on with the other checks, as the CI builds the image. It ended there, and the PR coach blamed an instruction of the `Dockerfile`.
- **A download that hangs:** the weekly tests on the newest PHP, Node and Python, and the check *lint*, end it after five minutes, so that its second try still runs.
- **The check of the workflows** no longer accepts a dangerous start of the screenshot bot, which starts only after a push, on its schedule and by hand.
