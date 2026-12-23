### Features

- **One command changes an answer:** `python3 .github/blueprint.py answer 'topics=python, pypi, cli'` opens the pull request with the new answer, where seven commands were needed before. A conflict stops it before the commit, and it names the files and the commands that are left. With `sample_code=false`, it keeps your code, which Copier deletes.
- **Another name or another owner:** `python3 .github/blueprint.py answer owner=NEW-OWNER` after a transfer, or `project_slug=NEW-NAME` after a renaming, moves the settings, the address of the website and the addresses in your own files, such as the badges of the README, and takes out the release app of the owner before, which can't work for another one. The [questions and answers](https://dennis-otto.github.io/repo-blueprint/faq.html#how-do-i-rename-the-repository-or-move-it-to-another-owner) list the steps around it.
- **The checks say what your machine lacks:** `scripts/check.sh` begins with the step *Tools*, which names the commands that set them up, such as `npm ci --ignore-scripts`. Until now it ran for a while, ended with *command not found*, and explained a problem of the code that wasn't there.
- **The first month in the documentation:** [the walkthrough](https://dennis-otto.github.io/repo-blueprint/own-account.html#9-the-first-change-and-the-first-release) goes on to the first change and the first release, and the questions and answers say how to maintain a repository with a second person. `CONTRIBUTING.md` of every repository says how a new dependency comes in, and `GOVERNANCE.md` has a place for further maintainers that every update keeps.

### Changed

- **No activation needed:** `scripts/check.sh` of a Python project finds the tools in `.venv` by itself, so the hook before a push also works from an IDE.
- **A machine that can't run a check leaves it to the CI:** Psalm on a PHP older than 8.3.16, such as that of Ubuntu 24.04, and the image of a container where Docker lacks its builder buildx. Both failed in a new repository.
- **After you leave the blueprint,** no pull request is told any more that a file belongs to it.

### Bug fixes

- **Python packages and GitHub Actions on Windows:** `pip install --require-hashes -r requirements-dev.txt` of a new repository failed, as the lock file lacked `colorama`, which build and pytest need there. `requirements-dev.in` belongs to the project, so a repository that exists adds the line `colorama` to it and runs `python3 .github/blueprint.py locks --compile --fix`.
- **Deleted sample files stay deleted:** the change of an answer, and `app register` and `app connect`, no longer bring back a file of the sample that the repository had deleted.
- **A package that npm skipped:** npm leaves an optional package whose download failed away without a word, such as the TypeScript compiler of the system. The step *Package lock* names it now, and the flaky-test bot runs the job again, where the step *Types* failed with an error that nobody could place.
