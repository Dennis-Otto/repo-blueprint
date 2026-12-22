"""Tests of blueprint/npm_refresh.py, which builds each package-lock.json of Renovate's
weekly refresh again from that of main, and of the part of npm of its command
blueprint.py locks --refresh."""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import threading
import urllib.parse
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from blueprint import lock_age, npm_refresh
from blueprint.cli import main
from blueprint.lock_age import Unanswered, Undated
from blueprint.npm_overrides import INSTALL
from blueprint.npm_refresh import (
    NO_LOCK,
    Packages,
    dated,
    keep,
    named,
    needed,
    npm_before,
    packages_of,
    rebuild,
    refreshed,
    resolved,
    write,
)

GIT = shutil.which("git")
needs_git = pytest.mark.skipif(
    GIT is None, reason="the refresh compares the lock files with those that git keeps"
)
NPM = shutil.which("npm")
needs_npm = pytest.mark.skipif(NPM is None, reason="the test builds with npm itself")
REGISTRY = "https://registry.npmjs.org/"
# A Monday of the refresh, whose cutoff is a week before the start of its day.
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
WEEK = datetime(2026, 12, 14, tzinfo=UTC)
LONG_AGO = datetime(2026, 11, 1, tzinfo=UTC)
YOUNG = datetime(2026, 12, 17, 23, 46, tzinfo=UTC)
MANIFEST = {
    "name": "project",
    "devDependencies": {
        "@biomejs/biome": "^2.6.0",
        "minimatch": "^11.0.0",
        "playwright-core": "^1.65.0",
    },
}


def package(name: str, version: str, **needs: str) -> dict[str, Any]:
    """The entry of a package of the registry, with the packages that it needs."""
    tarball = f"{REGISTRY}{name}/-/{name.rpartition('/')[2]}-{version}.tgz"
    entry: dict[str, Any] = {"version": version, "resolved": tarball}
    if needs:
        entry["dependencies"] = needs
    return entry


