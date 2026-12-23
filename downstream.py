#!/usr/bin/env python3
"""The update of every repository that takes the blueprint, tried before a release.

The Rollout brings each release to the repositories that take the blueprint within
minutes, where the blueprint bot runs `copier update`: a conflict, or a workflow that
the update breaks, showed there only after the release. tests/answers/ holds the
answers of each of these repositories, and

    python3 downstream.py [--head REF] [--base REF] [--drift-fails]
        clones each repository, read-only, and updates it as its blueprint bot does,
        without --trust, from the version that it has to REF of this checkout: HEAD
        by default, with the changes that aren't committed yet. It lists the files
        that the update changes, those that it leaves a conflict in and the lines of
        the repository that name a file that a release removed, and with
        --base the files whose update REF changes against BASE, such as the commit of
        main that a pull request merges into. An update that fails fails it, and so
        does every conflict that REF brings, in a page as in a workflow, a script or
        the configuration of a bot: the update pull request of that repository stops
        at it, since its scripts/check.sh fails on the markers and its blueprint bot
        turns auto-merge off. A conflict that BASE leaves already isn't REF's and
        fails nothing, and one of a pin that the repository moved as well resolves
        to the higher version, as the bot resolves it. It warns of answers in
        tests/answers/ that differ from those of the repository, and with
        --drift-fails, as in the weekly run, they fail it.
        With --output, as in the workflow, it writes the matrix of the jobs
        `downstream (NAME)` into that file: each repository whose update REF
        changes against BASE, or every one without a base. When REF changes no
        file of GETS against BASE, nothing that a repository gets, it updates none
        and passes at once.
    python3 downstream.py --only NAME --work DIR [--head REF] [--base REF]
        updates only the repository of tests/answers/NAME.yml and keeps in DIR its
        clone updated to REF and the tree to compare it with: the update to BASE, or
        without a base the repository as it is.
    python3 downstream.py --checks NAME --work DIR [--prepare COMMAND]
        runs the repository's own `bash scripts/check.sh` on the trees that --only
        kept, after COMMAND, which installs its tools. When they fail, it makes the
        fixes of the fix bot, `python3 .github/blueprint.py fix run`, takes back each
        one that the bot leaves to a person on the update pull request, and runs them
        again; when they still fail, it runs them on the tree to compare with. It
        fails when only the update fails them, or fails a step that the other tree
        passes, and names the repository, the step and what failed; when both fail
        it only warns, since the failure is the repository's.
    python3 downstream.py --answers
        writes tests/answers/ anew from the answers of each repository on GitHub, and
        the file of a new canary of .github/fleet.toml.

The Downstream workflow runs it in each pull request, where its check `downstream
gate` holds the merge until the update of every repository passes, and every week,
when answers that differ fail the run and the run keeps those of --answers for the
fix bot.
https://github.com/Dennis-Otto/repo-blueprint
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jinja2
import yaml
from jinja2.sandbox import SandboxedEnvironment

import reference
from blueprint.coach import PREFIX as COACH_PREFIX
from blueprint.fixes import allowed, runs_with_rights, written_by
from blueprint.migrate import MOVABLE, moved_lines
from blueprint.update import BRANCH, MARKERS, leave_deleted, resolve_pins

ROOT = Path(__file__).resolve().parent
ANSWERS = Path("tests/answers")
ANSWERS_FILE = ".copier-answers.yml"
# Copier's own answers: the version of the blueprint that a repository has, and where
# the blueprint comes from, which every repository has of its own.
OWN = ("_commit", "_src_path")
SOURCE = "https://github.com/{repository}.git"
RAW = "https://raw.githubusercontent.com/{repository}/HEAD/" + ANSWERS_FILE
HEADER = """\
# The answers of https://github.com/{repository},
# as its .copier-answers.yml has them, without _commit and _src_path. The Variants
# workflow makes a repository with them and updates one from the latest release,
# and the Downstream workflow warns when they differ from those of the repository:
# change them with the repository.
"""
# Each clone and download tries three times, 10 and 20 seconds apart, as the
# workflows do.
TRIES = 3
AGENT = "downstream.py of https://github.com/Dennis-Otto/repo-blueprint"
# The commit that points a clone at this checkout, which nobody pushes.
COMMITTER = (
    "-c",
    "user.name=Downstream",
    "-c",
    "user.email=downstream@users.noreply.github.com",
    "-c",
    "commit.gpgsign=false",
)

# What a repository gets from the blueprint, or what the update of one runs with, as
# globs of GitHub's path filters: the questions and the template, what the template
# takes in from the blueprint, the answers of tests/answers/ and this script. The check
# downstream gate, which the rules of main require, needs a run of every pull request,
# so the workflow has no path filter: a pull request that changes none of these files
# updates no repository, and the run ends before it clones one (decision 1410). A test
# keeps every file that the template takes in here.
GETS = (
    "copier.yml",
    "template/**",
    "includes/**",
    "stacks/**",
    "blueprint.py",
    "blueprint/**",
    ".github/**",
    ".devcontainer/**",
    ".githooks/**",
    "scripts/**",
    "LICENSES/**",
    "lychee.toml",
    ".vale.ini",
    # The Ruff of the blueprint, which every repository gets in
    # .github/ruff-requirements.txt.
    "requirements-dev.txt",
    # The pictures of the page of the automation, which every repository gets.
    "docs/images/diagrams/how-a-repository-looks-after-itself*.svg",
    "docs/images/diagrams/from-a-change-to-a-release*.svg",
    "downstream.py",
    "tests/answers/**",
)
NOTHING = (
    "The commit changes nothing that a repository gets from the blueprint, so no "
    "update of a repository changes either, and no repository is updated."
)
TITLE = "## The update of each repository that takes the blueprint"
# The files that every job `downstream (NAME)` runs with beside the update of its
# repository, which no update shows: a pull request that changes one runs every job.
EVERY_LEG = {
    ".github/workflows/downstream.yml": "the steps of every job",
    "downstream.py": "the update and the checks of every job",
    "stacks/copier/requirements.txt": "the Copier of every job",
}
EVERY_RUN = "a run without a pull request runs every job"
SAME = "not needed, since the commit changes neither its update nor its answers"
CHECKS = "scripts/check.sh"
# What the fix bot runs on the update pull request of a repository after its checks
# failed, in every ci-*.yml of the blueprint.
FIX = "python3 .github/blueprint.py fix run"
# The step of a run of the checks whose tools failed to install, before check.sh.
TOOLS = "The tools of the repository"
# The commit of the update in a kept clone, as the blueprint bot makes it.
UPDATE_MESSAGE = "chore: update the blueprint"
# Up to this many of the findings of a step name what failed.
SHOWN = 10
# The line with which scripts/check.sh starts each of its steps.
STEP = re.compile(r"^== (.+?)\s*$", re.MULTILINE)

Fetch = Callable[[str], str]
Sleep = Callable[[float], None]


class Failed(Exception):
    """What went wrong with one repository."""


class Private(Failed):
    """A repository that can't be cloned without credentials, such as a private one."""


