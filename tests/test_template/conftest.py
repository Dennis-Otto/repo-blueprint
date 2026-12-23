"""The fixtures of the tests of the template: the copy of the blueprint from which they
render, and the projects that they share."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import pytest
import workflow_steps
from shared import (
    copy_of,
    once,
    run_folder,
)
from shell import BASH, in_bash

from test_template.rendering import (
    ANSWERS,
    KINDS,
    PLAIN_DESCRIPTION,
    PLAIN_NAME,
    ROOT,
    Template,
    biome_of,
    render,
)


@pytest.fixture(scope="session", autouse=True)
def template(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The files of the blueprint, copied once for the whole run into a folder without
    Git, from which render() renders. The copy of the Mutation workflow has no Git, and
    renders as it is."""
    if (ROOT / ".git").exists():
        Template.folder = once(
            run_folder(tmp_path_factory) / "copy-of-the-blueprint",
            lambda folder: copy_of(ROOT, folder),
        )
    yield Template.folder
    Template.folder = ROOT


class Projects(Mapping[str, Path]):
    """The project of each kind, rendered when a test first asks for it, once for the
    whole run: with pytest-xdist, the first process that needs a kind renders it, and
    the others wait for it. The tests only read them; one that changes a project works
    on a copy."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def __getitem__(self, kind: str) -> Path:
        if kind not in KINDS:
            raise KeyError(kind)
        return once(
            self.folder / kind,
            lambda project: render(
                project,
                project_name="Demo Project",
                description=f'A {kind} of the tests, with "quotes" and Ümlauts.',
                project_type=kind,
            ),
        )

    def __iter__(self) -> Iterator[str]:
        return iter(KINDS)

    def __len__(self) -> int:
        return len(KINDS)


@pytest.fixture(scope="session")
def projects(tmp_path_factory: pytest.TempPathFactory) -> Mapping[str, Path]:
    return Projects(run_folder(tmp_path_factory) / "projects")


@pytest.fixture(scope="session")
def markdownlint(
    projects: Mapping[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> None:
    """markdownlint-cli2 in the cache of npx, which one process of the tests fills while
    the others wait, before a test runs the step Markdown as on your machine. The npx
    of npm 10, which Node 22 brings, as on the runner of Windows, takes no lock: when
    two install it at once, one finds it half installed, and its command isn't there.
    What the linter then says is up to each test."""
    environment = {
        name: value for name, value in os.environ.items() if name != "GITHUB_ACTIONS"
    }

    def install(_: Path) -> None:
        assert BASH
        subprocess.run(
            [BASH, "scripts/markdownlint.sh"],
            cwd=projects["generic"],
            env={**environment, "NPM_CONFIG_FETCH_TIMEOUT": "30000"},
            capture_output=True,
            check=False,
        )

    once(run_folder(tmp_path_factory) / "markdownlint", install)


@pytest.fixture(scope="session")
def plain(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return once(
        run_folder(tmp_path_factory) / "plain",
        lambda project: render(
            project,
            project_name=PLAIN_NAME,
            project_slug="ahoy",
            description=PLAIN_DESCRIPTION,
            project_type="generic",
            discussions=False,
            homepage="",
        ),
    )


@pytest.fixture(scope="session")
def blueprint_biome(
    projects: Mapping[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """The program of the Biome of the blueprint, installed as the step Lint the code
    of the blueprint installs it: by npm ci from its lock, without scripts."""
    github = projects["node-package"] / ".github"
    return biome_of(
        github / "biome-package.json",
        github / "biome-package-lock.json",
        tmp_path_factory,
    )


@pytest.fixture
def isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Git without the configuration of this machine, and with a name for commits."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "tester@example.com")


class Repositories(Projects):
    """Each repository of the Rollout as its answers in tests/answers/ render it, by its
    name, rendered once for the whole run as the project of each kind is; the tests
    only read them."""

    def __getitem__(self, name: str) -> Path:
        return once(
            self.folder / name, lambda project: render(project, **ANSWERS[name])
        )

    def __iter__(self) -> Iterator[str]:
        return iter(ANSWERS)

    def __len__(self) -> int:
        return len(ANSWERS)


@pytest.fixture(scope="session")
def repositories(tmp_path_factory: pytest.TempPathFactory) -> Mapping[str, Path]:
    return Repositories(run_folder(tmp_path_factory) / "repositories")


@pytest.fixture
def retrying_docker(tmp_path: Path) -> Callable[..., subprocess.CompletedProcess[str]]:
    """Runs the step of the Variants that puts a docker in front of the runner's,
    then gives a function that runs that docker with the exit codes that the
    runner's docker, a stub, gives in turn, and the arguments for it; each call of
    the stub prints printed and says said, as a container and Docker do. The stub and
    sleep write their calls into the file calls."""
    docker = workflow_steps.recording(
        "docker",
        'read -ra codes < "$STUBS/codes"\n'
        'echo "${codes[*]:1}" > "$STUBS/codes"\n'
        'cat "$STUBS/printed"\n'
        'cat "$STUBS/said" >&2\n'
        'exit "${codes[0]}"',
    )
    done = workflow_steps.run_step(
        tmp_path,
        "variants.yml",
        "variant",
        "Let a container whose image failed to download start again",
        stubs={"docker": docker, "sleep": workflow_steps.recording("sleep")},
    )
    assert done.returncode == 0, done.stderr
    folder = done.runner_temp / "retrying"
    path = (tmp_path / "github/path").read_text(encoding="utf-8")
    assert path == f"{folder.as_posix()}\n"
    stubs, calls = tmp_path / "stubs", tmp_path / "calls"

    def run(
        codes: str, *arguments: str, printed: str = "", said: str = ""
    ) -> subprocess.CompletedProcess[str]:
        (stubs / "codes").write_text(f"{codes}\n", encoding="utf-8", newline="\n")
        (stubs / "printed").write_text(printed, encoding="utf-8", newline="\n")
        (stubs / "said").write_text(said, encoding="utf-8", newline="\n")
        calls.write_text("", encoding="utf-8")
        return subprocess.run(
            in_bash((folder / "docker").as_posix(), *arguments),
            env={**os.environ, "STUBS": stubs.as_posix(), "STUB_CALLS": str(calls)},
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )

    return run
