"""What the processes of one run of the tests share.

pytest-xdist runs the tests in a process for each core. A folder that is slow to make
and that many tests read, such as the blueprint rendered as a project of a kind, is
made once for the whole run: by the first process that asks for it, while the others
wait until it is done.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from jinja2 import ChoiceLoader, FileSystemLoader
from jinja2.sandbox import SandboxedEnvironment

from blueprint.github import API_VERSION_HEADER

# How long a process waits for a folder that another one makes; a render takes
# seconds, and pytest-timeout ends the test long before.
PATIENCE = 600.0
# How often a process that waits looks whether the folder is done.
INTERVAL = 0.05

ROOT = Path(__file__).parents[1]
# The variables that point Git at a repository whatever folder it runs in, such as
# GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE: Git sets GIT_DIR for its hooks in a
# worktree, such as the one before a push that runs these tests, and an agent sets
# GIT_DIR and GIT_WORK_TREE for a worktree in a container. tests/conftest.py takes them
# from every test, or the git init and the commits of a test in a repository of its own
# would land in the blueprint's: its configuration rewritten, its branch with the
# commits of the test.
GIT_REPOSITORY_VARIABLES = subprocess.run(
    ["git", "rev-parse", "--local-env-vars"], capture_output=True, check=True, text=True
).stdout.split()
# Their values as the run got them, before any test: they may be what finds the
# blueprint's own checkout, as in a container.
OWN_REPOSITORY = {
    name: os.environ[name] for name in GIT_REPOSITORY_VARIABLES if name in os.environ
}


# The parser of libyaml, which the wheels of PyYAML bring, with the same results: ten
# times as fast as that of Python, and the tests parse each workflow of each kind of
# project. A PyYAML without it, built from source, takes the one of Python.
YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load_yaml(text: str) -> Any:
    """What yaml.safe_load reads, with the fastest parser that PyYAML has."""
    return yaml.load(text, Loader=YAML_LOADER)


def blueprint_environment(*folders: Path) -> SandboxedEnvironment:
    """Jinja as Copier renders the template, with the delimiters and the filters of the
    blueprint, from the folders and then the blueprint's files."""
    questions = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    return SandboxedEnvironment(
        loader=ChoiceLoader([*map(FileSystemLoader, folders), FileSystemLoader(ROOT)]),
        extensions=["jinja2_ansible_filters.AnsibleCoreFiltersExtension"],
        **questions["_envops"],
    )


# The start of the block on: of a workflow of the blueprint of which no job runs in the
# blueprint itself: there it starts only by hand, and the template gives a repository
# its real triggers in place of these lines (decision 0179).
BY_HAND = (
    blueprint_environment()
    .from_string('[%- from "includes/replace.jinja" import by_hand -%]{= by_hand =}')
    .render()
)


def in_a_repository(name: str) -> str:
    """A workflow of the blueprint, such as ci-node.yml or newest-node.yml, as its
    template renders it for a repository in the first slot of schedules, where each
    cron stays as it is: with the real triggers of a workflow that starts only by hand
    in the blueprint itself, and without the lines that only the blueprint has."""
    folder = ROOT / "template/.github/workflows"
    # The checks of each kind are the one ci.yml; the name of the template of another
    # workflow may carry its condition, such as [% if stack == 'node' %]newest-node.yml.
    template = folder / "ci.yml.jinja"
    if not name.startswith("ci-"):
        (template,) = [
            path
            for path in folder.glob("*.jinja")
            if path.name == f"{name}.jinja" or f"%]{name}[%" in path.name
        ]
    return (
        blueprint_environment()
        .get_template(template.relative_to(ROOT).as_posix())
        .render(
            ci_workflow=name.removeprefix("ci-").removesuffix(".yml"), schedule_slot=0
        )
    )


def set_up_of(check: str) -> str:
    """The set-up of scripts/check.sh: all of it before its first step, which only a
    kind of project with tools of its own begins with the step Tools."""
    return check[: check.index('\nstep "') + 1]