def lock(folders: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A package-lock.json of version 3 for MANIFEST with these packages, by their
    folder."""
    root = {"name": "project", "devDependencies": MANIFEST["devDependencies"]}
    return {
        "name": "project",
        "lockfileVersion": 3,
        "requires": True,
        "packages": {"": root, **folders},
    }


def dumped(content: dict[str, Any]) -> str:
    return json.dumps(content, indent=2) + "\n"


# main: Biome of before, the young playwright-core 1.66.1, which came without the week,
# and minimatch with what it needs.
BIOME = "node_modules/@biomejs/biome"
CLI = "node_modules/@biomejs/cli-linux-x64"
PLAYWRIGHT = "node_modules/playwright-core"
MINIMATCH = "node_modules/minimatch"
BRACES = "node_modules/brace-expansion"
BALANCED = "node_modules/balanced-match"


def biome(version: str) -> dict[str, dict[str, Any]]:
    """Biome with the binary of one system, which it asks for exactly."""
    return {
        BIOME: package(
            "@biomejs/biome", version, **{"@biomejs/cli-linux-x64": version}
        ),
        CLI: package("@biomejs/cli-linux-x64", version),
    }


def minimatch(version: str, braces: str) -> dict[str, dict[str, Any]]:
    """minimatch with what it needs."""
    return {
        MINIMATCH: package("minimatch", version, **{"brace-expansion": "^5"}),
        BRACES: package("brace-expansion", braces, **{"balanced-match": "^4"}),
        BALANCED: package("balanced-match", "4.0.4"),
    }


# main: Biome of before, the young playwright-core 1.66.1, which came without the week,
# and minimatch with what it needs.
MAIN = lock(
    {
        **biome("2.6.10"),
        PLAYWRIGHT: package("playwright-core", "1.66.1"),
        **minimatch("11.0.10", "5.1.2"),
    }
)
# Renovate's refresh: every range anew from versions a week old, so the new Biome,
# which formats the code anew, and playwright-core taken back to 1.66.0.
RENOVATE = lock(
    {
        **biome("2.6.11"),
        PLAYWRIGHT: package("playwright-core", "1.66.0"),
        **minimatch("11.0.13", "5.1.4"),
    }
)
# What npm writes from versions a week old onto what the refresh keeps of main.
REBUILT = lock(
    {
        **biome("2.6.10"),
        PLAYWRIGHT: package("playwright-core", "1.66.1"),
        **minimatch("11.0.10", "5.1.4"),
    }
)


def released(name: str, version: str) -> datetime:
    """The registry of npm for the tests: playwright-core 1.66.1 is younger than the
    week, every other version long ago."""
    return YOUNG if (name, version) == ("playwright-core", "1.66.1") else LONG_AGO


class FakeNpm:
    """npm, which writes the lock file that a test gives it, on later runs those of
    then in turn and the last one again, and keeps the folder, the moment of --before=
    and the lock file that it found."""

    def __init__(
        self,
        result: dict[str, Any] | None,
        returncode: int = 0,
        stderr: str = "",
        then: tuple[dict[str, Any], ...] = (),
    ) -> None:
        self.results = [result, *then]
        self.returncode = returncode
        self.stderr = stderr
        self.calls: list[tuple[Path, datetime, dict[str, Any]]] = []

    def __call__(
        self, folder: Path, before: datetime
    ) -> subprocess.CompletedProcess[str]:
        path = folder / "package-lock.json"
        result = self.results[min(len(self.calls), len(self.results) - 1)]
        self.calls.append(
            (folder, before, json.loads(path.read_text(encoding="utf-8")))
        )
        if result is not None:
            path.write_text(dumped(result), encoding="utf-8", newline="\n")
        return subprocess.CompletedProcess(["npm"], self.returncode, "out", self.stderr)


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


def refreshed_by_renovate(tmp_path: Path) -> Path:
    """A repository of main, in which Renovate's refresh wrote its lock file."""
    root = repository(
        tmp_path,
        {"package.json": dumped(MANIFEST), "package-lock.json": dumped(MAIN)},
    )
    (root / "package-lock.json").write_text(
        dumped(RENOVATE), encoding="utf-8", newline="\n"
    )
    return root


def status(root: Path) -> str:
    assert GIT
    return subprocess.run(
        [GIT, "status", "--porcelain", "--", "package-lock.json"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


# ------------------------------------------------------------- what the lock holds


@needs_git
def test_the_refresh_builds_again_each_lock_file_of_npm_that_renovate_wrote(
    tmp_path: Path,
) -> None:
    root = repository(
        tmp_path,
        {
            "package.json": dumped(MANIFEST),
            "package-lock.json": dumped(MAIN),
            "docs/package.json": dumped(MANIFEST),
            "docs/package-lock.json": dumped(MAIN),
            "tools/package-lock.json": dumped(MAIN),
            "vendor/node_modules/a/package.json": dumped(MANIFEST),
            "vendor/node_modules/a/package-lock.json": dumped(MAIN),
            "requirements.txt": "alpha==1.0\n",
        },
    )
    for name in (
        "package-lock.json",
        "tools/package-lock.json",
        "vendor/node_modules/a/package-lock.json",
        "requirements.txt",
    ):
        (root / name).write_text("changed\n", encoding="utf-8")

    # Not the one that the refresh left alone, one without a package.json beside it,
    # one below node_modules/ or another file.
    assert refreshed(root) == ["package-lock.json"]
    (root / "package-lock.json").unlink()
    assert refreshed(root) == []


@pytest.mark.parametrize(
    "content",
    [None, b"no json", b"[]", b'{"lockfileVersion": 1}', b'{"packages": {"": 1}}'],
    ids=["missing", "no json", "no object", "npm 6", "no entries"],
)
def test_a_file_that_is_no_lock_file_of_npm_7_has_no_packages(
    content: bytes | None,
) -> None:
    assert packages_of(content) is None


def test_a_package_resolves_as_node_finds_it() -> None:
    packages: Packages = {
        "": {},
        "node_modules/a": {},
        "node_modules/a/node_modules/b": {},
        "node_modules/a/node_modules/b/node_modules/c": {},
        "node_modules/c": {},
        "node_modules/d": {},
        "packages/web": {},
        "packages/web/node_modules/d": {},
    }

    assert resolved(packages, "node_modules/a/node_modules/b", "c") == (
        "node_modules/a/node_modules/b/node_modules/c"
    )
    assert resolved(packages, "node_modules/a/node_modules/b", "d") == "node_modules/d"
    assert resolved(packages, "node_modules/a", "c") == "node_modules/c"
    # A workspace looks in its own folder first, then in that of the root.
    assert resolved(packages, "packages/web", "d") == "packages/web/node_modules/d"
    assert resolved(packages, "packages/web", "c") == "node_modules/c"
    assert resolved(packages, "", "e") is None


def test_the_packages_that_a_package_json_names_are_those_of_the_root_and_workspaces() -> (
    None
):
    packages: Packages = {
        "": {"devDependencies": {"a": "^1"}, "peerDependencies": {"gone": "^1"}},
        "packages/web": {
            "dependencies": {"b": ">= 1.2.0"},
            "optionalDependencies": {"a": "^1"},
        },
        "node_modules/a": {"dependencies": {"c": "^1"}},
        "node_modules/c": {},
        "node_modules/web": {"resolved": "packages/web", "link": True},
        "packages/web/node_modules/b": {},
    }

    # Not what those packages need in turn, nor one that the lock file lacks.
    assert named(packages) == {"node_modules/a", "packages/web/node_modules/b"}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        # Renovate's rangeStrategy "auto" widens these, so only the refresh moves a
        # version within them.
        ("peerDependencies", "^1.0.0"),
        ("devDependencies", ">=1.0.0 <2.0.0"),
        ("devDependencies", "1.x || 2.x"),
        ("devDependencies", "1.0.0 - 2.0.0"),
        ("devDependencies", None),
    ],
)
def test_the_refresh_moves_a_package_that_no_update_of_its_own_moves(
    key: str, value: str | None
) -> None:
    packages: Packages = {"": {key: {"a": value}}, "node_modules/a": {}}

    assert named(packages) == set()


@pytest.mark.parametrize("value", ["^2.5.15", "~1.2", ">= 1.2.0", "1.66.1", "*", ""])
def test_a_simple_range_is_one_that_an_update_of_its_own_moves(value: str) -> None:
    packages: Packages = {"": {"devDependencies": {"a": value}}, "node_modules/a": {}}

    assert named(packages) == {"node_modules/a"}


def test_a_package_needs_what_it_needs_in_turn() -> None:
    packages: Packages = {
        "node_modules/a": {
            "dependencies": {"b": "^1"},
            "peerDependencies": {"gone": "1"},
        },
        "node_modules/b": {"optionalDependencies": {"c": "^1"}},
        # A cycle, and a nested copy that wins over the one of the root.
        "node_modules/c": {"dependencies": {"a": "^1", "d": "^2"}},
        "node_modules/c/node_modules/d": {},
        "node_modules/d": {},
        "node_modules/e": {},
    }

    assert needed(packages, "node_modules/a") == {
        "node_modules/a",
        "node_modules/b",
        "node_modules/c",
        "node_modules/c/node_modules/d",
    }


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (package("a", "1.0.0"), True),
        ({"version": "1.0.0"}, True),
        ({"resolved": "packages/web", "link": True}, False),
        (
            {"version": "1.0.0", "resolved": "git+ssh://git@github.com/o/a.git#0a1b"},
            False,
        ),
    ],
    ids=["registry", "no address", "link", "git"],
)
def test_the_registry_dates_only_the_packages_that_it_serves(
    entry: dict[str, Any], expected: bool
) -> None:
    assert dated(entry) is expected


