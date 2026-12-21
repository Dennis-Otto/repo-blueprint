### Bug fixes

- **Ruff 0.17.7 finds nothing in the files of the blueprint:** the check of the allowed actions no longer names its loop variable like an import of `blueprint/pages.py`, which Ruff 0.17.7 and newer report as F402 in `.github/blueprint/cli.py`. The update of the Python tools of a project, which brings that Ruff, passes again once the project takes this release.
