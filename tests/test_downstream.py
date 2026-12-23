"""Tests of downstream.py, which tries a commit of the blueprint on the repositories
that take it, with a template of a few files, a repository made from its first
release and Copier as the blueprint bot runs it, all offline."""

from __future__ import annotations

import http.client
import io
import json
import os
import stat
import subprocess
import sys
import urllib.error
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from shared import load_yaml
from shell import BASH

import downstream

ROOT = Path(__file__).parents[1]
ANSWERS = {"owner": "Dennis-Otto", "project_name": "Demo", "project_slug": "demo"}
COPIER = """\
_subdirectory: template
_answers_file: .copier-answers.yml
project_name:
  type: str
owner:
  type: str
  default: Dennis-Otto
project_slug:
  type: str
  default: demo
"""
FILES = {
    "copier.yml": COPIER,
    "template/{{ _copier_conf.answers_file }}.jinja": (
        "# The answers of the blueprint\n{{ _copier_answers | to_nice_yaml -}}\n"
    ),
    "template/.github/workflows/ci.yml.jinja": "name: CI\n# {{ project_name }}\n",
    "template/CONTRIBUTING.md.jinja": "# {{ project_name }}\n\nAsk first.\n",
    "template/README.md": "# Readme\n",
    "tests/answers/demo.yml": downstream.text_of("Dennis-Otto/demo", ANSWERS),
}
# What the repository changed in the files of the blueprint, as repositories do.
OWN_CHANGES = {
    ".github/workflows/ci.yml": "name: CI\n# Demo, as we run it\n",
    "CONTRIBUTING.md": "# Demo\n\nAsk us first.\n",
}