# ------------------------------------------------------------------ what stays


def test_the_refresh_keeps_what_a_package_json_names_and_a_young_version_of_main() -> (
    None
):
    asked: list[tuple[str, str]] = []

    def dates(name: str, version: str) -> datetime:
        asked.append((name, version))
        return released(name, version)

    folders, young, unanswered = keep(
        MAIN["packages"], RENOVATE["packages"], WEEK, dates
    )

    # Biome and minimatch, which package.json names, come with their own update;
    # playwright-core stays at the version of main, younger than the week, and
    # balanced-match, which the refresh left as main has it. npm takes the rest anew.
    assert folders == {"", BIOME, MINIMATCH, PLAYWRIGHT, BALANCED}
    assert young == {PLAYWRIGHT}
    assert unanswered == ()
    # Each version of main that the refresh replaced, once.
    assert sorted(asked) == [
        ("@biomejs/biome", "2.6.10"),
        ("@biomejs/cli-linux-x64", "2.6.10"),
        ("brace-expansion", "5.1.2"),
        ("minimatch", "11.0.10"),
        ("playwright-core", "1.66.1"),
    ]


def test_a_young_version_of_main_keeps_what_it_needs_as_main_has_it() -> None:
    old = {
        "": {"devDependencies": {"a": "^1"}},
        "node_modules/a": package("a", "1.0.0", b="^1"),
        "node_modules/b": package("b", "1.2.0", c="^1"),
        "node_modules/c": package("c", "1.0.0"),
        "node_modules/d": package("d", "1.0.0"),
    }
    new = {
        "": {"devDependencies": {"a": "^1"}},
        "node_modules/a": package("a", "1.0.0", b="^1"),
        "node_modules/b": package("b", "1.1.0", c="^1"),
        "node_modules/c": package("c", "1.1.0"),
        "node_modules/d": package("d", "1.1.0"),
    }

    # b 1.2.0 is young: no version that new is a week old, so it stays with the c
    # that it needs, which npm can't take anew either; d moves.
    folders, young, _ = keep(
        old, new, WEEK, lambda name, version: YOUNG if name == "b" else LONG_AGO
    )

    assert young == {"node_modules/b"}
    assert folders == {"", "node_modules/a", "node_modules/b", "node_modules/c"}


def test_a_version_that_the_registry_cant_date_stays_as_main_has_it() -> None:
    old = {
        "": {},
        "node_modules/git": {"version": "1.0.0", "resolved": "git+https://x/g.git#1"},
        "node_modules/gone": package("gone", "1.0.0"),
        "node_modules/silent": package("silent", "1.0.0"),
        "node_modules/old": package("old", "1.0.0"),
    }
    new = {
        "": {},
        "node_modules/git": {"version": "1.0.1", "resolved": "git+https://x/g.git#2"},
        "node_modules/gone": package("gone", "1.0.1"),
        "node_modules/silent": package("silent", "1.0.1"),
        "node_modules/old": package("old", "1.0.1"),
    }
    asked: list[str] = []

    def dates(name: str, version: str) -> datetime:
        asked.append(name)
        if name == "gone":
            raise Undated("the registry of npm names no time of it")
        if name == "silent":
            raise Unanswered("https://registry.npmjs.org/silent: 503")
        return LONG_AGO

    folders, young, unanswered = keep(old, new, WEEK, dates)

    # A version from git, one that the registry doesn't date and one that it gave no
    # answer about stay; only the last one is named, as a later run may learn it.
    assert sorted(asked) == ["gone", "old", "silent"]
    assert young == {"node_modules/git", "node_modules/gone", "node_modules/silent"}
    assert folders == {"", *young}
    assert unanswered == ("silent@1.0.0",)


