"""Tests of blueprint/npm_refresh.py, which builds each package-lock.json of Renovate's
weekly refresh again from that of main, and of the part of npm of its command
blueprint.py locks --refresh."""

from __future__ import annotations

import json
import shutil
import subprocess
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
    """npm, which writes the lock file that a test gives it, and keeps the folder, the
    moment of --before= and the lock file that it found."""

    def __init__(
        self, result: dict[str, Any] | None, returncode: int = 0, stderr: str = ""
    ) -> None:
        self.result = result
        self.returncode = returncode
        self.stderr = stderr
        self.calls: list[tuple[Path, datetime, dict[str, Any]]] = []

    def __call__(
        self, folder: Path, before: datetime
    ) -> subprocess.CompletedProcess[str]:
        path = folder / "package-lock.json"
        self.calls.append(
            (folder, before, json.loads(path.read_text(encoding="utf-8")))
        )
        if self.result is not None:
            path.write_text(dumped(self.result), encoding="utf-8", newline="\n")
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


# ------------------------------------------------------------------ the build


@needs_git
def test_npm_builds_the_refresh_again_from_what_it_keeps_of_main(
    tmp_path: Path,
) -> None:
    root = refreshed_by_renovate(tmp_path)
    npm = FakeNpm(REBUILT)

    found = rebuild(root, "package-lock.json", npm, NOW, released)

    [(folder, before, start)] = npm.calls
    assert (folder, before) == (root, WEEK)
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
