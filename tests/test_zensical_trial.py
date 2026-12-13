"""Tests of scripts/zensical-trial.sh, the trial build of decision 0160, with a
zensical and a blueprint.py of the test in a repository of its own."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from shell import BASH

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/zensical-trial.sh"

pytestmark = pytest.mark.skipif(BASH is None, reason="the script runs in bash")

CONFIG = """INHERIT: base.yml
site_name: Demo
site_url: https://owner.github.io/demo/
repo_url: https://github.com/owner/demo
markdown_extensions:
  emoji: !!python/name:material.extensions.emoji.twemoji
"""
BASE = """plugins:
  i18n:
    languages:
      - locale: de
      - locale: en
        default: true
      - locale: fr
        build: false
"""
# A zensical that writes a page and a warning, and whose strict build fails.
ZENSICAL = r"""#!/usr/bin/env bash
if [[ "$1" == --version ]]; then echo "zensical, version 9.9.9"; exit 0; fi
echo "args: $*" >>"$TRIAL/calls.log"
mkdir -p site
echo '<html></html>' >site/index.html
printf '\033[33mWarning:\033[0m anchor does not exist 12\n'
echo "1 issue found"
[[ "$*" == *--strict* ]] && exit 1
exit 0
"""
# A blueprint.py that names each command it gets, and fails site-check.
BLUEPRINT = """import sys
from pathlib import Path

with open(Path(sys.argv[0]).resolve().parent.parent / "blueprint.log", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["website", "automation"]:
    Path(sys.argv[3]).mkdir(parents=True)
    (Path(sys.argv[3]) / "automation.md").write_text("# Automation\\n")
if sys.argv[1] == "site-check":
    print("site/index.html: no sitemap")
    sys.exit(1)
"""


def git(folder: Path, *arguments: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            *arguments,
        ],
        cwd=folder,
        check=True,
        capture_output=True,
    )


def test_the_trial_builds_a_copy_of_the_commit_and_sums_up_what_it_found(
    tmp_path: Path,
) -> None:
    repository = tmp_path / "repository"
    (repository / "docs").mkdir(parents=True)
    (repository / "docs/index.md").write_text("# Demo\n", encoding="utf-8")
    (repository / "mkdocs.yml").write_text(CONFIG, encoding="utf-8")
    (repository / "base.yml").write_text(BASE, encoding="utf-8")
    (repository / "blueprint.py").write_text(BLUEPRINT, encoding="utf-8")
    git(repository, "init", "--quiet")
    git(repository, "add", ".")
    git(repository, "commit", "--quiet", "--no-gpg-sign", "-m", "The website")
    (repository / "docs/index.md").write_text("# Not committed\n", encoding="utf-8")
    zensical = tmp_path / "zensical"
    zensical.write_text(ZENSICAL, encoding="utf-8", newline="\n")
    zensical.chmod(0o755)
    trial = tmp_path / "trial"
    environment = {
        **os.environ,
        "ZENSICAL": zensical.as_posix(),
        "TRIAL": trial.as_posix(),
    }
    assert BASH

    done = subprocess.run(
        [BASH, SCRIPT.as_posix()],
        cwd=repository,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert lines[0] == "Zensical: zensical, version 9.9.9"
    assert lines[1].startswith("Commit: ")
    assert lines[2:6] == [
        "Build: exit 0, 1 page(s), 1 warning(s); 1 issue found",
        "Strict build: exit 1",
        "Steps of blueprint.py after the build: exit 0",
        "site-check: exit 1",
    ]
    assert "      1 Warning: anchor does not exist N" in lines
    assert "site/index.html: no sitemap" in lines
    assert lines[-1] == f"The copy, the website and the logs are in {trial.as_posix()}."
    # The copy is that of the commit, with the page of the automation, and the checkout
    # stays as it was.
    tree = trial / "tree"
    assert (tree / "docs/index.md").read_text(encoding="utf-8") == "# Demo\n"
    assert (tree / "docs/automation.md").is_file()
    assert (repository / "docs/index.md").read_text(encoding="utf-8") == (
        "# Not committed\n"
    )
    assert not (repository / "site").exists()
    assert (trial / "blueprint.log").read_text(encoding="utf-8").splitlines() == [
        f"website automation {trial.as_posix()}/automation --site-name Demo"
        " --repository https://github.com/owner/demo --language en --language de",
        "website pages site --site-url https://owner.github.io/demo/"
        " --repository https://github.com/owner/demo",
        "website finish site --site-url https://owner.github.io/demo/ --nav mkdocs.yml",
        "site-check site",
    ]
    assert shutil.which("git")