def test_a_bundled_package_stays_where_the_one_that_bundles_it_stays() -> None:
    bundled = {"version": "1.0.0", "inBundle": True}
    old = {
        "": {"devDependencies": {"kept": "^1", "moved": "^1"}},
        "node_modules/kept": package("kept", "1.0.0"),
        "node_modules/kept/node_modules/a": bundled,
        "node_modules/kept/node_modules/a/node_modules/b": bundled,
        "node_modules/moved": package("moved", "1.0.0"),
        "node_modules/moved/node_modules/c": bundled,
        "node_modules/loose": package("loose", "1.0.0"),
        "node_modules/loose/node_modules/d": bundled,
    }
    new = {**old, "node_modules/loose": package("loose", "2.0.0")}
    del new["node_modules/loose/node_modules/d"]
    old["node_modules/moved"] = package("moved", "0.9.0")

    folders, _, _ = keep(old, new, WEEK, lambda name, version: LONG_AGO)

    # moved is no longer as main has it, but package.json names it: it stays with
    # what it bundles. loose moves, and what it bundled goes with it.
    assert folders == {
        "",
        "node_modules/kept",
        "node_modules/kept/node_modules/a",
        "node_modules/kept/node_modules/a/node_modules/b",
        "node_modules/moved",
        "node_modules/moved/node_modules/c",
    }


def rolldown(where: str, version: str, types: str) -> dict[str, dict[str, Any]]:
    """rolldown in the node_modules/ of where, with the types that it asks for exactly
    and the binding of each system, which a system goes without unless it is its own."""
    systems = {"linux-x64-gnu": "linux", "win32-x64-msvc": "win32"}
    bindings = {f"@rolldown/binding-{system}": version for system in systems}
    return {
        f"{where}rolldown": {
            **package("rolldown", version, **{"@oxc-project/types": f"={types}"}),
            "optionalDependencies": bindings,
        },
        f"{where}@oxc-project/types": package("@oxc-project/types", types),
        **{
            f"{where}{name}": {**package(name, version), "optional": True, "os": [os]}
            for name, os in zip(bindings, systems.values(), strict=True)
        },
    }


def test_a_package_below_another_one_goes_with_it_when_the_refresh_moves_that_one() -> (
    None
):
    # vitest needs vite and rolldown 1.5.0, vite needs rolldown 1.4.0, which comes below
    # it with its types and its bindings. The refresh moved vite and left what is below
    # it as main has it, as in repo-blueprint#1418.
    vite = "node_modules/vite"
    old = {
        "": {"devDependencies": {"vitest": "^5"}},
        "node_modules/vitest": package("vitest", "5.1.2", vite="^8", rolldown="^1"),
        vite: package("vite", "8.4.2", rolldown="~1.4.0"),
        **rolldown("node_modules/", "1.5.0", "0.162.0"),
        **rolldown(f"{vite}/node_modules/", "1.4.0", "0.161.0"),
    }
    new = {**old, vite: package("vite", "8.4.3", rolldown="~1.4.0")}

    folders, young, _ = keep(old, new, WEEK, lambda name, version: LONG_AGO)

    # npm takes vite anew, and with it what it needs below it: left there without it,
    # npm took some of it and dropped the rest.
    assert young == set()
    assert folders == {
        "",
        "node_modules/vitest",
        *rolldown("node_modules/", "1.5.0", "0.162.0"),
    }


def test_a_young_version_below_another_package_keeps_the_packages_that_hold_it() -> (
    None
):
    old = {
        "": {"devDependencies": {"a": "^1"}},
        "node_modules/a": package("a", "1.0.0", b="^1", c="^1"),
        "node_modules/b": package("b", "1.0.0", c="^2"),
        "node_modules/b/node_modules/c": package("c", "2.0.1"),
        "node_modules/c": package("c", "1.0.0"),
    }
    new = {
        **old,
        "node_modules/b": package("b", "1.1.0", c="^2"),
        "node_modules/b/node_modules/c": package("c", "2.0.0"),
    }

    # c 2.0.1 is young and stays where it is, below b, which stays as main has it,
    # though the refresh moved it.
    folders, young, _ = keep(
        old, new, WEEK, lambda name, version: YOUNG if version == "2.0.1" else LONG_AGO
    )

    assert young == {"node_modules/b/node_modules/c"}
    assert folders == set(old)


