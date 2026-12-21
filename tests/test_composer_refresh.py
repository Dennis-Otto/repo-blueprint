"""Tests of blueprint/composer_refresh.py, which builds each composer.lock of Renovate's
weekly refresh again from that of main, and of the part of Composer of its command
blueprint.py locks --refresh."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from blueprint import composer_refresh
from blueprint.cli import main
from blueprint.composer_refresh import (
    NO_LOCK,
    UPDATE,
    composer_update,
    own_updates,
    rebuild,
    refreshed,
    versions_of,
    write,
)

GIT = shutil.which("git")
needs_git = pytest.mark.skipif(
    GIT is None, reason="the refresh compares the lock files with those that git keeps"
)
# A Nextcloud app, as the blueprint makes one: Psalm and PHPUnit are named, and
# symfony/console with a range that Renovate widens, so that only the refresh moves it.
MANIFEST = {
    "name": "octo/app",
    "type": "nextcloud-app",
    "require": {"php": "^8.2", "ext-filter": "*"},
    "require-dev": {
        "phpunit/phpunit": "^12.0",
        "symfony/console": "^6.4 || ^7.4",
        "vimeo/psalm": "^7.0",
    },
}


def lock(**versions: str) -> dict[str, Any]:
    """A composer.lock of the tools of MANIFEST, by the versions of the packages that
    they need, with the version of each package given by its name in Python."""
    names = {
        "psalm": "vimeo/psalm",
        "phpunit": "phpunit/phpunit",
        "console": "symfony/console",
        "parser": "nikic/php-parser",
        "diff": "sebastian/diff",
    }
    return {
        "content-hash": "1d0e",
        "packages": [],
        "packages-dev": [
            {"name": names[key], "version": version}
            for key, version in sorted(versions.items())
        ],
    }


MAIN = lock(psalm="7.45.2", phpunit="12.5.48", console="v7.4.26", parser="v5.6.1")
# Renovate's refresh: everything at its newest, Psalm too.
RENOVATE = lock(
    psalm="7.46.0", phpunit="12.5.48", console="v7.4.27", parser="v5.7.0", diff="7.0.2"
)
# What Composer writes from main for the packages that composer.json doesn't name.
REBUILT = lock(psalm="7.45.2", phpunit="12.5.48", console="v7.4.27", parser="v5.7.0")


def dumped(content: object) -> str:
    return json.dumps(content, indent=4) + "\n"


class FakeComposer:
    """composer update, which records the folder, the packages that it was asked to
    update and the lock file that it started from, and writes result."""

    def __init__(self, result: object, returncode: int = 0, stderr: str = "") -> None:
        self.result = result
        self.returncode = returncode
        self.stderr = stderr
        self.calls: list[tuple[Path, list[str], object]] = []

    def __call__(
        self, folder: Path, packages: Sequence[str]
    ) -> subprocess.CompletedProcess[str]:
        path = folder / "composer.lock"
        self.calls.append(
            (folder, list(packages), json.loads(path.read_text(encoding="utf-8")))
        )
        path.write_text(dumped(self.result), encoding="utf-8", newline="\n")
        return subprocess.CompletedProcess(
            ["composer"], self.returncode, "out", self.stderr
        )


def repository(root: Path, files: dict[str, str]) -> Path:
    """A git repository whose main commits these files."""
    assert GIT
    subprocess.run([GIT, "init", "--quiet", str(root)], check=True)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    subprocess.run([GIT, "add", "-A"], cwd=root, check=True)
    subprocess.run(
        [
            *(GIT, "-c", "user.name=Test", "-c", "user.email=test@example.com"),
            *("commit", "--quiet", "--no-gpg-sign", "-m", "main"),
        ],
        cwd=root,
        check=True,
    )
    return root


def refreshed_by_renovate(tmp_path: Path, refresh: object = RENOVATE) -> Path:
    """A repository of main, in which Renovate's refresh wrote its lock file."""
    root = repository(
        tmp_path,
        {"composer.json": dumped(MANIFEST), "composer.lock": dumped(MAIN)},
    )
    (root / "composer.lock").write_text(dumped(refresh), encoding="utf-8", newline="\n")
    return root