def without_the_version(arguments: Sequence[str]) -> list[str]:
    """The command as the simulated shells of the tests write it down: a call of gh api
    without the version of the API that it asks for at its end, and a call that
    doesn't ask for it fails the test (decision 0125)."""
    command = list(arguments)
    if command[:2] != ["gh", "api"]:
        return command
    assert command[-2:] == ["--header", API_VERSION_HEADER], f"no version: {command}"
    return command[:-2]


def git_environment(repository: Path) -> dict[str, str]:
    """The environment of git in the repository: in the blueprint's own checkout with
    the variables that point Git at it, as the run got them, in any other without."""
    if repository.resolve() == ROOT.resolve():
        return {**os.environ, **OWN_REPOSITORY}
    return dict(os.environ)


def run_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The temporary folder of the whole run: with pytest-xdist, the folder that holds
    the one of each process, else the one of pytest itself."""
    folder = tmp_path_factory.getbasetemp()
    return folder.parent if "PYTEST_XDIST_WORKER" in os.environ else folder


def once(folder: Path, make: Callable[[Path], object]) -> Path:
    """The folder, which make fills in the first process that asks for it. The others
    wait until it is done, and a folder whose making failed fails for each of them."""
    claim = folder.with_name(f"{folder.name}.claim")
    done = folder.with_name(f"{folder.name}.done")
    failed = folder.with_name(f"{folder.name}.failed")
    try:
        # Making a folder is atomic: of the processes that try at once, one succeeds.
        claim.mkdir(parents=True)
    except FileExistsError:
        deadline = time.monotonic() + PATIENCE
        while not done.exists():
            if failed.exists():
                raise RuntimeError(
                    f"Making {folder} failed in another process of the tests: "
                    + failed.read_text(encoding="utf-8")
                ) from None
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"Another process of the tests didn't make {folder} within"
                    f" {PATIENCE:.0f} seconds."
                ) from None
            time.sleep(INTERVAL)
        return folder
    try:
        make(folder)
    except BaseException as error:
        failed.write_text(f"{type(error).__name__}: {error}", encoding="utf-8")
        raise
    done.touch()
    return folder


def npm_ci(npm: str, folder: Path) -> None:
    """Installs the locked packages of the folder, without their scripts. By itself, npm
    waits five minutes for a download that stalls, as long as pytest-timeout lets a test
    run, gives up on a package that stalls halfway, and waits for a connection that
    stalls without an end: a download gets 30 seconds, and npm a second try after one
    that failed or ran for 90, as in the workflows (decision 1440). On Windows the first
    try has no limit: a busy disk takes longer there, and the end of a try would reach
    only the cmd that starts npm. The failure of the test says what npm said."""
    command = [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
    said = []
    for limit in (None if os.name == "nt" else 90, None):
        try:
            done = subprocess.run(
                [*command, "--loglevel=error"],
                cwd=folder,
                env={**os.environ, "NPM_CONFIG_FETCH_TIMEOUT": "30000"},
                capture_output=True,
                encoding="utf-8",
                timeout=limit,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            said.append(str(error))
            continue
        if not done.returncode:
            return
        said.append(f"npm ci ended with {done.returncode}: {done.stderr}")
    pytest.fail("\n".join(said))


def copy_of(repository: Path, folder: Path) -> None:
    """The files of a Git repository as Git sees them, changes not yet committed
    included, without what .gitignore leaves out: Copier renders such a folder as it
    is, where it clones a repository and runs Git a hundred times for each render."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=repository,
        capture_output=True,
        check=True,
        env=git_environment(repository),
    ).stdout.decode("utf-8")
    folder.mkdir(parents=True, exist_ok=True)
    for name in filter(None, listed.split("\0")):
        source = repository / name
        # A file deleted but not yet committed is listed, and is no more.
        if source.is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, folder / name)