# ------------------------------------------------------------------ the build


@needs_git
def test_npm_builds_the_refresh_again_from_what_it_keeps_of_main(
    tmp_path: Path,
) -> None:
    root = refreshed_by_renovate(tmp_path)
    npm = FakeNpm(REBUILT)

    found = rebuild(root, "package-lock.json", npm, NOW, released)

    # npm runs once on what the refresh keeps of main, and once more on what it wrote,
    # which it writes the same.
    [(folder, before, start), again] = npm.calls
    assert (folder, before) == (root, WEEK)
    assert again == (root, WEEK, REBUILT)
    assert start == {
        **MAIN,
        "packages": {
            key: MAIN["packages"][key]
            for key in ("", BIOME, PLAYWRIGHT, MINIMATCH, BALANCED)
        },
    }
    assert json.loads(found.content) == REBUILT
    assert (found.named, found.young, found.unanswered) == (
        3,
        ("playwright-core@1.66.1",),
        (),
    )
    # The checkout keeps Renovate's lock file until the command writes the new one.
    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(RENOVATE)


@needs_git
def test_npm_runs_again_on_what_it_wrote_until_it_writes_the_same(
    tmp_path: Path,
) -> None:
    root = refreshed_by_renovate(tmp_path)
    # npm leaves out on its first run what a package that it took from the lock file
    # needs, and places it on its next one.
    npm = FakeNpm(MAIN, then=(REBUILT,))

    found = rebuild(root, "package-lock.json", npm, NOW, released)

    assert [(folder, before) for folder, before, _ in npm.calls] == [(root, WEEK)] * 3
    assert [lock for _, _, lock in npm.calls][1:] == [MAIN, REBUILT]
    assert (found.failure, json.loads(found.content)) == ("", REBUILT)


@needs_git
def test_a_build_that_npm_never_writes_the_same_leaves_renovates_lock_file(
    tmp_path: Path,
) -> None:
    root = refreshed_by_renovate(tmp_path)
    npm = FakeNpm(MAIN, then=(REBUILT, RENOVATE, REBUILT))

    found = rebuild(root, "package-lock.json", npm, NOW, released)

    assert len(npm.calls) == 3
    assert (found.failure, found.content) == (
        "npm wrote another lock file on each of its 3 runs.",
        b"",
    )
    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(RENOVATE)


@needs_git
def test_a_lock_file_that_main_lacks_stays_as_renovate_wrote_it(tmp_path: Path) -> None:
    root = repository(tmp_path, {"package.json": dumped(MANIFEST)})
    (root / "package-lock.json").write_text(dumped(RENOVATE), encoding="utf-8")
    npm = FakeNpm(REBUILT)

    found = rebuild(root, "package-lock.json", npm, NOW, released)

    assert found.note == NO_LOCK
    assert npm.calls == []


@needs_git
@pytest.mark.parametrize(
    ("stderr", "failure"),
    [
        (
            "npm error notarget No matching version\n",
            "npm error notarget No matching version",
        ),
        ("", "out"),
    ],
    ids=["its error", "its output"],
)
def test_a_build_that_npm_refuses_leaves_renovates_lock_file(
    tmp_path: Path, stderr: str, failure: str
) -> None:
    root = refreshed_by_renovate(tmp_path)
    npm = FakeNpm(REBUILT, returncode=1, stderr=stderr)

    found = rebuild(root, "package-lock.json", npm, NOW, released)

    assert found.failure == failure
    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(RENOVATE)


@needs_git
def test_renovate_takes_a_refresh_that_main_already_had(tmp_path: Path) -> None:
    root = refreshed_by_renovate(tmp_path)
    found = rebuild(root, "package-lock.json", FakeNpm(MAIN), NOW, released)

    write(root, found)

    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(MAIN)
    # Renovate reads again only what git names as changed after its command: git
    # still names the file, whose index holds Renovate's refresh, so Renovate commits
    # what npm wrote, not its own.
    assert status(root) == "MM package-lock.json\n"


def test_npm_writes_only_the_lock_file_from_versions_before_the_cutoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        calls.append((command, options["cwd"], options["check"]))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)

    npm_before("/usr/bin/npm")(tmp_path, WEEK)

    assert calls == [
        (["/usr/bin/npm", *INSTALL, "--before=2026-12-14T00:00:00Z"], tmp_path, False)
    ]
    assert {"--package-lock-only", "--ignore-scripts"} <= set(INSTALL)


# ------------------------------------------------------------ with npm itself

# When a version came out: long ago; before the cutoff; after the cutoff of the day of
# the refresh, but more than a week before Renovate's refresh; and since the cutoff.
OLD = "2026-11-01T00:00:00.000Z"
FRESH = "2026-12-01T00:00:00.000Z"
BETWEEN = "2026-12-14T05:00:00.000Z"
SINCE = "2026-12-18T00:00:00.000Z"