def status(root: Path) -> str:
    assert GIT
    return subprocess.run(
        [GIT, "status", "--porcelain", "--", "composer.lock"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def read(root: Path) -> object:
    return json.loads((root / "composer.lock").read_text(encoding="utf-8"))


# ------------------------------------------------------------- what the lock holds


@needs_git
def test_the_refresh_builds_again_each_lock_file_of_composer_that_renovate_wrote(
    tmp_path: Path,
) -> None:
    root = repository(
        tmp_path,
        {
            "composer.json": dumped(MANIFEST),
            "composer.lock": dumped(MAIN),
            "tools/composer.json": dumped(MANIFEST),
            "tools/composer.lock": dumped(MAIN),
            "docs/composer.lock": dumped(MAIN),
            "vendor/octo/lib/composer.json": dumped(MANIFEST),
            "vendor/octo/lib/composer.lock": dumped(MAIN),
            "package-lock.json": "{}\n",
        },
    )
    for name in (
        "composer.lock",
        "docs/composer.lock",
        "vendor/octo/lib/composer.lock",
        "package-lock.json",
    ):
        (root / name).write_text("changed\n", encoding="utf-8")

    # Not the one that the refresh left alone, one without a composer.json beside it,
    # one below vendor/ or another file.
    assert refreshed(root) == ["composer.lock"]
    (root / "composer.lock").unlink()
    assert refreshed(root) == []


@pytest.mark.parametrize(
    "content",
    [
        None,
        b"no json",
        b"[]",
        b'{"packages": {"octo/lib": "1.0"}}',
        b'{"packages-dev": [1]}',
        b'{"packages": [{"version": "1.0"}]}',
    ],
    ids=["missing", "no json", "no object", "no list", "no entry", "no name"],
)
def test_a_file_that_is_no_lock_file_of_composer_has_no_versions(
    content: bytes | None,
) -> None:
    assert versions_of(content) is None


def test_the_versions_of_a_lock_file_are_those_of_both_of_its_lists() -> None:
    content = {
        "packages": [{"name": "octo/lib", "version": "1.0.0"}],
        "packages-dev": [{"name": "octo/tool"}],
    }

    assert versions_of(json.dumps(content).encode()) == {
        "octo/lib": "1.0.0",
        "octo/tool": "",
    }
    assert versions_of(b"{}") == {}


def test_the_packages_that_update_on_their_own_are_those_that_composer_json_names() -> (
    None
):
    # Not PHP or an extension, not a range that Renovate widens, and nothing that
    # isn't a range.
    assert own_updates(MANIFEST) == {"phpunit/phpunit", "vimeo/psalm"}
    assert own_updates(
        {"require": {"octo/lib": "^1|^2", "octo/other": 1}, "require-dev": []}
    ) == {"octo/lib"}
    # Renovate widens every range of an extension of TYPO3.
    assert own_updates(MANIFEST | {"type": "typo3-cms-extension"}) == set()


@needs_git
def test_composer_builds_the_refresh_again_from_what_it_keeps_of_main(
    tmp_path: Path,
) -> None:
    root = refreshed_by_renovate(tmp_path)
    composer = FakeComposer(REBUILT)

    found = rebuild(root, "composer.lock", composer)

    # Composer starts from the lock file of main and moves every package of it but
    # those that composer.json names and their own updates move.
    assert composer.calls == [
        (root, ["nikic/php-parser", "symfony/console"], MAIN),
    ]
    assert json.loads(found.content) == REBUILT
    assert (found.kept, found.moved) == (("vimeo/psalm@7.45.2",), 2)
    # The file stays as Renovate wrote it, until the command writes what Composer did.
    assert read(root) == RENOVATE


@needs_git
def test_a_refresh_that_moves_nothing_named_stays_as_renovate_wrote_it(
    tmp_path: Path,
) -> None:
    refresh = lock(
        psalm="7.45.2", phpunit="12.5.48", console="v7.4.27", parser="v5.7.0"
    )
    root = refreshed_by_renovate(tmp_path, refresh)
    composer = FakeComposer(REBUILT)

    found = rebuild(root, "composer.lock", composer)

    assert composer.calls == []
    assert json.loads(found.content) == refresh
    assert (found.kept, found.moved) == ((), 2)


@needs_git
def test_a_lock_file_of_named_packages_alone_goes_back_to_main(tmp_path: Path) -> None:
    main_lock = lock(psalm="7.45.2", phpunit="12.5.48")
    root = repository(
        tmp_path,
        {"composer.json": dumped(MANIFEST), "composer.lock": dumped(main_lock)},
    )
    (root / "composer.lock").write_text(dumped(RENOVATE), encoding="utf-8")
    composer = FakeComposer(REBUILT)

    found = rebuild(root, "composer.lock", composer)

    # Nothing is left for Composer to move.
    assert composer.calls == []
    assert json.loads(found.content) == main_lock
    assert found.kept == ("vimeo/psalm@7.45.2",)


@needs_git
@pytest.mark.parametrize(
    ("files", "refresh", "manifest"),
    [
        ({"composer.json": dumped(MANIFEST)}, dumped(RENOVATE), dumped(MANIFEST)),
        (
            {"composer.json": dumped(MANIFEST), "composer.lock": dumped(MAIN)},
            "no json\n",
            dumped(MANIFEST),
        ),
        (
            {"composer.json": dumped(MANIFEST), "composer.lock": "no json\n"},
            dumped(RENOVATE),
            dumped(MANIFEST),
        ),
        (
            {"composer.json": dumped(MANIFEST), "composer.lock": dumped(MAIN)},
            dumped(RENOVATE),
            "no json\n",
        ),
        (
            {"composer.json": dumped(MANIFEST), "composer.lock": dumped(MAIN)},
            dumped(RENOVATE),
            "[]\n",
        ),
    ],
    ids=["main lacks it", "renovate's", "main's", "no manifest", "no object"],
)
def test_a_lock_file_that_composer_cant_read_stays_as_renovate_wrote_it(
    tmp_path: Path, files: dict[str, str], refresh: str, manifest: str
) -> None:
    root = repository(tmp_path, files)
    (root / "composer.lock").write_text(refresh, encoding="utf-8")
    (root / "composer.json").write_text(manifest, encoding="utf-8")
    composer = FakeComposer(REBUILT)

    found = rebuild(root, "composer.lock", composer)

    assert found.note == NO_LOCK
    assert composer.calls == []


@needs_git
@pytest.mark.parametrize(
    ("stderr", "failure"),
    [
        (
            "Your requirements could not be resolved\n",
            "Your requirements could not be resolved",
        ),
        ("", "out"),
    ],
    ids=["its error", "its output"],
)
def test_a_build_that_composer_refuses_leaves_renovates_lock_file(
    tmp_path: Path, stderr: str, failure: str
) -> None:
    root = refreshed_by_renovate(tmp_path)
    composer = FakeComposer(REBUILT, returncode=2, stderr=stderr)

    found = rebuild(root, "composer.lock", composer)

    assert found.failure == failure
    assert read(root) == RENOVATE


@needs_git
def test_renovate_takes_a_refresh_that_equals_main(tmp_path: Path) -> None:
    root = refreshed_by_renovate(tmp_path)
    found = rebuild(root, "composer.lock", FakeComposer(MAIN))

    write(root, found)

    # Renovate's refresh is in the index, and the file differs from it: Renovate takes
    # what Composer wrote, not its own.
    assert read(root) == MAIN
    assert status(root) == "MM composer.lock\n"


def test_composer_writes_only_the_lock_file_and_runs_no_code_of_a_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        calls.append((command, options["cwd"], options["check"]))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)

    composer_update("/usr/bin/composer")(tmp_path, ["octo/a", "octo/b"])

    assert calls == [
        (
            ["/usr/bin/composer", "update", "octo/a", "octo/b", *UPDATE[1:]],
            tmp_path,
            False,
        )
    ]
    assert {"--no-install", "--no-scripts", "--no-plugins"} <= set(UPDATE)


# ------------------------------------------------------------------ the command


def with_composer(
    monkeypatch: pytest.MonkeyPatch, composer: FakeComposer | None
) -> list[str]:
    """The fake Composer for the command, none for a missing one, and the paths of
    Composer that it was asked for."""
    asked: list[str] = []

    def update(path: str) -> FakeComposer:
        asked.append(path)
        assert composer
        return composer

    monkeypatch.setattr(composer_refresh, "composer_update", update)
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name, **options: (
            None if composer is None and name == "composer" else f"/usr/bin/{name}"
        ),
    )
    return asked