@pytest.fixture(autouse=True)
def plain_git(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git without the configuration of the machine, which may sign every commit."""
    config = tmp_path_factory.mktemp("home") / "gitconfig"
    config.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")


def git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=root, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def write(root: Path, files: Mapping[str, str | None]) -> None:
    for name, content in files.items():
        path = root / name
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def commit(root: Path, files: Mapping[str, str | None]) -> str:
    write(root, files)
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "--message", "A change")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def blueprint(tmp_path: Path) -> Path:
    """The template at its first release, v1.0.0."""
    root = tmp_path / "blueprint"
    root.mkdir()
    git(root, "init", "--quiet")
    commit(root, FILES)
    git(root, "tag", "v1.0.0")
    return root


@pytest.fixture
def remote(tmp_path: Path, blueprint: Path) -> Path:
    """The folder of the repositories on GitHub, with Dennis-Otto/demo, made from
    v1.0.0 and changed in two files of the blueprint since."""
    remote = tmp_path / "remote"
    project = remote / "Dennis-Otto" / "demo"
    # Copier in a process of its own, as downstream.py runs it: in this one, its Git
    # keeps the environment that it found at its import, before plain_git, and would
    # check the template out with the line endings of the machine.
    data = [f"--data={key}={value}" for key, value in ANSWERS.items()]
    downstream.run(
        tmp_path,
        sys.executable,
        "-m",
        "copier",
        "copy",
        "--quiet",
        "--defaults",
        "--vcs-ref=v1.0.0",
        *data,
        str(blueprint),
        str(project),
    )
    git(project, "init", "--quiet")
    commit(project, OWN_CHANGES)
    return remote


class Run:
    """downstream.py against the remote, with each run in a folder of its own."""

    def __init__(self, blueprint: Path, remote: Path, tmp_path: Path) -> None:
        self.blueprint, self.remote, self.tmp_path = blueprint, remote, tmp_path
        self.runs = 0
        self.sleeps: list[float] = []
        self.on_sleep: Callable[[], None] = lambda: None
        self.summary = ""

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.on_sleep()

    def __call__(self, *arguments: str, source: str = "") -> int:
        self.runs += 1
        summary = self.tmp_path / f"summary-{self.runs}.md"
        code = downstream.main(
            [
                *arguments,
                "--source",
                source or f"{self.remote.as_posix()}/{{repository}}",
                "--work",
                str(self.tmp_path / f"work-{self.runs}"),
                "--summary",
                str(summary),
            ],
            root=self.blueprint,
            sleep=self.sleep,
        )
        self.summary = summary.read_text(encoding="utf-8")
        return code


@pytest.fixture
def run(blueprint: Path, remote: Path, tmp_path: Path) -> Run:
    return Run(blueprint, remote, tmp_path)


def test_a_conflict_in_a_workflow_that_the_commit_brings_fails(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    base = commit(blueprint, {"template/README.md": "# Readme\n\nMore.\n"})
    head = commit(
        blueprint,
        {"template/.github/workflows/ci.yml.jinja": "name: CI\n# The CI\n"},
    )

    assert run("--head", head, "--base", base) == 1
    out = capsys.readouterr().out
    assert (
        "::error title=A conflict in Dennis-Otto/demo::The update leaves a conflict"
        " in .github/workflows/ci.yml of Dennis-Otto/demo: its update pull request"
        " will wait until someone resolves the markers in .github/workflows/ci.yml"
        " on blueprint/update.\n"
    ) in out
    # The log shows the conflict.
    assert "::group::Dennis-Otto/demo: .github/workflows/ci.yml\n" in out
    assert "+<<<<<<< before updating\n" in out
    # The summary: the version that it has, the files of the update and those of the
    # commit, and the conflict.
    row = (
        "| [Dennis-Otto/demo](https://github.com/Dennis-Otto/demo) | v1.0.0 | 3 | 1 |"
        " `.github/workflows/ci.yml` |"
    )
    assert row in run.summary
    assert "| Repository | Has | Files of the update | Files of this commit |" in (
        run.summary
    )
    assert f"to {head[:7]}, and against {base[:7]}." in run.summary
    assert (
        "The files whose update this commit changes:\n\n- `.github/workflows/ci.yml`\n"
        in (run.summary)
    )
    assert "- `README.md` (M)\n" in run.summary


def test_a_conflict_of_a_pin_resolves_to_the_higher_version_as_the_bot_does(
    blueprint: Path, remote: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    # As the update to v1.33.0 met the repositories whose own Renovate had moved the
    # actions past the release: the blueprint bot keeps the higher version, and so
    # does the update here, so the check agrees with the bot.
    pin = "    - uses: github/codeql-action/init@{} # {}\n"
    ours = pin.format("a" * 40, "v4.39.7")
    commit(remote / "Dennis-Otto" / "demo", {"README.md": f"# Readme\n\n{ours}"})
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(
        blueprint,
        {"template/README.md": "# Readme\n\n" + pin.format("b" * 40, "v4.39.6")},
    )

    assert run("--head", head, "--base", base) == 0
    out = capsys.readouterr().out
    assert "::error" not in out
    assert "| none |" in run.summary
    assert (
        "The pins that the update keeps at the higher version, as the blueprint bot"
        " does, since the repository moved them as well:\n\n"
        "- `README.md`: `github/codeql-action/init` v4.39.7 (repository) vs v4.39.6"
        " (blueprint) -> kept v4.39.7\n"
    ) in run.summary


def test_a_file_that_the_repository_deleted_stays_deleted_as_with_the_bot(
    blueprint: Path, remote: Path, run: Run
) -> None:
    # Copier writes a file of _skip_if_exists anew whenever it is missing, and the
    # blueprint bot takes it out again.
    readme = "_skip_if_exists: [/README.md]\n"
    head = commit(blueprint, {"copier.yml": FILES["copier.yml"] + readme})
    commit(remote / "Dennis-Otto" / "demo", {"README.md": None})

    assert run("--head", head) == 0

    assert "`README.md`" not in run.summary
    assert "| Conflicts | Checks |" in run.summary


def test_a_version_that_no_longer_renders_fails(
    remote: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    project = remote / "Dennis-Otto" / "demo"
    text = (project / ".copier-answers.yml").read_text(encoding="utf-8")
    gone = text.replace("_commit: v1.0.0", "_commit: v0.9.0")
    commit(project, {".copier-answers.yml": gone})

    assert run() == 1

    assert "Dennis-Otto/demo could not be rendered at v0.9.0: " in (
        capsys.readouterr().out
    )


def test_a_conflict_in_a_page_fails(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    # As the paragraph of #1157 met those of the two Nextcloud apps in their
    # CONTRIBUTING.md: the check of their update failed on the markers, and the
    # rollout of v1.26.0 stopped there, while Downstream had only warned.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(
        blueprint,
        {"template/CONTRIBUTING.md.jinja": "# {{ project_name }}\n\nOpen one.\n"},
    )

    assert run("--head", head, "--base", base) == 1
    out = capsys.readouterr().out
    assert (
        "::error title=A conflict in Dennis-Otto/demo::The update leaves a conflict"
        " in CONTRIBUTING.md of Dennis-Otto/demo: its update pull request will wait"
        " until someone resolves the markers in CONTRIBUTING.md on blueprint/update.\n"
    ) in out
    assert "::warning" not in out
    assert "::group::Dennis-Otto/demo: CONTRIBUTING.md\n" in out
    assert "| `CONTRIBUTING.md` |" in run.summary


def test_a_conflict_that_the_base_has_already_is_not_the_commits(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    base = commit(
        blueprint,
        {"template/.github/workflows/ci.yml.jinja": "name: CI\n# The CI\n"},
    )
    head = commit(blueprint, {"template/README.md": "# Readme\n\nMore.\n"})

    assert run("--head", head, "--base", base) == 0
    out = capsys.readouterr().out
    assert "::error" not in out
    assert "::warning" not in out
    assert "::group::" not in out
    assert "| 1 | `.github/workflows/ci.yml` (base) |" in run.summary
    assert "- `.github/workflows/ci.yml`, as the base leaves it already\n" in (
        run.summary
    )
    assert "The files whose update this commit changes:\n\n- `README.md`\n" in (
        run.summary
    )


def test_without_a_base_every_conflict_counts(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    commit(
        blueprint,
        {"template/.github/workflows/ci.yml.jinja": "name: CI\n# The CI\n"},
    )

    # HEAD by default, as a person runs it.
    assert run() == 1
    assert "::error title=A conflict in Dennis-Otto/demo::" in capsys.readouterr().out
    assert "| Repository | Has | Files of the update | Conflicts | Checks |\n" in (
        run.summary
    )
    assert "| --- | --- | ---: | --- | --- |\n" in run.summary
    assert "to HEAD. A conflict" in run.summary
    # Without a base, the checks of every repository run.
    assert "| 2 | `.github/workflows/ci.yml` | `downstream (demo)` |" in run.summary
    assert (
        "- Dennis-Otto/demo: a run without a pull request runs every job.\n"
        in run.summary
    )
    assert "this commit changes" not in run.summary


def test_an_update_without_a_conflict_passes(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    head = commit(blueprint, {"template/README.md": "# Readme\n\nMore.\n"})

    assert run("--head", head) == 0
    assert "::" not in capsys.readouterr().out
    assert "| v1.0.0 | 2 | none |" in run.summary
    assert "- `.copier-answers.yml` (M)\n- `README.md` (M)\n" in run.summary


def test_the_lines_that_name_a_removed_file_show_before_the_release(
    blueprint: Path,
    remote: Path,
    run: Run,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The author of the pull request sees the lines of each repository that migrate
    # finds once the update has removed a file, not only after the release.
    old = ".github/workflows/old.yml"
    monkeypatch.setattr("blueprint.migrate.MOVED", {old: ".github/workflows/ci.yml"})
    commit(remote / "Dennis-Otto" / "demo", {"docs/automation.md": f"See {old}.\n"})
    owned = {"template/.github/blueprint/owned.txt": ".github/workflows/ci.yml\n"}
    head = commit(blueprint, owned)

    assert run("--head", head) == 0
    line = (
        f"docs/automation.md:1: names {old}, which a release of the blueprint "
        "removed: .github/workflows/ci.yml takes its place"
    )
    out = capsys.readouterr().out
    warning = "::warning title=A removed file in Dennis-Otto/demo::Dennis-Otto/demo"
    assert f"{warning}: {line}" in out
    assert f"finds in the update:\n\n- {line}\n" in run.summary


def test_answers_that_differ_from_those_of_the_repository_warn(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        blueprint,
        {
            "tests/answers/demo.yml": downstream.text_of(
                "Dennis-Otto/demo", {**ANSWERS, "project_name": "Other", "extra": 1}
            )
        },
    )

    assert run() == 0
    assert (
        "::warning file=tests/answers/demo.yml,title=The answers of Dennis-Otto/demo::"
        "extra, project_name differ from the answers of Dennis-Otto/demo; python3"
        " downstream.py --answers writes them anew.\n"
    ) in capsys.readouterr().out
    assert "- `tests/answers/demo.yml`: extra, project_name\n" in run.summary


def test_answers_that_differ_fail_the_weekly_run(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    # A warning in a green run reached nobody: the answers of a canary drifted for
    # days, and the Variants tried another project than the repository (#843). The
    # weekly run fails instead, which the pager reports, and keeps the answers of
    # --answers for the fix bot.
    write(
        blueprint,
        {
            "tests/answers/demo.yml": downstream.text_of(
                "Dennis-Otto/demo", {**ANSWERS, "project_name": "Other"}
            )
        },
    )

    assert run("--drift-fails") == 1
    assert (
        "::error file=tests/answers/demo.yml,title=The answers of Dennis-Otto/demo::"
        "project_name differs from the answers of Dennis-Otto/demo; python3"
        " downstream.py --answers writes them anew.\n"
    ) in capsys.readouterr().out
    assert "- `tests/answers/demo.yml`: project_name\n" in run.summary


def test_answers_that_are_those_of_the_repository_pass_the_weekly_run(
    run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run("--drift-fails") == 0
    assert "::" not in capsys.readouterr().out


def test_a_repository_that_cannot_be_cloned_fails(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = f"{(tmp_path / 'nowhere').as_posix()}/{{repository}}"

    assert run(source=source) == 1
    # Three tries, 10 and 20 seconds apart.
    assert run.sleeps == [10, 20]
    out = capsys.readouterr().out
    assert (
        "::error title=The update of Dennis-Otto/demo::Dennis-Otto/demo could not"
        in out
    )
    assert (
        "| [Dennis-Otto/demo](https://github.com/Dennis-Otto/demo) | ? | could not"
        in (run.summary)
    )
    assert "<details>" not in run.summary


def private(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every clone asks for credentials, as GitHub does for a private repository."""
    real = downstream.git

    def git_without_credentials(folder: Path, *arguments: str) -> str:
        if arguments[0] == "clone":
            raise downstream.Failed(
                "fatal: could not read Username for 'https://github.com': "
                "terminal prompts disabled"
            )
        return real(folder, *arguments)

    monkeypatch.setattr(downstream, "git", git_without_credentials)


def test_a_repository_that_needs_credentials_is_left_out_with_a_notice(
    run: Run, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    private(monkeypatch)
    output = run.tmp_path / "output"
    # A change that is not committed yet of what the repository gets.
    write(run.blueprint, {"template/README.md": "# Readme\n\nMore.\n"})

    assert run("--base", "HEAD", "--output", str(output)) == 0
    # Tried once: credentials don't come with a second try.
    assert run.sleeps == []
    out = capsys.readouterr().out
    assert (
        "::notice title=The update of Dennis-Otto/demo::Dennis-Otto/demo can't be "
        "cloned from "
    ) in out
    assert "::error" not in out
    assert "| ? | left out: it can't be cloned from " in run.summary
    assert "without credentials |" in run.summary
    assert "<details>" not in run.summary
    assert "- Dennis-Otto/demo:" not in run.summary
    assert output.read_text(encoding="utf-8") == 'matrix={"include":[]}\nrun=false\n'


def test_a_kept_repository_that_needs_credentials_is_left_out_with_a_notice(
    blueprint: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    private(monkeypatch)
    arguments = ["--only", "demo", "--work", str(tmp_path / "kept")]

    assert downstream.main(arguments, root=blueprint, sleep=lambda seconds: None) == 0
    assert capsys.readouterr().out.endswith("without credentials.\n")
    assert not (tmp_path / "kept" / "demo.json").exists()


def test_a_clone_that_fails_once_is_tried_again(
    run: Run, remote: Path, tmp_path: Path
) -> None:
    later = tmp_path / "later"

    def appear() -> None:
        (later / "Dennis-Otto").mkdir(parents=True)
        (remote / "Dennis-Otto" / "demo").rename(later / "Dennis-Otto" / "demo")

    run.on_sleep = appear

    assert run(source=f"{later.as_posix()}/{{repository}}") == 0
    assert run.sleeps == [10]


@pytest.mark.parametrize(
    ("answers", "error"),
    [
        (None, "has no .copier-answers.yml"),
        (
            "_commit: v1.0.0\nproject_name: Demo\n",
            ".copier-answers.yml names no _src_path",
        ),
        ("_src_path: here\nowner: [\n", ".copier-answers.yml can't be read as YAML"),
    ],
)
def test_a_repository_without_its_answers_fails(
    remote: Path, run: Run, answers: str | None, error: str
) -> None:
    commit(remote / "Dennis-Otto" / "demo", {".copier-answers.yml": answers})

    assert run() == 1
    assert f"| ? | {error} |" in run.summary


def test_an_update_that_fails_fails(blueprint: Path, run: Run) -> None:
    head = commit(blueprint, {"copier.yml": '_min_copier_version: "99.0"\n' + COPIER})

    assert run("--head", head) == 1
    assert f"| v1.0.0 | could not be updated to {head[:7]}: " in run.summary


def test_a_ref_that_is_no_commit_stops_before_any_update(
    run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    assert downstream.main(["--base", "v9.9.9"], root=run.blueprint) == 2
    assert capsys.readouterr().err.startswith("downstream.py: v9.9.9 is no commit of ")


def test_a_remote_branch_is_the_commit_of_the_checkout_not_of_the_clone(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    first = git(blueprint, "rev-parse", "HEAD")
    main = commit(
        blueprint,
        {"template/.github/workflows/ci.yml.jinja": "name: CI\n# The CI\n"},
    )
    commit(blueprint, {"template/README.md": "# Readme\n\nMore.\n"})
    # origin/main is ahead of the local main, which Copier's clone of the checkout
    # would take for origin/main.
    git(blueprint, "checkout", "--quiet", "-b", "feature")
    git(blueprint, "branch", "--force", "main", first)
    git(blueprint, "update-ref", "refs/remotes/origin/main", main)

    assert run("--base", "origin/main") == 0
    assert "::error" not in capsys.readouterr().out
    assert f"to HEAD, and against {main[:7]}." in run.summary
    assert "| 1 | `.github/workflows/ci.yml` (base) |" in run.summary


def test_a_folder_of_the_clones_with_another_spelling_of_its_path_works(
    blueprint: Path, remote: Path, tmp_path: Path
) -> None:
    # As a short name of Windows in TEMP: a path that isn't the one Git names.
    work = tmp_path / "elsewhere" / ".." / "work"
    source = f"{remote.as_posix()}/{{repository}}"

    assert (
        downstream.main(
            ["--source", source, "--work", str(work), "--summary", str(tmp_path / "s")],
            root=blueprint,
        )
        == 0
    )


def test_a_conflict_in_a_configuration_fails(
    blueprint: Path, remote: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    write(blueprint, {"template/.github/repository.toml": 'name = "blueprint"\n'})
    base = commit(blueprint, {})
    git(blueprint, "tag", "v1.1.0")
    project = remote / "Dennis-Otto" / "demo"
    downstream.run(
        project, sys.executable, "-m", "copier", "update", "--quiet", "--defaults"
    )
    commit(project, {".github/repository.toml": 'name = "ours"\n'})
    head = commit(blueprint, {"template/.github/repository.toml": 'name = "new"\n'})

    assert run("--head", head, "--base", base) == 1
    assert (
        "::error title=A conflict in Dennis-Otto/demo::The update leaves a conflict"
        " in .github/repository.toml of Dennis-Otto/demo: its update pull request"
        " will wait until someone resolves the markers in .github/repository.toml"
        " on blueprint/update.\n"
    ) in capsys.readouterr().out


@pytest.mark.parametrize(
    "path",
    [
        "CONTRIBUTING.md",
        "docs/notes.txt",
        "LICENSE",
        "LICENSES/LICENSE.md",
        ".github/workflows/ci.yml",
        ".github/issue-assistant/config.toml",
        "mkdocs.yml",
        "Dockerfile",
        "tests/stubs/OC.php",
    ],
)
def test_every_file_with_a_conflict_breaks(path: str) -> None:
    # Without a base, every conflict is the update's; with one, only those of the
    # files whose update the commit changes.
    update = downstream.Update("Dennis-Otto/demo", Path("demo.yml"), conflicts=[path])
    assert update.breaking == [path]
    update.touched = ["README.md"]
    assert update.breaking == []
    update.touched = [path]
    assert update.breaking == [path]


def test_the_summary_goes_to_the_summary_of_the_job(
    blueprint: Path,
    remote: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = tmp_path / "summary.md"
    summary.write_text("Before.\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    source = f"{remote.as_posix()}/{{repository}}"

    assert downstream.main(["--source", source], root=blueprint) == 0
    assert summary.read_text(encoding="utf-8").startswith(
        "Before.\n## The update of each repository that takes the blueprint\n"
    )
    # Without one, in the terminal.
    monkeypatch.delenv("GITHUB_STEP_SUMMARY")
    capsys.readouterr()

    assert downstream.main(["--source", source], root=blueprint) == 0
    assert "## The update of each repository" in capsys.readouterr().out


def test_git_starts_no_maintenance_in_the_background() -> None:
    # Since Git 2.47, a commit starts git maintenance in the background, and copier
    # update deletes the repositories it commits to right away, as the bot knows.
    environment = downstream.environment()
    assert environment["GIT_CONFIG_COUNT"] == "1"
    assert environment["GIT_CONFIG_KEY_0"] == "maintenance.auto"
    assert environment["GIT_CONFIG_VALUE_0"] == "false"


class Opener:
    """urlopen offline: the answers of each address, or an error."""

    def __init__(self, pages: Mapping[str, str | OSError]) -> None:
        self.pages = dict(pages)
        self.urls: list[str] = []

    def __call__(self, request: Any, timeout: float) -> io.BytesIO:
        self.urls.append(request.full_url)
        assert request.get_header("User-agent") == downstream.AGENT
        page = self.pages[request.full_url]
        if isinstance(page, OSError):
            raise page
        return io.BytesIO(page.encode())


def test_a_new_question_that_the_repository_has_not_yet_is_no_drift(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        blueprint,
        {
            "copier.yml": COPIER + "license:\n  type: str\n  default: MIT\n",
            "tests/answers/demo.yml": downstream.text_of(
                "Dennis-Otto/demo", {**ANSWERS, "license": "MIT"}
            ),
        },
    )

    assert run() == 0
    assert "::warning" not in capsys.readouterr().out
    assert "differ from those of a repository" not in run.summary


RAW = "https://raw.githubusercontent.com/Dennis-Otto/demo/HEAD/.copier-answers.yml"
THEIRS = (
    "# The answers of the blueprint\n_commit: v1.2.0\n"
    "_src_path: https://github.com/Dennis-Otto/repo-blueprint.git\n"
    "owner: Dennis-Otto\nproject_name: Demo 2\nproject_slug: demo\n"
)


def test_the_answers_are_written_anew_from_github(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    opener = Opener({RAW: THEIRS})

    def fetch(url: str) -> str:
        return downstream.download(url, opener)

    assert downstream.main(["--answers"], root=blueprint, fetch=fetch) == 0
    assert capsys.readouterr().out == (
        "tests/answers/demo.yml: the answers of Dennis-Otto/demo\n"
    )
    assert (blueprint / "tests/answers/demo.yml").read_text(encoding="utf-8") == (
        downstream.HEADER.format(repository="Dennis-Otto/demo")
        + "owner: Dennis-Otto\nproject_name: Demo 2\nproject_slug: demo\n"
    )
    # Again, with nothing to write.
    assert downstream.main(["--answers"], root=blueprint, fetch=fetch) == 0
    assert capsys.readouterr().out == "Every answer is that of its repository.\n"
    assert opener.urls == [RAW, RAW]


def test_the_answer_of_a_new_question_stays_until_the_rollout(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = blueprint / "tests/answers/demo.yml"
    write(
        blueprint,
        {
            "copier.yml": COPIER + "license:\n  type: str\n  default: MIT\n",
            "tests/answers/demo.yml": downstream.text_of(
                "Dennis-Otto/demo", {**ANSWERS, "license": "MIT", "gone": 1}
            ),
        },
    )

    assert downstream.main(["--answers"], root=blueprint, fetch=lambda _: THEIRS) == 0
    capsys.readouterr()
    # The answer that is no question any more goes, that of the new one stays.
    assert path.read_text(encoding="utf-8") == (
        downstream.HEADER.format(repository="Dennis-Otto/demo")
        + "license: MIT\nowner: Dennis-Otto\nproject_name: Demo 2\nproject_slug: demo\n"
    )


def fleet_entry(name: str, *, rollout: int, canary: bool) -> str:
    """One [[repository]] of .github/fleet.toml, with every field."""
    return (
        f'[[repository]]\nname = "{name}"\nkind = "generic"\nrollout = {rollout}\n'
        f'canary = {str(canary).lower()}\ntitle = "{name}"\nwhat = "a demo"\n'
        'pitch = "It shows."\n'
        f'title_de = "{name}"\nwhat_de = "eine Demo"\npitch_de = "Sie zeigt."\n'
    )


def test_a_new_canary_of_the_registry_gets_its_answers(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # One entry names the new canary, and the file of its answers comes by itself; a
    # repository of the registry that is no canary takes none, and the file of a
    # canary that has one is only written anew.
    write(
        blueprint,
        {
            ".github/fleet.toml": 'owner = "Dennis-Otto"\n'
            + fleet_entry("demo", rollout=1, canary=True)
            + fleet_entry("other", rollout=2, canary=True)
            + fleet_entry("third", rollout=3, canary=False),
        },
    )
    other = (
        "https://raw.githubusercontent.com/Dennis-Otto/other/HEAD/.copier-answers.yml"
    )
    opener = Opener(
        {
            RAW: THEIRS,
            other: "_commit: v1.2.0\nowner: Dennis-Otto\nproject_slug: other\n",
        }
    )

    def fetch(url: str) -> str:
        return downstream.download(url, opener)

    assert downstream.main(["--answers"], root=blueprint, fetch=fetch) == 0
    assert capsys.readouterr().out == (
        "tests/answers/demo.yml: the answers of Dennis-Otto/demo\n"
        "tests/answers/other.yml: the answers of Dennis-Otto/other\n"
    )
    assert (blueprint / "tests/answers/other.yml").read_text(encoding="utf-8") == (
        downstream.HEADER.format(repository="Dennis-Otto/other")
        + "owner: Dennis-Otto\nproject_slug: other\n"
    )
    assert not (blueprint / "tests/answers/third.yml").exists()
    # Each once, in the order of their files.
    assert opener.urls == [RAW, other]


def test_a_new_canary_without_answers_stops_the_answers(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        blueprint,
        {
            "tests/answers/demo.yml": None,
            ".github/fleet.toml": 'owner = "Dennis-Otto"\n'
            + fleet_entry("other", rollout=1, canary=True),
        },
    )

    assert downstream.main(["--answers"], root=blueprint, fetch=lambda _: "Moved.") == 2
    assert "holds no answers" in capsys.readouterr().err
    assert not (blueprint / "tests/answers/other.yml").exists()


def test_a_registry_that_cant_be_read_stops_the_answers(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(blueprint, {".github/fleet.toml": "owner = 1\n"})

    assert downstream.main(["--answers"], root=blueprint, fetch=lambda _: THEIRS) == 2
    assert capsys.readouterr().err == (
        "downstream.py: .github/fleet.toml names no owner\n"
    )


def test_an_answer_of_the_former_kind_goes_with_it(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A question that the template asks only other kinds of projects is no new question
    # to this repository: Copier stored no answer to it, and never will. It was the
    # answer publish_package of player-switch-for-autodarts, a Chrome extension since.
    path = blueprint / "tests/answers/demo.yml"
    when = "{{ project_type == 'node-package' }}"
    write(
        blueprint,
        {
            "copier.yml": COPIER
            + "project_type:\n  type: str\n  default: generic\n"
            + f'publish_package:\n  type: bool\n  default: true\n  when: "{when}"\n'
            + "stack: generic\n"
            + "never:\n  type: str\n  default: x\n  when: false\n",
            "tests/answers/demo.yml": downstream.text_of(
                "Dennis-Otto/demo",
                {
                    **ANSWERS,
                    "never": "x",
                    "project_type": "node-package",
                    "publish_package": False,
                    "stack": "node",
                },
            ),
        },
    )
    theirs = THEIRS + "project_type: chrome-extension\n"

    assert downstream.main(["--answers"], root=blueprint, fetch=lambda _: theirs) == 0
    capsys.readouterr()
    written = downstream.read(path)
    assert written["project_type"] == "chrome-extension"
    # A question that it is asked and hasn't answered yet stays until the Rollout, here
    # in Copier's short form; those of other kinds go.
    assert written["stack"] == "node"
    assert "publish_package" not in written
    assert "never" not in written
    # And the drift names it, instead of taking it for a new question.
    answers = downstream.read(path)
    assert downstream.drift(
        {**answers, "publish_package": False},
        answers,
        downstream.questions(blueprint, answers),
    ) == ["publish_package"]


def test_a_when_sees_what_it_sees_in_copier(blueprint: Path) -> None:
    # The derived value that is never stored, the default of a question not answered
    # yet, a yaml default and the filters of Copier: a new question behind any of them
    # is a new question, not a difference.
    write(
        blueprint,
        {
            "copier.yml": COPIER
            + """\
project_type:
  type: str
stack:
  type: str
  when: false
  default: "{{ 'node' if project_type == 'node-package' else 'x' }}"
pinned:
  type: yaml
  when: false
  default: "[1, 2]"
count:
  type: int
  default: 3
short: value
behind_stack:
  type: bool
  when: "{{ stack == 'node' }}"
behind_yaml:
  type: bool
  when: "{{ pinned[1] == 2 }}"
behind_filter:
  type: bool
  when: "{{ stack | regex_search('^n') }}"
behind_other:
  type: bool
  when: "{{ stack == 'php' }}"
""",
        },
    )

    asked = downstream.questions(blueprint, {"project_type": "node-package"})

    assert {"behind_stack", "behind_yaml", "behind_filter", "count", "short"} <= asked
    assert not {"stack", "pinned", "behind_other"} & asked
    assert downstream.drift({"behind_stack": True}, {}, asked) == []


def test_a_when_that_cant_be_rendered_fails_for_this_repository(
    blueprint: Path,
) -> None:
    broken = """\
broken:
  type: bool
  when: "{{ 1 | nothing }}"
"""
    write(blueprint, {"copier.yml": COPIER + broken})

    with pytest.raises(downstream.Failed, match=r"copier\.yml can't be rendered"):
        downstream.questions(blueprint, {})


def test_the_real_template_asks_by_its_own_delimiters_and_defaults() -> None:
    # The fixtures write {{ }}; copier.yml itself writes {= =}, with _envops.
    root = Path(downstream.__file__).parent
    answers = downstream.read(root / "tests/answers/player-switch-for-autodarts.yml")
    assert answers["project_type"] == "chrome-extension"

    asked = downstream.questions(root, answers)
    assert "publish_package" not in asked
    assert "stack" not in asked
    assert "project_name" in asked

    asked = downstream.questions(root, {**answers, "project_type": "node-package"})
    assert "publish_package" in asked
    assert "stack" not in asked


def test_a_download_tries_three_times(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sleeps: list[float] = []
    opener = Opener({RAW: urllib.error.URLError("offline")})

    def fetch(url: str) -> str:
        return downstream.download(url, opener, sleeps.append)

    assert downstream.main(["--answers"], root=blueprint, fetch=fetch) == 2
    assert sleeps == [10, 20]
    assert capsys.readouterr().err == (
        f"downstream.py: {RAW} could not be downloaded: <urlopen error offline>\n"
    )


def test_an_answer_that_ends_early_is_asked_for_again() -> None:
    answers: list[http.client.IncompleteRead | io.BytesIO] = [
        http.client.IncompleteRead(b"half", 6),
        io.BytesIO(b"_commit: v1\n"),
    ]
    sleeps: list[float] = []

    def opener(request: Any, timeout: float) -> io.BytesIO:
        answer = answers.pop(0)
        if isinstance(answer, http.client.IncompleteRead):
            raise answer
        return answer

    assert downstream.download(RAW, opener, sleeps.append) == "_commit: v1\n"
    assert sleeps == [10]


def test_a_download_closes_the_answer_of_an_error(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # An error as urlopen raises it, the answer of the server too: closed, as the
    # newest Python warns of one left open.
    error = urllib.error.HTTPError(RAW, 404, "Not Found", Message(), io.BytesIO(b""))
    opener = Opener({RAW: error})

    def fetch(url: str) -> str:
        return downstream.download(url, opener, lambda seconds: None)

    assert downstream.main(["--answers"], root=blueprint, fetch=fetch) == 2
    assert error.closed
    assert capsys.readouterr().err == (
        f"downstream.py: {RAW} could not be downloaded: HTTP Error 404: Not Found\n"
    )


def test_every_file_of_the_answers_is_written_as_the_script_writes_it() -> None:
    for path in sorted((ROOT / "tests/answers").glob("*.yml")):
        answers = downstream.read(path)
        repository = downstream.repository_of(answers)
        assert path.read_text(encoding="utf-8") == downstream.text_of(
            repository, answers
        ), path


def test_answers_from_github_that_are_none_change_nothing(
    blueprint: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = blueprint / "tests/answers/demo.yml"
    before = path.read_text(encoding="utf-8")

    assert downstream.main(["--answers"], root=blueprint, fetch=lambda _: "Moved.") == 2
    assert capsys.readouterr().err == f"downstream.py: {RAW} holds no answers\n"
    assert path.read_text(encoding="utf-8") == before


def test_a_command_that_fails_without_a_word_names_its_exit_code(
    tmp_path: Path,
) -> None:
    with pytest.raises(downstream.Failed, match=r"^exit code 3$"):
        downstream.run(tmp_path, sys.executable, "-c", "raise SystemExit(3)")


# ------------------------------------------------- the jobs downstream (NAME)


def outputs_of(run: Run, *arguments: str, source: str = "") -> str:
    """The outputs that a run of every repository writes for the workflow."""
    path = run.tmp_path / f"output-{run.runs + 1}"
    run(*arguments, "--output", str(path), source=source)
    return path.read_text(encoding="utf-8")


def test_a_commit_that_changes_the_update_runs_the_checks_of_its_repository(
    blueprint: Path, run: Run
) -> None:
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/README.md": "# Read me\n"})

    output = outputs_of(run, "--head", head, "--base", base)

    assert output == (
        'matrix={"include":[{"name":"demo","stack":"generic"}]}\nrun=true\n'
    )
    assert "| 1 | none | `downstream (demo)` |" in run.summary
    assert "- Dennis-Otto/demo: its update changes in `README.md`.\n" in run.summary


def test_a_commit_that_changes_nothing_of_a_repository_runs_none_of_its_checks(
    blueprint: Path, run: Run
) -> None:
    # A file of what a repository may get, which the template takes in nowhere.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {".github/notes.md": "# Notes of the blueprint\n"})

    assert outputs_of(run, "--head", head, "--base", base) == (
        'matrix={"include":[]}\nrun=false\n'
    )
    assert "| 0 | none | not needed |" in run.summary
    assert (
        "- Dennis-Otto/demo: not needed, since the commit changes neither its update "
        "nor its answers.\n"
    ) in run.summary


@pytest.mark.parametrize(
    "path", ["docs/index.md", "CHANGELOG.md", "version.txt", "tests/test_x.py"]
)
def test_a_commit_that_changes_nothing_that_a_repository_gets_updates_none(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str], path: str
) -> None:
    # The check downstream gate runs on every pull request, as the rules of main
    # require it, such as the release pull request, which changes the changelog and
    # the version: the run passes at once, without a clone, which would fail here.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {path: "# changed\n"})
    nowhere = (run.tmp_path / "nowhere").as_posix()

    assert outputs_of(run, "--head", head, "--base", base, source=nowhere) == (
        'matrix={"include":[]}\nrun=false\n'
    )
    assert run.summary == f"{downstream.TITLE}\n\n{downstream.NOTHING}\n"
    out = capsys.readouterr().out
    assert out == f"{downstream.NOTHING}\n"
    assert not (run.tmp_path / f"work-{run.runs}").exists()


def test_a_run_by_hand_that_changes_nothing_that_a_repository_gets_passes(
    blueprint: Path, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without --output, as a person runs it: no matrix, the same summary.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"docs/index.md": "# changed\n"})

    assert run("--head", head, "--base", base) == 0
    assert capsys.readouterr().out == f"{downstream.NOTHING}\n"
    assert run.summary == f"{downstream.TITLE}\n\n{downstream.NOTHING}\n"


def test_without_a_base_every_run_updates_every_repository(
    blueprint: Path, run: Run
) -> None:
    # The weekly run and the run of a push, as the repositories change on their own.
    assert downstream.gets(None)
    assert "run=true" in outputs_of(run)


@pytest.mark.parametrize(
    ("path", "gets"),
    [
        ("copier.yml", True),
        ("template/README.md.jinja", True),
        (".github/workflows/downstream.yml", True),
        ("stacks/copier/requirements.txt", True),
        ("docs/images/diagrams/from-a-change-to-a-release.dark.svg", True),
        ("tests/answers/demo.yml", True),
        ("downstream.py", True),
        ("docs/images/diagrams/other.svg", False),
        ("docs/index.md", False),
        ("tests/test_downstream.py", False),
        ("README.md", False),
    ],
)
def test_what_a_repository_gets_is_matched_as_the_paths_of_github(
    path: str, gets: bool
) -> None:
    assert downstream.gets({path}) is gets


@pytest.mark.parametrize("name", sorted(downstream.EVERY_LEG))
def test_a_file_that_every_job_runs_with_runs_every_one(
    blueprint: Path, run: Run, name: str
) -> None:
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {name: "# changed\n"})

    assert "run=true" in outputs_of(run, "--head", head, "--base", base)
    assert f"- Dennis-Otto/demo: `{name}` changes, the " in run.summary


def test_answers_that_change_run_the_checks_of_their_repository(
    blueprint: Path, run: Run
) -> None:
    path = "tests/answers/demo.yml"
    base = git(blueprint, "rev-parse", "HEAD")
    text = (blueprint / path).read_text(encoding="utf-8")
    head = commit(blueprint, {path: text + "# A comment\n"})

    assert "run=true" in outputs_of(run, "--head", head, "--base", base)
    assert f"- Dennis-Otto/demo: `{path}` changes.\n" in run.summary


def test_a_change_that_is_not_committed_yet_counts_for_head(
    blueprint: Path, run: Run
) -> None:
    base = git(blueprint, "rev-parse", "HEAD")
    write(blueprint, {"downstream.py": "# changed\n"})

    assert "run=true" in outputs_of(run, "--base", base)


def test_a_repository_whose_update_fails_gets_no_job(blueprint: Path, run: Run) -> None:
    output = outputs_of(run, source=(run.tmp_path / "nowhere").as_posix())
    assert output == 'matrix={"include":[]}\nrun=false\n'


def test_the_matrix_takes_the_stack_of_each_repository_from_copier() -> None:
    stacks = {
        path.stem: downstream.stack_of(ROOT, downstream.read(path))
        for path in sorted((ROOT / "tests/answers").glob("*.yml"))
    }
    assert stacks == {
        "dennis-otto.github.io": "generic",
        "homedarts-for-autodarts": "home-assistant",
        "issue-assistant": "python",
        "paperless-sync": "php",
        "paperless-unified-search": "php",
        "player-switch-for-autodarts": "node",
        "repo-pager": "node",
    }


def test_a_template_that_derives_no_stack_is_generic(blueprint: Path) -> None:
    assert downstream.stack_of(blueprint, ANSWERS) == "generic"


def test_the_workflow_sets_up_the_tools_of_every_stack() -> None:
    workflow = load_yaml(
        (ROOT / ".github/workflows/downstream.yml").read_text(encoding="utf-8")
    )
    plan = workflow["jobs"]["downstream"]
    assert plan["outputs"]["matrix"] == "${{ steps.update.outputs.matrix }}"
    job = workflow["jobs"]["checks"]
    assert job["name"] == "downstream (${{ matrix.name }})"
    assert job["needs"] == "downstream"
    assert "needs.downstream.outputs.run == 'true'" in job["if"]
    matrix = "${{ fromJSON(needs.downstream.outputs.matrix) }}"
    assert job["strategy"]["matrix"] == matrix
    assert job["permissions"] == {"contents": "read"}
    steps = {step.get("name", ""): step for step in job["steps"]}
    tools = steps["Run the checks of the repository"]["run"]
    copier = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    for stack in ("python", "home-assistant", "php", "node", "container", "generic"):
        assert stack in copier["stack"]["default"]
        assert f"  {stack})" in tools or stack in ("container", "generic"), stack
    # No job of a repository keeps anything in the cache of the blueprint.
    for step in job["steps"]:
        assert "actions/cache" not in step.get("uses", "")
        assert step.get("with", {}).get("enable-cache") in (None, False)
        assert step.get("with", {}).get("cache") is None


STAND_IN = r"""#!/usr/bin/env bash
# A stand-in for the checks of a repository: steps of scripts/check.sh, each failing
# as it failed in the update of a repository, with what it printed then.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
echo "token=${GH_TOKEN:-none} base=${FIX_BASE:-none}"
echo "of ${GITHUB_REPOSITORY:-none} at ${GITHUB_REF:-none}"
echo "From the checks of the repository." >> "${GITHUB_STEP_SUMMARY:-/dev/null}"

printf '\n== %s\n' "Text files"
status=0
for name in $(grep -rlE --exclude-dir=.git '^<{7} ' . || true); do
  echo "::error file=${name#./},line=1,title=Text files::has conflict markers"
  status=1
done
((status == 0)) || exit 1

printf '\n== %s\n' "Style"
if [[ -f style.txt ]] && grep -q bad style.txt; then
  echo "::error file=style.txt,line=1,title=Style::bad style"
  exit 1
fi

printf '\n== %s\n' "Tests"
# As issue-assistant's test of the words of a gate in a workflow of the blueprint.
if ! grep -qx "# Readme" README.md; then
  echo "FAILED tests/test_readme.py::test_the_readme_keeps_its_title - AssertionError"
  exit 1
fi
# As dennis-otto.github.io's test that its Ruff leaves the code of the blueprint out.
shopt -s nullglob
for name in .github/*.py; do
  if ! grep -qxF "$name" ruff.toml 2>/dev/null; then
    echo "::error file=tests/test_tools.py,line=12,title=Test failed%3A test_the_tools::AssertionError%3A $name"
    exit 1
  fi
done
# A repository that is red on its own.
if [[ -f red ]]; then
  echo "::error title=Tests::the main of the repository is red"
  exit 1
fi
if [[ -f quiet ]]; then
  echo "The checks stopped."
  exit 1
fi
echo "Every check passed."
"""
# The stand-in of the fix bot: it fixes the style, as in paperless-sync#582.
FIXES = 'echo "fix base=${FIX_BASE:-none}"; sed -i s/bad/good/ style.txt 2>/dev/null || true'


@dataclass
class Checked:
    """A run of --only and one of --checks in the same folder."""

    kept: int
    checks: int
    out: str
    summary: str


@pytest.fixture
def project(remote: Path) -> Path:
    """The repository, with the stand-in of its checks."""
    project = remote / "Dennis-Otto" / "demo"
    commit(project, {"scripts/check.sh": STAND_IN})
    return project


def checked(
    blueprint: Path,
    remote: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    head: str,
    base: str | None = None,
    prepare: str = "",
    fix: str = FIXES,
) -> Checked:
    assert BASH
    work, summary = tmp_path / "kept", tmp_path / "checks.md"
    common = ["--work", str(work), "--summary", str(summary)]
    refs = ["--head", head, *(["--base", base] if base else [])]
    source = ["--source", f"{remote.as_posix()}/{{repository}}"]
    kept = downstream.main(
        ["--only", "demo", *refs, *source, *common],
        root=blueprint,
        sleep=lambda seconds: None,
    )
    checks = downstream.main(
        ["--checks", "demo", "--prepare", prepare, *common],
        root=blueprint,
        bash=BASH,
        fix=fix,
    )
    out = capsys.readouterr().out
    return Checked(kept, checks, out, summary.read_text(encoding="utf-8"))


def commands_of(out: str) -> list[str]:
    """The annotations that the run gave, outside the inert output of the checks of
    the repository."""
    lines, inert = [], ""
    for line in out.splitlines():
        if inert:
            inert = "" if line == f"::{inert}::" else inert
        elif line.startswith("::stop-commands::"):
            inert = line.removeprefix("::stop-commands::")
        elif line.startswith(("::error", "::warning", "::notice")):
            lines.append(line)
    return lines


def test_a_conflict_in_a_page_fails_the_checks_as_in_the_two_nextcloud_apps(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # paperless-sync#582 and paperless-unified-search#524: the paragraph of #1157
    # met those of the apps in CONTRIBUTING.md.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(
        blueprint,
        {"template/CONTRIBUTING.md.jinja": "# {{ project_name }}\n\nOpen one.\n"},
    )

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    # The run of every repository fails on the conflict; the kept one leaves it to it.
    assert result.kept == 0
    assert result.checks == 1
    assert commands_of(result.out) == [
        "::error title=The checks of Dennis-Otto/demo::The update fails the checks of "
        "Dennis-Otto/demo in the step Text files: CONTRIBUTING.md: has conflict "
        "markers. Its update pull request will fail the same way, while the update "
        f"to {base[:7]} passes them."
    ]
    assert (
        "| [Dennis-Otto/demo](https://github.com/Dennis-Otto/demo) | fail in "
        "`Text files`: CONTRIBUTING.md: has conflict markers |"
    ) in result.summary
    assert "| Conflicts | Checks |" not in result.summary


def test_a_test_of_the_project_that_reads_a_file_of_the_blueprint_fails(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # issue-assistant#549: a test of the project grepped after-checks.yml for the
    # words of a gate, which #1096 moved.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/README.md": "# Read me\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert result.checks == 1
    assert commands_of(result.out) == [
        "::error title=The checks of Dennis-Otto/demo::The update fails the checks of "
        "Dennis-Otto/demo in the step Tests: tests/test_readme.py::"
        "test_the_readme_keeps_its_title - AssertionError. Its update pull request "
        f"will fail the same way, while the update to {base[:7]} passes them."
    ]


def test_a_new_file_of_the_blueprint_that_a_test_of_the_project_misses_fails(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # dennis-otto.github.io#291: the new file of #1128 wasn't in the ruff.toml of
    # the project.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/.github/github_anchors.py": "ANCHORS = {}\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert result.checks == 1
    assert (
        "in the step Tests: tests/test_tools.py: AssertionError: "
        ".github/github_anchors.py. Its update"
    ) in commands_of(result.out)[0]


def test_an_update_that_the_checks_take_passes(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The other three repositories, whose update of v1.26.0 merged by itself.
    monkeypatch.setenv("GH_TOKEN", "a token of the job")
    monkeypatch.setenv("GITHUB_REF", "refs/pull/1166/merge")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "job.md"))
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/SUPPORT.md": "# Support\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert (result.kept, result.checks) == (0, 0)
    assert commands_of(result.out) == []
    assert "| [Dennis-Otto/demo](https://github.com/Dennis-Otto/demo) | pass |" in (
        result.summary
    )
    # The checks of the repository run without a token and write into no summary of
    # this job, and no fix ran.
    assert "token=none base=none" in result.out
    assert "of Dennis-Otto/demo at none" in result.out
    assert "From the checks of the repository." not in result.summary
    assert not (tmp_path / "job.md").exists()
    # The update is one commit on the repository, and its answers name the blueprint
    # as the repository has them.
    kept = tmp_path / "kept" / "demo"
    assert git(kept, "rev-parse", "HEAD^") == git(project, "rev-parse", "HEAD")
    assert git(kept, "log", "-1", "--format=%s") == "chore: update the blueprint"
    answers = (kept / ".copier-answers.yml").read_text(encoding="utf-8")
    theirs = (project / ".copier-answers.yml").read_text(encoding="utf-8")
    [source] = [line for line in theirs.splitlines() if line.startswith("_src_path:")]
    assert answers.count("_src_path: ") == 1
    assert f"\n{source}\n" in answers
    # Downstream points the clone at the checkout of the blueprint, by JSON.
    assert json.dumps(blueprint.as_posix()) not in answers
    assert "_commit: " in answers


def test_the_output_of_the_checks_gives_github_no_command(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/README.md": "# Read me\n"})

    out = checked(blueprint, remote, tmp_path, capsys, head, base).out

    assert "::group::Dennis-Otto/demo: scripts/check.sh\n::stop-commands::" in out
    assert "\nFAILED tests/test_readme.py::test_the_readme_keeps_its_title" in out
    assert out.count("::endgroup::") == out.count("::group::") == 3


def test_a_failure_that_the_fixes_mend_passes(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # paperless-sync#582 needed a fix of the style as well, which the fix bot makes.
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/style.txt": "bad\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert result.checks == 0
    assert commands_of(result.out) == []
    assert "| pass, after the fixes of the fix bot |" in result.summary
    assert "Dennis-Otto/demo: scripts/check.sh after the fixes" in result.out
    # The fixes run against the commit of the repository, as in its CI.
    assert f"fix base={git(project, 'rev-parse', 'HEAD')}\n" in result.out


# Checks that fail while a file holds the word bad, and a fix that replaces it.
BAD = """\
printf '\\n== %s\\n' "Words"
if grep -rqs bad -- "$BAD_FILE"; then
  echo "::error file=$BAD_FILE,line=1,title=Words::bad word"
  exit 1
fi
echo "Every check passed."
"""


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        # What a migration moves, which the bot commits onto the update.
        (".github/labels.toml", ""),
        ("docs/guide.md", ""),
        ("src/demo/__init__.py", ""),
        (".github/workflows/new.yml", "a path that the fix bot never writes"),
        (
            "scripts/tool.sh",
            "decides what a workflow runs, and the update merges unread, so the fix "
            "bot leaves its fix to a person",
        ),
        (
            ".github/dependency-review.yml",
            "decides what a workflow runs, and the update merges unread, so the fix "
            "bot leaves its fix to a person",
        ),
    ],
)
def test_only_a_fix_that_the_fix_bot_commits_onto_the_update_counts(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    reason: str,
) -> None:
    # The fix bot commits a fix onto the update of the blueprint, which merges by
    # itself, only where nobody needs to read it (decision 0142): Downstream passed
    # where the update would stay red when only such a fix mended its checks.
    commit(project, {"scripts/check.sh": BAD})
    monkeypatch.setenv("BAD_FILE", path)
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {f"template/{path}": "a bad line\n"})

    result = checked(
        blueprint,
        remote,
        tmp_path,
        capsys,
        head,
        base,
        fix=f"sed -i s/bad/good/ {path}",
    )

    if not reason:
        assert result.checks == 0
        assert commands_of(result.out) == []
        assert "| pass, after the fixes of the fix bot |" in result.summary
        return
    assert result.checks == 1
    assert commands_of(result.out) == [
        "::error title=The checks of Dennis-Otto/demo::The update fails the checks of "
        f"Dennis-Otto/demo in the step Words: {path}: bad word. Its update pull "
        f"request will fail the same way, while the update to {base[:7]} passes "
        f"them. The fix bot leaves these fixes to a person there: {path}: {reason}."
    ]
    # The checks ran without the fix, which is taken back.
    kept = tmp_path / "kept" / "demo"
    assert (kept / path).read_text(encoding="utf-8") == "a bad line\n"
    assert f"Dennis-Otto/demo: {downstream.CHECKS} after the fixes" not in result.out


def test_a_fix_that_adds_or_deletes_a_file_does_not_count(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The fix bot changes the files that the commit has, and adds or deletes none.
    commit(project, {"scripts/check.sh": BAD})
    monkeypatch.setenv("BAD_FILE", "bad.txt")
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/bad.txt": "bad\n"})

    result = checked(
        blueprint,
        remote,
        tmp_path,
        capsys,
        head,
        base,
        fix="rm bad.txt && echo good > good.txt",
    )

    assert result.checks == 1
    reason = "the fix bot changes files, it adds or deletes none"
    assert commands_of(result.out)[0].endswith(
        f"The fix bot leaves these fixes to a person there: bad.txt: {reason}; "
        f"good.txt: {reason}."
    )
    kept = tmp_path / "kept" / "demo"
    assert (kept / "bad.txt").is_file()
    assert not (kept / "good.txt").exists()


def test_a_failure_without_the_update_as_well_only_warns(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    commit(project, {"red": "\n"})
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/SUPPORT.md": "# Support\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert result.checks == 0
    assert commands_of(result.out) == [
        "::warning title=The checks of Dennis-Otto/demo::The checks of "
        "Dennis-Otto/demo fail in the step Tests: Tests: the main of the repository "
        f"is red, and the update to {base[:7]} fails them as well, in the step Tests: "
        "the failure is the repository's."
    ]
    assert "| fail in `Tests` without the update as well |" in result.summary


def test_a_step_that_fails_only_with_the_update_fails_on_a_red_main(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The tree to compare with fails a later step: it passed the one that the
    # update fails.
    commit(project, {"red": "\n"})
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(
        blueprint,
        {"template/CONTRIBUTING.md.jinja": "# {{ project_name }}\n\nOpen one.\n"},
    )

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert result.checks == 1
    assert commands_of(result.out)[0].endswith(
        f"while the update to {base[:7]} passes the step Text files."
    )


def test_without_a_base_the_repository_as_it_is_is_the_tree_to_compare_with(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # As the weekly run and the run after a push, which have no base.
    head = commit(blueprint, {"template/README.md": "# Read me\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head)

    assert result.checks == 1
    assert commands_of(result.out)[0].endswith(
        "while the repository without the update passes them."
    )
    assert "compared with the repository without the update" in result.summary


def test_without_a_base_a_repository_that_is_red_on_its_own_warns(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    commit(project, {"quiet": "\n"})
    head = commit(blueprint, {"template/SUPPORT.md": "# Support\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head)

    assert result.checks == 0
    # A failure that annotates nothing names the last lines of the step that failed,
    # not those that the checks printed before it.
    assert commands_of(result.out) == [
        "::warning title=The checks of Dennis-Otto/demo::The checks of "
        "Dennis-Otto/demo fail in the step Tests: The checks stopped., and "
        "the repository without the update fails them as well, in the step Tests: "
        "the failure is the repository's."
    ]


def test_tools_that_fail_to_install_only_with_the_update_fail(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/broken.lock": "\n"})
    prepare = '[[ ! -f broken.lock ]] || { echo "npm error: a broken lock"; exit 1; }'

    result = checked(blueprint, remote, tmp_path, capsys, head, base, prepare)

    assert result.checks == 1
    assert (
        "in the step The tools of the repository: npm error: a broken lock."
    ) in commands_of(result.out)[0]
    assert "::group::Dennis-Otto/demo: its tools\n" in result.out


def test_tools_that_fail_to_install_on_the_tree_to_compare_with_fail(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Both trees fail the tests, but the other one never got that far: a failure
    # that only the update brings must not pass as the repository's.
    commit(project, {"red": "\n"})
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/SUPPORT.md": "# Support\n"})
    prepare = '[[ -f SUPPORT.md ]] || { echo "uv error: a download failed"; exit 1; }'

    result = checked(blueprint, remote, tmp_path, capsys, head, base, prepare)

    assert result.checks == 1
    assert commands_of(result.out) == [
        "::error title=The checks of Dennis-Otto/demo::The update fails the checks of "
        "Dennis-Otto/demo in the step Tests: Tests: the main of the repository is red. "
        f"The tools of the update to {base[:7]} failed to install (uv error: a "
        "download failed), so nothing shows that the failure is the repository's: "
        "run the job again."
    ]
    assert "; the tree to compare with has no tools |" in result.summary


def test_a_second_run_of_only_in_the_same_folder_starts_anew(
    blueprint: Path,
    remote: Path,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/SUPPORT.md": "# Support\n"})
    (tmp_path / "kept" / "demo-files").mkdir(parents=True)
    (tmp_path / "kept" / "demo-files" / "stale").write_text("\n", encoding="utf-8")

    first = checked(blueprint, remote, tmp_path, capsys, head, base)
    second = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert (first.kept, first.checks, second.kept, second.checks) == (0, 0, 0, 0)
    assert not (tmp_path / "kept" / "demo-files" / "stale").exists()


def test_a_repository_without_checks_gets_a_notice(
    blueprint: Path, remote: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = git(blueprint, "rev-parse", "HEAD")
    head = commit(blueprint, {"template/README.md": "# Read me\n"})

    result = checked(blueprint, remote, tmp_path, capsys, head, base)

    assert result.checks == 0
    assert commands_of(result.out) == [
        "::notice title=The checks of Dennis-Otto/demo::Dennis-Otto/demo has no "
        "scripts/check.sh."
    ]
    assert "| no `scripts/check.sh` |" in result.summary


def test_the_checks_need_the_clones_of_only(
    blueprint: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["--checks", "demo", "--work", str(tmp_path)]
    assert downstream.main(arguments, root=blueprint) == 2
    assert "run --only demo with the same --work first" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        downstream.main(["--checks", "demo"], root=blueprint)


def test_only_a_repository_of_the_answers_can_be_kept(
    blueprint: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["--only", "elsewhere", "--work", str(tmp_path)]
    assert downstream.main(arguments, root=blueprint) == 2
    assert "tests/answers/elsewhere.yml doesn't exist" in capsys.readouterr().err


def test_an_update_that_fails_keeps_nothing(
    blueprint: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = [
        "--only",
        "demo",
        "--work",
        str(tmp_path / "kept"),
        "--source",
        (tmp_path / "nowhere").as_posix(),
        "--summary",
        str(tmp_path / "summary.md"),
    ]

    assert downstream.main(arguments, root=blueprint, sleep=lambda seconds: None) == 1
    assert "::error title=The update of Dennis-Otto/demo::" in capsys.readouterr().out
    assert not (tmp_path / "kept" / "demo.json").exists()


@pytest.mark.parametrize(
    ("output", "found"),
    [
        ("::error::a message\n", ["a message"]),
        ("::error title=A%2C title::50%25%0Aof it\n", ["A, title: 50% of it"]),
        ("::error file=a.py::once\n::error file=a.py::once\n", ["a.py: once"]),
        ("FAILED tests/test_a.py::test_b\r\n", ["tests/test_a.py::test_b"]),
        ("one\n\ntwo\nthree\nfour\n", ["two", "three", "four"]),
        ("", []),
        # The checks that say FAIL, in their order, after the tests of pytest.
        ("FAIL: b.yml: no\nok\nFAIL: a.yml: no\r\n", ["b.yml: no", "a.yml: no"]),
        ("FAIL  src/a.test.ts\nTests: 1 failed\n", ["src/a.test.ts"]),
        ("FAILED tests/test_a.py::test_b\nFAIL: a.yml\n", ["tests/test_a.py::test_b"]),
        # Only the step that failed, the last that scripts/check.sh started.
        ("== Tests\nFAIL: passed.yml\n== Scripts\nlast\n", ["last"]),
        ("::error::earlier\n== Scripts\nFAILED t.py::t\n", ["t.py::t"]),
        # The block of the PR coach explains the step but isn't what failed.
        (
            "== Scripts\ncp a b\nwhat broke\nPR coach: Scripts (scripts/check.sh)\n"
            "  How to fix it: run it\n  More: CONTRIBUTING.md#checks\n"
            "::notice title=PR coach%3A Scripts::explained\n",
            ["cp a b", "what broke"],
        ),
        ("== Scripts\n::group::the log\nlast\n::endgroup::\n", ["last"]),
        # Run 46331732535: the first failing check of the step comes first.
        (
            "== Tests\nFAIL: an earlier step\n== Scripts of the end-to-end tests\n"
            "FAIL: demo.yml: the versions of Harden-Runner differ\n"
            "cp img/app.svg docs/images/app.svg\n"
            "PR coach: Scripts of the end-to-end tests (scripts/check.sh)\n"
            "  More: CONTRIBUTING.md#checks\n"
            "::notice title=PR coach%3A …::…\n",
            ["demo.yml: the versions of Harden-Runner differ"],
        ),
    ],
)
def test_what_failed_comes_from_the_annotations_the_tests_or_the_last_lines(
    output: str, found: list[str]
) -> None:
    assert downstream.Outcome(False, [], output).found() == found
    assert downstream.Outcome(False, [], output).step == "scripts/check.sh"


def test_a_file_that_git_left_read_only_is_removed(tmp_path: Path) -> None:
    kept = tmp_path / "object"
    kept.write_text("\n", encoding="utf-8")
    kept.chmod(stat.S_IREAD)

    downstream.writable(os.unlink, str(kept), PermissionError(str(kept)))

    assert not kept.exists()
    with pytest.raises(FileNotFoundError):
        downstream.writable(os.unlink, str(kept), FileNotFoundError(str(kept)))