def core(version: str, types: str) -> tuple[str, dict[str, Any]]:
    """core, which asks for its types exactly and for the binding of each system, which
    a system goes without unless it is its own, as rolldown does."""
    return OLD, {
        "dependencies": {"types": f"={types}"},
        "optionalDependencies": {"core-linux": version, "core-win32": version},
    }


# The registry of the test: when each version of a package came out, and what it says
# of itself. runner needs core 1.5.0 and mid, which needs core 1.4.0 below it, with its
# own types and bindings, as vite needs rolldown; tester needs exactly one helper, which
# needs walker, which needs estree, as vitest, @vitest/mocker, estree-walker and
# @types/estree do (repo-blueprint#1418).
PACKAGES: dict[str, dict[str, tuple[str, dict[str, Any]]]] = {
    "runner": {
        "1.0.0": (OLD, {"dependencies": {"mid": "^1", "core": "^1", "pick": "^2"}})
    },
    "mid": {
        "1.0.0": (OLD, {"dependencies": {"core": "~1.4.0"}}),
        "1.0.1": (BETWEEN, {"dependencies": {"core": "~1.4.0"}}),
    },
    "core": {"1.4.0": core("1.4.0", "0.1.0"), "1.5.0": core("1.5.0", "0.2.0")},
    "types": {"0.1.0": (OLD, {}), "0.2.0": (OLD, {})},
    "core-linux": {version: (OLD, {"os": ["linux"]}) for version in ("1.4.0", "1.5.0")},
    "core-win32": {version: (OLD, {"os": ["win32"]}) for version in ("1.4.0", "1.5.0")},
    "pick": {"2.0.0": (OLD, {}), "2.0.1": (SINCE, {})},
    "tester": {
        "1.0.0": (OLD, {"dependencies": {"helper": "1.0.0"}}),
        "1.0.1": (FRESH, {"dependencies": {"helper": "1.0.1"}}),
    },
    "helper": {
        version: (when, {"dependencies": {"walker": "^3"}})
        for version, when in (("1.0.0", OLD), ("1.0.1", FRESH))
    },
    "walker": {"3.0.0": (OLD, {"dependencies": {"estree": "^1"}})},
    "estree": {"1.0.0": (OLD, {}), "1.0.1": (FRESH, {})},
}
# The versions that came out after main took its lock file, with pick 2.0.1 by an
# update of its own.
LATER = {
    ("mid", "1.0.1"),
    ("tester", "1.0.1"),
    ("helper", "1.0.1"),
    ("estree", "1.0.1"),
}


def packument(name: str, versions: dict[str, tuple[str, dict[str, Any]]]) -> bytes:
    """What the registry says of a package: its versions, each with its tarball on the
    registry of npm, which npm doesn't fetch for the lock file, and when they came."""
    newest = max(versions, key=lambda version: tuple(map(int, version.split("."))))
    return json.dumps(
        {
            "name": name,
            "dist-tags": {"latest": newest},
            "versions": {
                version: {
                    "name": name,
                    "version": version,
                    **fields,
                    "dist": {"tarball": f"{REGISTRY}{name}/-/{name}-{version}.tgz"},
                }
                for version, (_, fields) in versions.items()
            },
            "time": {
                "created": OLD,
                "modified": max(when for when, _ in versions.values()),
                **{version: when for version, (when, _) in versions.items()},
            },
        }
    ).encode()