@needs_git
def test_the_command_builds_the_refresh_of_composer_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    asked = with_composer(monkeypatch, FakeComposer(REBUILT))

    assert main(["locks", "--refresh"], root=root) == 0

    assert asked == ["/usr/bin/composer"]
    assert read(root) == REBUILT
    assert status(root) == "MM composer.lock\n"
    assert capsys.readouterr().out == (
        "composer.lock: built again from main; it keeps vimeo/psalm@7.45.2, which "
        "composer.json names and its own update moves, and lets Composer move the 2 "
        "other package(s).\n"
    )


@needs_git
def test_a_rebuild_that_equals_renovates_refresh_stays_out_of_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    with_composer(monkeypatch, FakeComposer(RENOVATE))

    assert main(["locks", "--refresh"], root=root) == 0

    assert status(root) == " M composer.lock\n"
    assert capsys.readouterr().out.startswith("composer.lock: built again from main")


@needs_git
def test_the_command_leaves_a_refresh_that_moves_nothing_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    refresh = lock(
        psalm="7.45.2", phpunit="12.5.48", console="v7.4.27", parser="v5.7.0"
    )
    root = refreshed_by_renovate(tmp_path, refresh)
    with_composer(monkeypatch, FakeComposer(REBUILT))

    assert main(["locks", "--refresh"], root=root) == 0

    assert read(root) == refresh
    assert capsys.readouterr().out == (
        "composer.lock: the refresh moves no package that composer.json names, so it "
        "stays as Renovate wrote it.\n"
    )