# What git says when a clone without credentials asks for them: GitHub asks for a
# private repository as for one that doesn't exist.
CREDENTIALS = (
    "could not read Username",
    "terminal prompts disabled",
    "Authentication failed",
)


@dataclass
class Update:
    """The update of one repository to REF."""

    repository: str
    answers: Path
    version: str = ""
    # The status of each file that the update changes, as git diff names it: A, M or D.
    changed: list[tuple[str, str]] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    # With a base: the files whose update REF changes, and the conflicts of BASE.
    touched: list[str] | None = None
    before: list[str] = field(default_factory=list)
    drift: list[str] = field(default_factory=list)
    # The lines that name a file that a release removed, as migrate names them.
    moved: list[str] = field(default_factory=list)
    # The conflicts of pins that the update resolves to the higher version, as the
    # blueprint bot resolves them.
    pins: list[str] = field(default_factory=list)
    error: str = ""
    # Why the run leaves the repository out, such as a private one: a notice.
    left_out: str = ""
    # The stack of its answers, which decides the tools of its job downstream (NAME),
    # and why that job runs its checks, or nothing when it needn't.
    stack: str = ""
    checks: str = ""

    @property
    def name(self) -> str:
        """The name of its file of tests/answers/, and of its job downstream (NAME)."""
        return self.answers.stem

    def ours(self, path: str) -> bool:
        """Whether REF brings the conflict in path: every conflict without a base."""
        return self.touched is None or path in self.touched

    @property
    def breaking(self) -> list[str]:
        """The conflicts that REF brings, in any file: each one stops the update pull
        request of the repository, a page as much as a workflow, since its
        scripts/check.sh fails on the markers and its blueprint bot turns auto-merge
        off for every conflict."""
        return [path for path in self.conflicts if self.ours(path)]


def environment() -> dict[str, str]:
    """Git and Copier as the blueprint bot runs them: without the maintenance that Git
    starts in the background after a commit, which Copier's update collides with."""
    return {
        **os.environ,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "maintenance.auto",
        "GIT_CONFIG_VALUE_0": "false",
        # A clone that needs credentials fails at once instead of asking for them.
        "GIT_TERMINAL_PROMPT": "0",
    }