@pytest.fixture
def registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[set[tuple[str, str]]]:
    """The registry of PACKAGES on a port of this machine, without the versions that
    the test puts in the set; npm asks it alone, with a configuration and a cache of
    its own."""
    hidden: set[tuple[str, str]] = set()

    class Registry(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            name = urllib.parse.unquote(self.path.lstrip("/"))
            versions = {
                version: entry
                for version, entry in PACKAGES.get(name, {}).items()
                if (name, version) not in hidden
            }
            if not versions:
                self.send_error(404)
                return
            body = packument(name, versions)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            """Says nothing of each request."""

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for key in os.environ:
        if key.lower().startswith("npm_config_"):
            monkeypatch.delenv(key)
    settings = {
        "registry": f"http://127.0.0.1:{server.server_port}/",
        "cache": str(tmp_path / "cache"),
        "update_notifier": "false",
    }
    for scope in ("userconfig", "globalconfig"):
        (tmp_path / scope).write_text("", encoding="utf-8")
        settings[scope] = str(tmp_path / scope)
    for key, value in settings.items():
        monkeypatch.setenv(f"npm_config_{key}", value)
    yield hidden
    server.shutdown()
    server.server_close()


def versions_of(content: bytes | str) -> dict[str, str]:
    """The version in each folder of a lock file below node_modules/."""
    packages = json.loads(content)["packages"]
    return {folder: entry["version"] for folder, entry in packages.items() if folder}


@needs_git
@needs_npm
def test_npm_builds_a_lock_file_of_which_each_package_finds_what_it_needs(
    tmp_path: Path, registry: set[tuple[str, str]]
) -> None:
    assert NPM
    manifest = {"name": "project", "devDependencies": {"runner": "^1", "tester": "^1"}}
    first = tmp_path / "main"
    first.mkdir()
    (first / "package.json").write_text(dumped(manifest), encoding="utf-8")
    registry |= LATER
    subprocess.run([NPM, *INSTALL], cwd=first, check=True, capture_output=True)
    root = repository(
        tmp_path / "project",
        {
            "package.json": dumped(manifest),
            "package-lock.json": (first / "package-lock.json").read_text("utf-8"),
        },
    )
    main_has = versions_of((root / "package-lock.json").read_bytes())
    # Renovate's refresh: every range anew, from versions a week old.
    registry.clear()
    (root / "package-lock.json").unlink()
    refresh = [NPM, *INSTALL, "--before=2026-12-14T10:00:00.000Z"]
    subprocess.run(refresh, cwd=root, check=True, capture_output=True)
    renovate_has = versions_of((root / "package-lock.json").read_bytes())
    below = "node_modules/mid/node_modules/"
    assert {key: main_has[key] for key in ("node_modules/mid", f"{below}core")} == {
        "node_modules/mid": "1.0.0",
        f"{below}core": "1.4.0",
    }
    assert {key: renovate_has[key] for key in ("node_modules/mid", f"{below}core")} == {
        "node_modules/mid": "1.0.1",
        f"{below}core": "1.4.0",
    }

    found = rebuild(
        root,
        "package-lock.json",
        npm_before(NPM),
        NOW,
        lambda name, version: datetime.fromisoformat(PACKAGES[name][version][0]),
    )
    write(root, found)

    assert found.failure == ""
    assert found.young == ("pick@2.0.1",)
    listed = subprocess.run(
        [NPM, "ls", "--package-lock-only", "--all"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert listed.returncode == 0, listed.stdout + listed.stderr
    # mid stays at 1.0.0, a week old, with core 1.4.0 below it; tester, which
    # package.json names, as main has it; estree moves to a version a week old; pick
    # 2.0.1 of main, younger than the week, stays.
    assert versions_of(found.content) == {
        "node_modules/core": "1.5.0",
        "node_modules/core-linux": "1.5.0",
        "node_modules/core-win32": "1.5.0",
        "node_modules/estree": "1.0.1",
        "node_modules/helper": "1.0.0",
        "node_modules/mid": "1.0.0",
        f"{below}core": "1.4.0",
        f"{below}core-linux": "1.4.0",
        f"{below}core-win32": "1.4.0",
        f"{below}types": "0.1.0",
        "node_modules/pick": "2.0.1",
        "node_modules/runner": "1.0.0",
        "node_modules/tester": "1.0.0",
        "node_modules/types": "0.2.0",
        "node_modules/walker": "3.0.0",
    }


# ------------------------------------------------------------------ the command


@pytest.fixture
def on_npm(monkeypatch: pytest.MonkeyPatch) -> dict[str, datetime | Exception]:
    """The registry of npm for the command, without the network, on the day that the
    tests run: playwright-core 1.66.1 came out an hour ago, and the answers that the
    test puts in by package, long ago for the rest; an error is raised. Every program
    is installed."""
    answers: dict[str, datetime | Exception] = {
        "playwright-core": datetime.now(UTC) - timedelta(hours=1)
    }

    def npm_released(name: str, version: str, opener: object) -> datetime:
        answer = answers.get(name, LONG_AGO)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(lock_age, "npm_released", npm_released)
    monkeypatch.setattr(shutil, "which", lambda name, **options: f"/usr/bin/{name}")
    return answers


def with_npm(monkeypatch: pytest.MonkeyPatch, npm: FakeNpm) -> list[str]:
    """The fake npm for the command, and the paths of npm that it was asked for."""
    asked: list[str] = []

    def before(path: str) -> FakeNpm:
        asked.append(path)
        return npm

    monkeypatch.setattr(npm_refresh, "npm_before", before)
    return asked


@needs_git
@pytest.mark.usefixtures("on_npm")
def test_the_command_builds_the_refresh_of_npm_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    asked = with_npm(monkeypatch, FakeNpm(REBUILT))

    assert main(["locks", "--refresh"], root=root) == 0

    assert asked == ["/usr/bin/npm"]
    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(REBUILT)
    assert status(root) == "MM package-lock.json\n"
    assert capsys.readouterr().out == (
        "package-lock.json: built again from main, from versions at least a week "
        "old; it keeps the 3 package(s) that a package.json names as main has them, "
        "and playwright-core@1.66.1 of main, which is younger than a week or which "
        "the registry can't date.\n"
    )


@needs_git
@pytest.mark.usefixtures("on_npm")
def test_a_refresh_that_keeps_to_the_week_stays_as_renovate_wrote_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    with_npm(monkeypatch, FakeNpm(RENOVATE))

    assert main(["locks", "--refresh"], root=root) == 0

    # npm wrote what Renovate did: the file stays out of the index.
    assert status(root) == " M package-lock.json\n"
    assert capsys.readouterr().out.startswith("package-lock.json: built again from")


@needs_git
@pytest.mark.usefixtures("on_npm")
def test_a_refresh_with_nothing_young_names_no_version_of_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    monkeypatch.setattr(
        lock_age, "npm_released", lambda name, version, opener: LONG_AGO
    )
    with_npm(monkeypatch, FakeNpm(REBUILT))

    assert main(["locks", "--refresh"], root=root) == 0

    assert capsys.readouterr().out == (
        "package-lock.json: built again from main, from versions at least a week "
        "old; it keeps the 3 package(s) that a package.json names as main has them.\n"
    )


@needs_git
@pytest.mark.usefixtures("on_npm")
def test_a_refresh_that_npm_cant_build_again_stays_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    with_npm(monkeypatch, FakeNpm(None, returncode=1, stderr="npm error notarget\n"))

    assert main(["locks", "--refresh"], root=root) == 1

    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(RENOVATE)
    assert capsys.readouterr().out == (
        "package-lock.json: npm can't build it again from versions a week old:\n"
        "npm error notarget\n"
        "The refresh keeps these lock files as Renovate wrote them, and the check "
        "dependency-review holds its pull request while one of them takes back a "
        "version of main or brings one younger than a week.\n"
    )


@needs_git
@pytest.mark.usefixtures("on_npm")
def test_a_refresh_of_another_lock_file_of_npm_is_left_as_renovate_wrote_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository(
        tmp_path,
        {
            "package.json": dumped(MANIFEST),
            "package-lock.json": '{"lockfileVersion": 1}\n',
        },
    )
    (root / "package-lock.json").write_text(dumped(RENOVATE), encoding="utf-8")
    npm = FakeNpm(REBUILT)
    with_npm(monkeypatch, npm)

    assert main(["locks", "--refresh"], root=root) == 0

    assert npm.calls == []
    assert capsys.readouterr().out == (
        f"package-lock.json: left as Renovate refreshed it, for {NO_LOCK}.\n"
    )


@needs_git
def test_a_refresh_of_npm_without_npm_stays_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = refreshed_by_renovate(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda name, **options: None)

    assert main(["locks", "--refresh"], root=root) == 1

    assert "npm is not installed here" in capsys.readouterr().out
    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(RENOVATE)


@needs_git
def test_a_refresh_that_still_brings_a_version_passes_without_an_answer_of_npm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    on_npm: dict[str, datetime | Exception],
) -> None:
    root = refreshed_by_renovate(tmp_path)
    on_npm["minimatch"] = Unanswered("https://registry.npmjs.org/minimatch: 503")
    with_npm(monkeypatch, FakeNpm(REBUILT))

    assert main(["locks", "--refresh"], root=root) == 0

    assert capsys.readouterr().out.endswith(
        "The registry of npm gave no answer about minimatch@11.0.10, which stays as "
        "HEAD has it.\n"
    )


@needs_git
def test_a_refresh_that_npm_didnt_answer_about_fails_instead_of_an_empty_commit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    on_npm: dict[str, datetime | Exception],
) -> None:
    root = refreshed_by_renovate(tmp_path)
    on_npm["brace-expansion"] = Unanswered("https://registry.npmjs.org/b: 503")
    with_npm(monkeypatch, FakeNpm(MAIN))

    assert main(["locks", "--refresh"], root=root) == 1

    assert capsys.readouterr().out.endswith(
        "The registry of npm gave no answer about brace-expansion@5.1.2, so the "
        "refresh kept it as HEAD has it, and no lock file differs from HEAD any "
        "more. The refresh fails, so that Renovate reports it instead of an empty "
        "commit, and its next run tries again.\n"
    )


@needs_git
def test_a_refresh_of_pip_compile_and_npm_builds_each_of_its_lock_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository(
        tmp_path,
        {
            "package.json": dumped(MANIFEST),
            "package-lock.json": dumped(MAIN),
            "requirements.in": "alpha\n",
            "requirements.txt": "alpha==1.0\n",
        },
    )
    (root / "package-lock.json").write_text(dumped(RENOVATE), encoding="utf-8")
    (root / "requirements.txt").write_text("alpha==1.5\n", encoding="utf-8")
    monkeypatch.setattr(
        lock_age, "npm_released", lambda name, version, opener: LONG_AGO
    )
    monkeypatch.setattr(
        shutil, "which", lambda name, **options: None if name == "uv" else name
    )
    with_npm(monkeypatch, FakeNpm(REBUILT))

    # Without uv, the files of pip-compile keep the newest versions, and the command
    # fails; npm still builds its file again.
    assert main(["locks", "--refresh"], root=root) == 1

    out = capsys.readouterr().out
    assert out.startswith("uv is not installed here")
    assert "package-lock.json: built again from main" in out
    assert (root / "package-lock.json").read_text(encoding="utf-8") == dumped(REBUILT)