@needs_git
def test_the_command_leaves_a_file_that_composer_cant_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path, "no json")
    with_composer(monkeypatch, FakeComposer(REBUILT))

    assert main(["locks", "--refresh"], root=root) == 0

    assert capsys.readouterr().out == (
        f"composer.lock: left as Renovate refreshed it, for {NO_LOCK}.\n"
    )


@needs_git
def test_a_refresh_that_composer_cant_build_again_stays_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    with_composer(monkeypatch, FakeComposer(REBUILT, returncode=2, stderr="refused"))

    assert main(["locks", "--refresh"], root=root) == 1

    assert read(root) == RENOVATE
    assert capsys.readouterr().out == (
        "composer.lock: Composer can't build it again from main:\nrefused\n"
        "The refresh keeps these lock files as Renovate wrote them, with the newest "
        "version of each package that composer.json names.\n"
    )


@needs_git
def test_a_refresh_of_composer_without_composer_stays_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    with_composer(monkeypatch, None)

    assert main(["locks", "--refresh"], root=root) == 1

    assert read(root) == RENOVATE
    assert capsys.readouterr().out.startswith("Composer is not installed here")


@needs_git
def test_a_refresh_of_pip_compile_and_composer_builds_each_of_its_lock_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository(
        tmp_path,
        {
            "composer.json": dumped(MANIFEST),
            "composer.lock": dumped(MAIN),
            "requirements.in": "alpha\n",
            "requirements.txt": "alpha==1.0\n",
        },
    )
    (root / "composer.lock").write_text(dumped(RENOVATE), encoding="utf-8")
    (root / "requirements.txt").write_text("alpha==1.5\n", encoding="utf-8")
    with_composer(monkeypatch, FakeComposer(REBUILT))
    monkeypatch.setattr(
        shutil, "which", lambda name, **options: None if name == "uv" else name
    )

    # Without uv, the files of pip-compile keep the newest versions, and the command
    # fails; Composer still builds its file again.
    assert main(["locks", "--refresh"], root=root) == 1

    out = capsys.readouterr().out
    assert out.startswith("uv is not installed here")
    assert "composer.lock: built again from main" in out
    assert read(root) == REBUILT