def run(folder: Path, *command: str) -> str:
    """The output of a command in folder, or its last line of errors as a failure."""
    result = subprocess.run(
        command,
        cwd=folder,
        env=environment(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        lines = (result.stderr or result.stdout).strip().splitlines()
        raise Failed(lines[-1] if lines else f"exit code {result.returncode}")
    return result.stdout


def git(folder: Path, *arguments: str) -> str:
    return run(folder, "git", *arguments)


def mapping(text: str, where: str) -> dict[str, Any]:
    try:
        answers = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise Failed(f"{where} can't be read as YAML") from error
    if not isinstance(answers, dict):
        raise Failed(f"{where} holds no answers")
    return answers


def read(path: Path) -> dict[str, Any]:
    return mapping(path.read_text(encoding="utf-8"), path.as_posix())


def repository_of(answers: Mapping[str, Any]) -> str:
    return f"{answers['owner']}/{answers['project_slug']}"


def text_of(repository: str, answers: Mapping[str, Any]) -> str:
    """A file of tests/answers/: the answers of a repository but Copier's own."""
    kept = {key: value for key, value in answers.items() if key not in OWN}
    text: str = yaml.safe_dump(kept, sort_keys=True, allow_unicode=True, width=80)
    return HEADER.format(repository=repository) + text


def questions(root: Path, answers: Mapping[str, Any]) -> set[str]:
    """The questions that the template here asks a repository with these answers,
    without Copier's settings: each whose `when` holds, as Copier stores no answer of
    another. So an answer of its former kind of project, such as publish_package of a
    Node package that became a Chrome extension, is no new question to it.

    Each `when` sees what it sees in Copier: the questions in their order, with the
    default of each that has no answer, as the derived values such as `stack` never do,
    and the filters of Copier."""
    return rendered(root, answers)[0]


def stack_of(root: Path, answers: Mapping[str, Any]) -> str:
    """The stack that copier.yml derives from these answers, such as php for a
    Nextcloud app, or generic where it derives none."""
    return str(rendered(root, answers)[1].get("stack") or "generic")


def rendered(root: Path, answers: Mapping[str, Any]) -> tuple[set[str], dict[str, Any]]:
    """The questions that copier.yml asks with these answers, and every answer and
    derived value as Copier renders it."""
    template = read(root / "copier.yml")
    jinja = SandboxedEnvironment(
        loader=jinja2.FileSystemLoader(root),
        extensions=[
            "jinja2_ansible_filters.AnsibleCoreFiltersExtension",
            *template.get("_jinja_extensions", []),
        ],
        **template.get("_envops", {}),
    )
    known = dict(answers)
    asked: set[str] = set()

    def text(source: str) -> str:
        return jinja.from_string(source).render(**known)

    try:
        for key, spec in template.items():
            if key.startswith("_"):
                continue
            details = spec if isinstance(spec, dict) else {"default": spec}
            default = details.get("default")
            if key not in known:
                known[key] = default
                if isinstance(default, str):
                    known[key] = text(default)
                    if details.get("type") not in (None, "str"):
                        known[key] = yaml.safe_load(known[key])
            when = details.get("when", True)
            if isinstance(when, str):
                when = yaml.safe_load(text(when))
            if when:
                asked.add(key)
    except (jinja2.TemplateError, yaml.YAMLError) as error:
        raise Failed(f"copier.yml can't be rendered: {error}") from error
    return asked, known


def new(
    ours: Mapping[str, Any], theirs: Mapping[str, Any], asked: set[str]
) -> set[str]:
    """The questions that tests/answers/ answers already and the repository not yet,
    because its version of the blueprint predates them."""
    return {key for key in ours.keys() - theirs.keys() if key in asked}


def drift(
    ours: Mapping[str, Any], theirs: Mapping[str, Any], asked: set[str]
) -> list[str]:
    """The answers that differ, but Copier's own and the new questions."""
    keys = (ours.keys() | theirs.keys()) - set(OWN) - new(ours, theirs, asked)
    return sorted(key for key in keys if ours.get(key) != theirs.get(key))


def clone(source: str, folder: Path, sleep: Sleep) -> None:
    attempt = 1
    while True:
        try:
            git(folder.parent, "clone", "--quiet", "--depth", "1", source, folder.name)
            return
        except Failed as error:
            if any(text in str(error) for text in CREDENTIALS):
                raise Private(
                    f"can't be cloned from {source} without credentials"
                ) from error
            if attempt == TRIES:
                raise Failed(f"could not be cloned from {source}: {error}") from error
            shutil.rmtree(folder, ignore_errors=True)
            sleep(attempt * 10)
            attempt += 1


def point(folder: Path, template: Path) -> str:
    """Point the clone at the template here, as its only commit of its own, and give
    the text of its answers as the repository has them."""
    path = folder / ANSWERS_FILE
    if not path.is_file():
        raise Failed(f"has no {ANSWERS_FILE}")
    text = path.read_text(encoding="utf-8")
    pointed, found = re.subn(
        r"^_src_path: .*$",
        f"_src_path: {json.dumps(template.as_posix())}",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if not found:
        raise Failed(f"{ANSWERS_FILE} names no _src_path")
    path.write_text(pointed, encoding="utf-8", newline="\n")
    git(folder, *COMMITTER, "commit", "--quiet", "--all", "--message", "Downstream")
    return text


def render(folder: Path, version: str, rendered: Path) -> None:
    """Render the version that the clone has, with its answers, into the folder
    rendered, by which the update tells a file that the repository deleted."""
    shutil.copyfile(folder / ANSWERS_FILE, rendered / ANSWERS_FILE)
    try:
        run(
            rendered,
            sys.executable,
            "-m",
            "copier",
            "recopy",
            "--quiet",
            "--defaults",
            "--overwrite",
            "--vcs-ref",
            version,
        )
    except Failed as error:
        raise Failed(f"could not be rendered at {version}: {error}") from error


def update(
    folder: Path, ref: str, rendered: Path
) -> tuple[dict[str, bytes], list[str]]:
    """Update the clone to ref as the blueprint bot does, without the files that the
    repository deleted since the version that it has, whose rendering is in rendered,
    and with each conflict of a pin resolved to the higher version, and give its files
    and those pins."""
    try:
        run(
            folder,
            sys.executable,
            "-m",
            "copier",
            "update",
            "--quiet",
            "--defaults",
            "--conflict",
            "inline",
            "--vcs-ref",
            ref,
        )
    except Failed as error:
        raise Failed(f"could not be updated to {short(ref)}: {error}") from error
    git(folder, "add", "--all")
    leave_deleted(folder, rendered)
    pins = [pin.describe() for pin in resolve_pins(folder)]
    files = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.relative_to(folder).parts[0] != ".git" and path.is_file()
    }
    return files, pins


def comparable(name: str, data: bytes | None) -> bytes | None:
    """The file as REF and BASE can differ in it: in the answers, but the version."""
    if name == ANSWERS_FILE and data is not None:
        return re.sub(rb"^_commit: .*\n", b"", data, flags=re.MULTILINE)
    return data


def conflicted(files: Mapping[str, bytes]) -> list[str]:
    return sorted(name for name, data in files.items() if MARKERS.search(data))


def changes(folder: Path) -> list[tuple[str, str]]:
    fields = git(folder, "diff", "--cached", "--name-status", "--no-renames", "-z")
    parts = fields.split("\0")[:-1]
    return list(zip(parts[::2], parts[1::2], strict=True))


def try_one(
    answers: Path,
    template: Path,
    head: str,
    base: str | None,
    source: str,
    work: Path,
    sleep: Sleep,
    keep: bool = False,
) -> Update:
    """Update one repository to head, and to base as well when it is given. With keep,
    the folder NAME-base keeps the tree to compare the checks with, also without a
    base: the repository as it is."""
    ours = read(answers)
    result = Update(repository_of(ours), answers.relative_to(template))
    folder = work / answers.stem
    other = work / f"{answers.stem}-base"
    try:
        result.stack = stack_of(template, ours)
        clone(source.format(repository=result.repository), folder, sleep)
        theirs = mapping(point(folder, template), ANSWERS_FILE)
        result.version = str(theirs.get("_commit", ""))
        result.drift = drift(ours, theirs, questions(template, theirs))
        before: dict[str, bytes] = {}
        if base is not None or keep:
            shutil.copytree(folder, other, symlinks=True)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            rendered = Path(temporary).resolve()
            render(folder, result.version, rendered)
            if base is not None:
                before, _ = update(other, base, rendered)
            after, result.pins = update(folder, head, rendered)
        result.changed = changes(folder)
        result.conflicts = conflicted(after)
        # The lines that still name a file of MOVED show before the release.
        result.moved = [item.describe() for item in moved_lines(folder)]
        if base is not None:
            result.before = conflicted(before)
            result.touched = sorted(
                name
                for name in before.keys() | after.keys()
                if comparable(name, before.get(name))
                != comparable(name, after.get(name))
            )
    except Private as error:
        result.left_out = str(error)
    except Failed as error:
        result.error = str(error)
    return result


def commits(root: Path, head: str, base: str | None) -> tuple[str, str | None]:
    """head and base as commits of this checkout. Copier clones the checkout, whose
    remote branches the clone lacks: origin/main would be its local main there. HEAD
    stays HEAD, which brings the changes that aren't committed yet."""

    def resolved(ref: str) -> str:
        try:
            return git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        except Failed as error:
            raise Failed(f"{ref} is no commit of {root.as_posix()}") from error

    return (
        head if head == "HEAD" else resolved(head).strip(),
        None if base is None else resolved(base).strip(),
    )


def short(ref: str) -> str:
    return ref[:7] if re.fullmatch(r"[0-9a-f]{40}", ref) else ref


def code(path: str) -> str:
    return f"`{path}`"


def findings(update: Update, drift_fails: bool = False) -> list[str]:
    """The warnings and errors of an update, as GitHub shows them; answers that
    differ from those of the repository are an error with drift_fails."""
    name = update.repository
    lines = []
    if update.drift:
        level = "error" if drift_fails else "warning"
        differ = "differs" if len(update.drift) == 1 else "differ"
        lines.append(
            f"::{level} file={update.answers.as_posix()},title=The answers of {name}::"
            f"{', '.join(update.drift)} {differ} from the answers of {name}; "
            "python3 downstream.py --answers writes them anew."
        )
    if update.error:
        lines.append(f"::error title=The update of {name}::{name} {update.error}")
    if update.left_out:
        lines.append(f"::notice title=The update of {name}::{name} {update.left_out}.")
    lines += [
        f"::warning title=A removed file in {name}::{name}: {line}"
        for line in update.moved
    ]
    lines += [
        f"::error title=A conflict in {name}::The update leaves a conflict in {path} "
        f"of {name}: its update pull request will wait until someone resolves the "
        f"markers in {path} on {BRANCH}."
        for path in update.breaking
    ]
    return lines


def details(update: Update) -> list[str]:
    """What the update does in one repository, folded away below its name."""
    lines = [f"<details><summary><b>{update.repository}</b></summary>", ""]
    if update.touched is not None:
        lines += ["The files whose update this commit changes:", ""]
        lines += [f"- {code(path)}" for path in update.touched] or ["- none"]
        lines.append("")
    if update.conflicts:
        lines += ["The files that the update leaves a conflict in:", ""]
        for path in update.conflicts:
            note = "" if update.ours(path) else ", as the base leaves it already"
            lines.append(f"- {code(path)}{note}")
        lines.append("")
    if update.pins:
        lines += [
            "The pins that the update keeps at the higher version, as the blueprint "
            "bot does, since the repository moved them as well:",
            "",
        ]
        lines += [f"- {pin}" for pin in update.pins]
        lines.append("")
    if update.moved:
        lines += [
            "The lines that name a file that a release removed, which `migrate` "
            "finds in the update:",
            "",
        ]
        lines += [f"- {line}" for line in update.moved]
        lines.append("")
    lines += ["The files that the update changes:", ""]
    lines += [f"- {code(path)} ({status})" for status, path in update.changed]
    lines += ["", "</details>", ""]
    return lines


def summary(
    updates: Sequence[Update], head: str, base: str | None, checks: bool = True
) -> str:
    """The table of the updates; with checks, also where the checks of each
    repository run, in its job downstream (NAME), or that they needn't."""
    against = f", and against {short(base)}" if base is not None else ""
    lines = [
        TITLE,
        "",
        "Each repository of `tests/answers/`, cloned and updated as its blueprint bot "
        f"does, from the version that it has to {short(head)}{against}. A conflict "
        "that the update leaves needs a change of the template that keeps what the "
        "repository changed, or a change of the repository first, since the check "
        "`downstream gate` holds the pull request until each update passes.",
        "",
    ]
    columns = ["Repository", "Has", "Files of the update", "Conflicts"]
    if base is not None:
        columns.insert(3, "Files of this commit")
    if checks:
        columns.append("Checks")
    lines += [
        f"| {' | '.join(columns)} |",
        "| --- | --- | ---: |"
        + (" ---: |" if base is not None else "")
        + " --- |"
        + (" --- |" if checks else ""),
    ]
    for update in updates:
        link = f"[{update.repository}](https://github.com/{update.repository})"
        if update.error:
            lines.append(f"| {link} | {update.version or '?'} | {update.error} |")
            continue
        if update.left_out:
            lines.append(f"| {link} | ? | left out: it {update.left_out} |")
            continue
        conflicts = ", ".join(
            code(path) if update.ours(path) else f"{code(path)} (base)"
            for path in update.conflicts
        )
        cells = [link, update.version, str(len(update.changed)), conflicts or "none"]
        if update.touched is not None:
            cells.insert(3, str(len(update.touched)))
        if checks:
            cells.append(
                code(f"downstream ({update.name})") if update.checks else "not needed"
            )
        lines.append(f"| {' | '.join(cells)} |")
    lines.append("")
    if checks:
        lines += [
            f"The job `downstream (<name>)` of a repository runs its own `{CHECKS}` on "
            "its update and fails when only the update fails them. Whether it runs:",
            "",
        ]
        lines += [
            f"- {update.repository}: {update.checks or SAME}."
            for update in updates
            if not (update.error or update.left_out)
        ]
        lines.append("")
    for update in updates:
        if not (update.error or update.left_out):
            lines += details(update)
    drifted = [update for update in updates if update.drift]
    if drifted:
        lines += [
            "The answers of `tests/answers/` differ from those of a repository, so the "
            "Variants try other answers than its own. `python3 downstream.py "
            "--answers` writes them anew:",
            "",
        ]
        lines += [
            f"- {code(update.answers.as_posix())}: {', '.join(update.drift)}"
            for update in drifted
        ]
        lines.append("")
    return "\n".join(lines)


def show_conflicts(update: Update, folder: Path) -> None:
    """The conflicts that REF brings, in the log."""
    for path in update.conflicts:
        if update.ours(path):
            print(f"::group::{update.repository}: {path}")
            print(git(folder, "diff", "--cached", "--", path), end="")
            print("::endgroup::")


def try_all(
    root: Path,
    head: str,
    base: str | None,
    source: str,
    work: Path,
    sleep: Sleep,
) -> list[Update]:
    updates = []
    for answers in sorted((root / ANSWERS).glob("*.yml")):
        print(f"{answers.stem}: the update to {short(head)}", flush=True)
        update = try_one(answers, root, head, base, source, work, sleep)
        if not (update.error or update.left_out):
            show_conflicts(update, work / answers.stem)
        updates.append(update)
    return updates


def listing(names: Sequence[str]) -> str:
    """Up to three names, and how many more: a change of many files fills no page."""
    shown = ", ".join(code(name) for name in names[:3])
    more = len(names) - 3
    return f"{shown} and {more} more" if more > 0 else shown


def changed_files(root: Path, head: str, base: str | None) -> set[str] | None:
    """The files of this checkout that head changes against base, with the changes
    that aren't committed yet for HEAD; None without a base."""
    if base is None:
        return None
    if head != "HEAD":
        names = git(root, "diff", "--name-only", "--no-renames", "-z", base, head)
    else:
        names = git(root, "diff", "--name-only", "--no-renames", "-z", base)
        names += git(root, "ls-files", "-z", "--others", "--exclude-standard")
    return set(names.split("\0")[:-1])


def gets(changed: set[str] | None) -> bool:
    """Whether the commit changes what a repository gets from the blueprint: every run
    without a base does, as the repositories and their tools move on their own."""
    return changed is None or any(
        written_by(glob, path) for glob in GETS for path in changed
    )


def plan(updates: Sequence[Update], changed: set[str] | None) -> None:
    """Whether the job downstream (NAME) of each repository runs its checks, and why:
    every one without a base, as the tools and the repositories move on their own;
    with a base each one whose update or answers the commit changes, and every one
    when it changes a file that each job runs with, which no update shows."""
    every = EVERY_RUN if changed is None else ""
    for name, what in EVERY_LEG.items():
        if not every and changed is not None and name in changed:
            every = f"`{name}` changes, {what}"
    for update in updates:
        if update.error or update.left_out:
            continue
        if every:
            update.checks = every
        elif changed is not None and update.answers.as_posix() in changed:
            update.checks = f"`{update.answers.as_posix()}` changes"
        elif update.touched:
            update.checks = f"its update changes in {listing(update.touched)}"


def outputs(updates: Sequence[Update]) -> str:
    """The outputs of the step: the matrix of the jobs downstream (NAME), and whether
    it has one, since GitHub stops at a matrix without a job."""
    include = [
        {"name": update.name, "stack": update.stack}
        for update in updates
        if update.checks
    ]
    matrix = json.dumps({"include": include}, separators=(",", ":"))
    return f"matrix={matrix}\nrun={'true' if include else 'false'}\n"


@dataclass
class Outcome:
    """How the checks of one tree of a repository ended."""

    passed: bool
    # The steps of scripts/check.sh that it started, in their order: every one but
    # the last passed.
    steps: list[str]
    output: str
    # Whether they passed or failed only after the fixes of the fix bot.
    fixed: bool = False
    # The fixes that the fix bot leaves to a person on the update pull request, each
    # path with the reason, which these checks ran without.
    left: list[str] = field(default_factory=list)

    @property
    def step(self) -> str:
        return self.steps[-1] if self.steps else CHECKS

    def found(self) -> list[str]:
        """What failed in the step that failed: the errors that the checks annotate,
        as the files of a pull request show them, else the tests that pytest names,
        else the checks that say FAIL, else its last lines before the PR coach's."""
        output = self.failing()
        errors = []
        for match in re.finditer(
            r"^::error(?: (?P<properties>[^:]*))?::(?P<message>.*?)\r?$",
            output,
            re.MULTILINE,
        ):
            properties = dict(
                part.split("=", 1)
                for part in (match["properties"] or "").split(",")
                if "=" in part
            )
            where = unescape(properties.get("file") or properties.get("title") or "")
            message = unescape(match["message"])
            errors.append(f"{where}: {message}" if where else message)
        if not errors:
            errors = re.findall(r"^FAILED (.+?)\r?$", output, re.MULTILINE)
        if not errors:
            # A check of the scripts such as `FAIL: demo.yml: …`, or Jest's `FAIL  path`.
            errors = re.findall(r"^FAIL:?\s+(.+?)\r?$", output, re.MULTILINE)
        if not errors:
            # scripts/check.sh ends a failure with the block of the PR coach, which
            # explains the step but doesn't say what failed in it.
            lines = output.splitlines()
            coach = next(
                (n for n, line in enumerate(lines) if line.startswith(COACH_PREFIX)),
                len(lines),
            )
            errors = [
                line.strip()
                for line in lines[:coach]
                if line.strip() and not line.startswith(("== ", "::"))
            ][-3:]
        return list(dict.fromkeys(errors))[:SHOWN]

    def failing(self) -> str:
        """The output of the last step that scripts/check.sh started, from its line
        `== NAME` on, which is the one that failed: a line of a step that passed is
        never what failed."""
        starts = [match.start() for match in STEP.finditer(self.output)]
        return self.output[starts[-1] :] if starts else self.output


def unescape(text: str) -> str:
    """A property or the message of a command of GitHub's as text on one line."""
    for escaped, plain in (
        ("%0D", ""),
        ("%0A", " "),
        ("%3A", ":"),
        ("%2C", ","),
        ("%25", "%"),
    ):
        text = text.replace(escaped, plain)
    return text.strip()


def stream(
    folder: Path, command: Sequence[str], env: Mapping[str, str], title: str
) -> tuple[int, str]:
    """Run a command of the repository with its output in a group of the log as it
    comes, in which no line is a command of GitHub's: an annotation of the repository
    would point at a file of the blueprint. Give its exit code and its output."""
    token = f"downstream-{secrets.token_hex(8)}"
    print(f"::group::{title}\n::stop-commands::{token}", flush=True)
    lines = []
    with subprocess.Popen(
        command,
        cwd=folder,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    ) as process:
        assert process.stdout is not None
        for line in process.stdout:
            print(line, end="", flush=True)
            lines.append(line)
    print(f"\n::{token}::\n::endgroup::", flush=True)
    return process.returncode, "".join(lines)


def snapshot(folder: Path) -> str:
    """The tree of every file of the clone, but those that it ignores."""
    git(folder, "add", "--all")
    return git(folder, "write-tree").strip()


def check(
    folder: Path,
    what: str,
    commands: Commands,
    env: Mapping[str, str],
    fix_base: str = "",
    update: bool = False,
) -> Outcome:
    """The checks of one tree: its tools, scripts/check.sh, and when it fails, the
    fixes of the fix bot and scripts/check.sh once more, if they changed a file. The
    fixes of an update run against fix_base, the commit of the repository that it is
    on, as the fix step of the CI sets FIX_BASE to the main of a pull request. On the
    update, only the fixes that the fix bot commits onto its pull request count."""
    if commands.prepare:
        status, output = stream(
            folder, [commands.bash, "-c", commands.prepare], env, f"{what}: its tools"
        )
        if status:
            return Outcome(False, [TOOLS], output)
    status, output = stream(folder, [commands.bash, CHECKS], env, f"{what}: {CHECKS}")
    if not status:
        return Outcome(True, steps_of(output), output)
    before = snapshot(folder)
    # A fix that fails leaves the failure of the checks as it is.
    fixing = {**env, "FIX_BASE": fix_base} if fix_base else env
    stream(folder, [commands.bash, "-c", commands.fix], fixing, f"{what}: the fixes")
    left = take_back(folder, before) if update else []
    if snapshot(folder) == before:
        return Outcome(False, steps_of(output), output, left=left)
    status, output = stream(
        folder, [commands.bash, CHECKS], env, f"{what}: {CHECKS} after the fixes"
    )
    return Outcome(not status, steps_of(output), output, fixed=True, left=left)


def left_by_the_bot(path: str, kept: bool) -> str:
    """Why the fix bot leaves the fix of a file to a person on the update pull request
    of a repository, or nothing when it commits it: it changes only files that the
    commit has and keeps, outside .git and the workflows, and on an update, which
    merges unread, none that decides what a workflow runs or runs with its rights but
    the files of MOVABLE, which a migration moves (blueprint/fixes.py, decision 0142)."""
    if not kept:
        return "the fix bot changes files, it adds or deletes none"
    if not allowed(path):
        return "a path that the fix bot never writes"
    if runs_with_rights(path) and path not in MOVABLE:
        return (
            "decides what a workflow runs, and the update merges unread, so the fix "
            "bot leaves its fix to a person"
        )
    return ""


def take_back(folder: Path, before: str) -> list[str]:
    """Take back the fixes since the tree before that the fix bot wouldn't commit onto
    the update pull request, and name each file with the reason: checks that pass
    only with them would pass here and stay red there."""
    git(folder, "add", "--all")
    fields = git(
        folder, "diff-index", "--cached", "--name-only", "--no-renames", "-z", before
    )
    committed = set(
        git(folder, "ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0")[:-1]
    )
    known = set(
        git(folder, "ls-tree", "-r", "-z", "--name-only", before).split("\0")[:-1]
    )
    left = []
    for path in fields.split("\0")[:-1]:
        kept = path in committed and (folder / path).is_file()
        reason = left_by_the_bot(path, kept)
        if not reason:
            continue
        if path in known:
            git(folder, "checkout", before, "--", path)
        else:
            git(folder, "rm", "--quiet", "--force", "--", path)
        left.append(f"{path}: {reason}")
    return left


def steps_of(output: str) -> list[str]:
    """The steps that scripts/check.sh started, by the line `== NAME` of each."""
    return [match[1] for match in STEP.finditer(output)]


@dataclass(frozen=True)
class Commands:
    """How the checks of a repository run: the bash, what installs its tools in a
    tree, and what fixes what they found, as the fix bot does."""

    bash: str
    prepare: str = ""
    fix: str = FIX


def as_pull_request(folder: Path) -> str:
    """Make the update of a kept clone what its update pull request has: the answers
    name the blueprint as the repository has it, and the update is one commit on the
    repository as it is. Give that commit of the repository."""
    original = git(folder, "rev-parse", "HEAD^").strip()
    # point() made sure that the answers of the repository name it.
    source = next(
        line
        for line in git(folder, "show", f"{original}:{ANSWERS_FILE}").splitlines()
        if line.startswith("_src_path: ")
    )
    path = folder / ANSWERS_FILE
    text = re.sub(
        r"^_src_path: .*$",
        lambda _: source,
        path.read_text(encoding="utf-8"),
        count=1,
        flags=re.MULTILINE,
    )
    path.write_text(text, encoding="utf-8", newline="\n")
    git(folder, "reset", "--quiet", "--soft", original)
    git(folder, "add", "--all")
    # An update that brings nothing, as to a base of the version that it has, is
    # still the tree to check.
    git(
        folder,
        *COMMITTER,
        "commit",
        "--quiet",
        "--allow-empty",
        "--message",
        UPDATE_MESSAGE,
    )
    return original


# What a run of the blueprint says of its own event, which the checks of a repository
# would take for theirs, such as the number of a pull request of the blueprint.
EVENT = (
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "FIX_BASE",
    "GITHUB_EVENT_NAME",
    "GITHUB_EVENT_PATH",
    "GITHUB_REF",
    "GITHUB_REF_NAME",
    "GITHUB_SHA",
    "GITHUB_BASE_REF",
    "GITHUB_HEAD_REF",
)


def surroundings(work: Path, name: str, repository: str) -> dict[str, str]:
    """The environment of the checks of a repository: without a token or the event of
    this run, in the name of the repository, and with files of its own for what a
    step of GitHub's passes on, so that the checks of the repository write nothing
    into the summary, the outputs or the PATH of this job."""
    env = environment()
    for key in EVENT:
        env.pop(key, None)
    env["GITHUB_REPOSITORY"] = repository
    files = work / f"{name}-files"
    files.mkdir(exist_ok=True)
    for key in (
        "GITHUB_STEP_SUMMARY",
        "GITHUB_OUTPUT",
        "GITHUB_ENV",
        "GITHUB_PATH",
        "GITHUB_STATE",
    ):
        if key in env:
            env[key] = str(files / key.lower())
    return env


def run_checks(name: str, work: Path, commands: Commands, summary: Path | None) -> int:
    """The checks of the repository whose clones --only kept in work."""
    kept = work / f"{name}.json"
    if not kept.is_file():
        print(
            f"downstream.py: {kept.as_posix()} is missing: run --only {name} with the "
            "same --work first",
            file=sys.stderr,
        )
        return 2
    meta = json.loads(kept.read_text(encoding="utf-8"))
    repository, base = str(meta["repository"]), meta.get("base")
    head, other = work / name, work / f"{name}-base"
    link = f"[{repository}](https://github.com/{repository})"
    compared = (
        f"the update to {short(base)}" if base else "the repository without the update"
    )
    if not (head / CHECKS).is_file():
        print(
            f"::notice title=The checks of {repository}::{repository} has no {CHECKS}."
        )
        row = f"no `{CHECKS}`"
        failed = False
    else:
        commit = as_pull_request(head)
        env = surroundings(work, name, repository)
        outcome = check(head, repository, commands, env, commit, update=True)
        failed = not outcome.passed
        row = "pass, after the fixes of the fix bot" if outcome.fixed else "pass"
        if failed:
            theirs = ""
            if base:
                theirs = as_pull_request(other)
            else:
                git(other, "reset", "--quiet", "--hard", "HEAD^")
            env = surroundings(work, f"{name}-base", repository)
            against = check(other, f"{repository}, {compared}", commands, env, theirs)
            # A step that the other tree passed, as each step before its last one, and
            # every step when the tools of the other tree failed to install, which
            # shows nothing about the failure.
            failed = (
                against.passed
                or outcome.step in against.steps[:-1]
                or (against.step == TOOLS and outcome.step != TOOLS)
            )
            row = verdict(repository, outcome, against, compared, failed)
    lines = [
        f"## The checks of {repository}",
        "",
        f"Its own `bash {CHECKS}` on its update to {short(meta['head'])}, as its update "
        "pull request runs it, after the fixes of the fix bot where it failed, and "
        f"compared with {compared} where it still failed.",
        "",
        "| Repository | Checks |",
        "| --- | --- |",
        f"| {link} | {row} |",
        "",
    ]
    add_to(summary, "\n".join(lines))
    return 1 if failed else 0


def verdict(
    repository: str, outcome: Outcome, against: Outcome, compared: str, failed: bool
) -> str:
    """The annotation of checks that failed, and the cell of the summary: an error
    when only the update fails them, a warning when they fail without it as well."""
    found = outcome.found()
    what = f"the step {outcome.step}: {'; '.join(found)}"
    if failed and not against.passed and against.step == TOOLS:
        print(
            f"::error title=The checks of {repository}::The update fails the checks "
            f"of {repository} in {what}. The tools of {compared} failed to install "
            f"({'; '.join(against.found())}), so nothing shows that the failure is "
            "the repository's: run the job again."
        )
        return f"fail in {code(outcome.step)}: {'; '.join(found)}; the tree to compare with has no tools"
    if failed:
        left = ""
        if outcome.left:
            left = (
                " The fix bot leaves these fixes to a person there: "
                f"{'; '.join(outcome.left)}."
            )
        print(
            f"::error title=The checks of {repository}::The update fails the checks "
            f"of {repository} in {what}. Its update pull request will fail the same "
            f"way, while {compared} passes "
            f"{'them' if against.passed else f'the step {outcome.step}'}.{left}"
        )
        return f"fail in {code(outcome.step)}: {'; '.join(found)}"
    print(
        f"::warning title=The checks of {repository}::The checks of {repository} "
        f"fail in {what}, and {compared} fails them as well, in the step "
        f"{against.step}: the failure is the repository's."
    )
    return f"fail in {code(outcome.step)} without the update as well"


def add_to(path: Path | None, text: str) -> None:
    """Add to the file of a step, or print on a machine without one."""
    if path:
        with path.open("a", encoding="utf-8") as file:
            file.write(text)
    else:
        print(text)


def download(
    url: str,
    opener: Callable[..., Any] = urllib.request.urlopen,
    sleep: Sleep = time.sleep,
) -> str:
    attempt = 1
    while True:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with opener(request, timeout=60) as response:
                text: str = response.read().decode("utf-8")
                return text
        except (OSError, http.client.HTTPException) as error:
            if isinstance(error, urllib.error.HTTPError):
                # The error is the answer too, and holds its body until it is closed.
                error.close()
            if attempt == TRIES:
                raise Failed(f"{url} could not be downloaded: {error}") from error
            sleep(attempt * 10)
            attempt += 1


def repositories(root: Path) -> dict[Path, str]:
    """Each file of tests/answers/ with its repository, and the file that each new
    canary of the registry takes; a copy of the blueprint without a registry, such as
    a fork that no repository follows yet, has only its files."""
    folder = root / ANSWERS
    found = {path: repository_of(read(path)) for path in folder.glob("*.yml")}
    registry = root / reference.FLEET
    if registry.is_file():
        try:
            fleet = reference.fleet(registry.read_text(encoding="utf-8"))
        except reference.PageError as error:
            raise Failed(str(error)) from error
        for item in fleet.members:
            if item.canary:
                found.setdefault(
                    folder / f"{item.name}.yml", f"{fleet.owner}/{item.name}"
                )
    return dict(sorted(found.items()))


def refresh(root: Path, fetch: Fetch) -> list[str]:
    """Write each file of tests/answers/ anew from the answers of its repository, and
    the file of a new canary of the registry."""
    written = []
    for path, repository in repositories(root).items():
        known = path.is_file()
        ours = read(path) if known else {}
        url = RAW.format(repository=repository)
        theirs = mapping(fetch(url), url)
        # A new question keeps its answer until the Rollout brings it.
        asked = questions(root, theirs)
        kept = {key: ours[key] for key in new(ours, theirs, asked)}
        text = text_of(repository, {**theirs, **kept})
        if not known or text != path.read_text(encoding="utf-8"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            written.append(
                f"{path.relative_to(root).as_posix()}: the answers of {repository}"
            )
    return written


def writable(function: Callable[..., object], path: str, error: BaseException) -> None:
    """Remove a file that Git left read-only, as Windows keeps its objects."""
    if not isinstance(error, PermissionError):
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def remove(folder: Path) -> None:
    """A folder with everything in it, if it is there."""
    if folder.exists():
        shutil.rmtree(folder, onexc=writable)


def keep_one(
    root: Path,
    arguments: argparse.Namespace,
    head: str,
    base: str | None,
    work: Path,
    sleep: Sleep,
) -> int:
    """Update one repository and keep its trees for --checks. The conflicts and the
    answers that differ are the errors of the run of every repository, so only an
    update that fails fails here."""
    name = arguments.only
    answers = root / ANSWERS / f"{name}.yml"
    if not answers.is_file():
        print(f"downstream.py: {answers.as_posix()} doesn't exist", file=sys.stderr)
        return 2
    # The trees and the record of an earlier run with the same --work.
    for kept in (name, f"{name}-base", f"{name}-files"):
        remove(work / kept)
    (work / f"{name}.json").unlink(missing_ok=True)
    update = try_one(answers, root, head, base, arguments.source, work, sleep, True)
    if update.left_out:
        print(findings(update)[0])
        return 0
    add_to(arguments.summary, summary([update], head, base, checks=False))
    if update.error:
        print(
            f"::error title=The update of {update.repository}::{update.repository} {update.error}"
        )
        return 1
    meta = {"repository": update.repository, "head": head, "base": base}
    (work / f"{name}.json").write_text(json.dumps(meta), encoding="utf-8")
    return 0


def main(
    argv: Sequence[str] | None = None,
    root: Path = ROOT,
    fetch: Fetch = download,
    sleep: Sleep = time.sleep,
    bash: str | None = None,
    fix: str = FIX,
) -> int:
    parser = argparse.ArgumentParser(
        prog="downstream.py", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--head", default="HEAD", help="the commit to update to (default: HEAD)"
    )
    parser.add_argument("--base", help="the commit to compare the update with")
    parser.add_argument(
        "--source",
        default=SOURCE,
        help="where to clone each repository from, {repository} for OWNER/NAME",
    )
    parser.add_argument(
        "--work", type=Path, help="the folder of the clones (default: a temporary one)"
    )
    parser.add_argument(
        "--summary",
        type=Path,
        default=os.environ.get("GITHUB_STEP_SUMMARY") or None,
        help="the file to add the summary to (default: $GITHUB_STEP_SUMMARY, or print it)",
    )
    parser.add_argument(
        "--drift-fails",
        action="store_true",
        help=f"fail when answers of {ANSWERS.as_posix()}/ differ from those of the "
        "repository, as the weekly run does, instead of a warning",
    )
    parser.add_argument(
        "--answers",
        action="store_true",
        help=f"write {ANSWERS.as_posix()}/ anew from the answers on GitHub, also of a new canary",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="the file of the outputs of the step, such as $GITHUB_OUTPUT: the matrix "
        "of the jobs downstream (NAME)",
    )
    parser.add_argument(
        "--only",
        metavar="NAME",
        help=f"update only the repository of {ANSWERS.as_posix()}/NAME.yml, and keep "
        "its clone and the tree to compare it with in --work for --checks",
    )
    parser.add_argument(
        "--checks",
        metavar="NAME",
        help=f"run the repository's own {CHECKS} on the clones that --only NAME kept "
        "in --work",
    )
    parser.add_argument(
        "--prepare",
        default="",
        metavar="COMMAND",
        help="with --checks: the command of bash that installs the tools of the "
        "repository in each of its trees, such as npm ci --ignore-scripts",
    )
    arguments = parser.parse_args(argv)
    if arguments.checks:
        if not arguments.work:
            parser.error("--checks needs the --work of --only")
        commands = Commands(
            bash or shutil.which("bash") or "bash", arguments.prepare, fix
        )
        return run_checks(
            arguments.checks, arguments.work.resolve(), commands, arguments.summary
        )
    if arguments.answers:
        try:
            written = refresh(root, fetch)
        except Failed as error:
            print(f"downstream.py: {error}", file=sys.stderr)
            return 2
        print("\n".join(written) or "Every answer is that of its repository.")
        return 0
    try:
        head, base = commits(root, arguments.head, arguments.base)
    except Failed as error:
        print(f"downstream.py: {error}", file=sys.stderr)
        return 2
    changed = changed_files(root, head, base)
    if not arguments.only and not gets(changed):
        print(NOTHING)
        add_to(arguments.summary, f"{TITLE}\n\n{NOTHING}\n")
        if arguments.output:
            with arguments.output.open("a", encoding="utf-8") as file:
                file.write(outputs([]))
        return 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        # The long path: Copier compares the folder with the path that Git names,
        # which a short name of Windows, as TEMP has it, doesn't match.
        work = (arguments.work or Path(temporary)).resolve()
        work.mkdir(parents=True, exist_ok=True)
        if arguments.only:
            return keep_one(root, arguments, head, base, work, sleep)
        updates = try_all(root, head, base, arguments.source, work, sleep)
    plan(updates, changed)
    add_to(arguments.summary, summary(updates, head, base))
    if arguments.output:
        with arguments.output.open("a", encoding="utf-8") as file:
            file.write(outputs(updates))
    failed = False
    for update in updates:
        for line in findings(update, arguments.drift_fails):
            print(line)
        drifted = arguments.drift_fails and bool(update.drift)
        failed = failed or bool(update.error or update.breaking) or drifted
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
