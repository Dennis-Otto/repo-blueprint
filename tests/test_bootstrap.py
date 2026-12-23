"""Tests of blueprint.py create against a simulated git and gh, and against a real git."""

from __future__ import annotations

import io
import os
import re
import shlex
import subprocess
import urllib.error
from collections.abc import Callable, Sequence
from email.message import Message
from http.client import BadStatusLine
from pathlib import Path
from typing import Any

import preflight
import pytest
from shared import ROOT, git_environment, without_the_version

from blueprint import bootstrap
from blueprint.bootstrap import (
    Answer,
    CreateError,
    Finding,
    create,
    doctor,
    package_finding,
)

ANSWERS = """\
# Changes here will be overwritten by Copier; NEVER EDIT MANUALLY
_commit: v0.13.0
_src_path: gh:Dennis-Otto/repo-blueprint
description: A demo
owner: octo-org
project_name: Demo
project_slug: demo
"""
REPO = "octo-org/demo"
INIT = "git init --initial-branch=main"
ADD = "git add --all"
COMMIT = "git commit --signoff --message 'chore: start from the blueprint'"
GH = "gh repo create octo-org/demo --public --description 'A demo' --source . --remote origin --push"
PUSH = (
    "git -c credential.helper= -c 'credential.helper=!gh auth git-credential' "
    "push --set-upstream origin main"
)
PYTHON = (3, 13)
# The preflight of a new copy, in the order in which it asks, and what it shows.
ASKED = [
    "git --version",
    "git var GIT_AUTHOR_IDENT",
    "git var GIT_COMMITTER_IDENT",
    "git config --type=bool --get commit.gpgsign",
    "git config --get user.signingkey",
    "gh --version",
    "gh api --include user",
    "gh config get git_protocol --host github.com",
    "gh api users/octo-org",
    "gh api user/memberships/orgs/octo-org",
    "gh api repos/octo-org/demo",
]
SHOWN = [
    "The preflight of octo-org/demo:",
    "  ✔ Python 3.13",
    "  ✔ Git 2.47.1",
    "  ✔ Git commits as Test <test@example.com>",
    "  ✔ Git signs every commit, as the rules of main ask",
    "  ✔ GitHub CLI 2.62.0",
    "  ✔ gh is signed in to github.com as octocat, with the scopes gist, read:org, "
    "repo, workflow",
    "  ✔ octo-org is an organization that octocat owns",
    "  ✔ octo-org/demo is free on GitHub",
]


class Shell:
    """git and gh as create runs them: each command answers as the test planned it,
    by default as the preflight of a new copy that nothing stops, and otherwise with
    success and no output, and every call is written down."""

    def __init__(
        self, answers: dict[str, tuple[int, str]] | None = None, repo: str = REPO
    ) -> None:
        self.asked = preflight.answers(repo)
        self.answers = {**self.asked, **(answers or {})}
        self.calls: list[str] = []

    def __call__(
        self, arguments: Sequence[str], folder: Path
    ) -> subprocess.CompletedProcess[str]:
        command = shlex.join(without_the_version(arguments))
        self.calls.append(command)
        code, text = self.answers.get(command, (0, ""))
        return subprocess.CompletedProcess(
            list(arguments), code, "" if code else text, text if code else ""
        )

    @property
    def steps(self) -> list[str]:
        """The calls other than those of the preflight."""
        return [call for call in self.calls if call not in self.asked]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".copier-answers.yml").write_text(ANSWERS, encoding="utf-8")
    return tmp_path


def a_repository(root: Path) -> None:
    """The folder is a Git repository already, as git init makes it."""
    (root / ".git").mkdir()


def made_before(
    address: str = "https://github.com/octo-org/demo.git",
) -> dict[str, tuple[int, str]]:
    """A folder that create made, and whose origin pushes to the repository that
    GitHub has, with its first commit on main."""
    return {
        "git remote": (0, "origin\n"),
        "git remote get-url origin": (0, f"{address}\n"),
        "git symbolic-ref --short HEAD": (0, "main\n"),
        "gh api repos/octo-org/demo": (0, '{"full_name": "octo-org/demo"}'),
    }


def test_a_new_copy_becomes_a_repository_on_main(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shell = Shell()

    assert create(root, "A demo", run=shell, python=PYTHON) == "octo-org/demo"

    # The preflight only asks, and all of it comes before the first step.
    assert shell.calls == [*ASKED, INIT, ADD, COMMIT, GH]
    assert capsys.readouterr().out == "\n".join(
        [
            *SHOWN,
            "Creating octo-org/demo on GitHub, public:",
            f"  {INIT}",
            f"  {ADD}",
            f"  {COMMIT}",
            f"  {GH}",
            "Created https://github.com/octo-org/demo, with the branch main.\n",
        ]
    )


# The executable files of a copy of the kind container, by the order of the list.
SCRIPTS = [
    ".devcontainer/setup.sh",
    ".githooks/pre-push",
    ".github/blueprint.py",
    "app/entrypoint.sh",
    "scripts/check.sh",
]
CHMOD = f"git update-index --chmod=+x -- {' '.join(SCRIPTS)}"


def scripts_of_a_copy(root: Path, mode: int = 0o644) -> None:
    """The scripts and the hook of a copy, with the mode that Copier gives them: none
    on Windows, which has no executable files."""
    for name in SCRIPTS:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")
        path.chmod(mode)


def test_the_scripts_of_a_copy_are_committed_as_executable(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Windows has no executable bit, so Git for Windows adds every script as a plain
    # file, and Git skips the hook: create records them as executable on every
    # platform, those of its kind only.
    scripts_of_a_copy(root)
    shell = Shell()

    create(root, "A demo", dry_run=True, run=shell, python=PYTHON)
    shown = capsys.readouterr().out
    create(root, "A demo", run=shell, python=PYTHON)

    assert f"  {ADD}\n  {CHMOD}\n  {COMMIT}\n" in shown
    assert shell.steps == [INIT, ADD, CHMOD, COMMIT, GH]


def test_a_private_repository(root: Path) -> None:
    shell = Shell()

    create(root, "A demo", private=True, run=shell)

    assert shell.calls[-1] == GH.replace("--public", "--private")


def test_a_dry_run_shows_the_preflight_and_the_commands(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shell = Shell()

    assert create(root, "A demo", dry_run=True, run=shell, python=PYTHON) is None

    assert shell.calls == ASKED
    assert capsys.readouterr().out == "\n".join(
        [
            *SHOWN,
            "create would make octo-org/demo on GitHub, public, with:",
            f"  {INIT}",
            f"  {ADD}",
            f"  {COMMIT}",
            f"  {GH}",
            "  python3 .github/blueprint.py settings apply",
            "  python3 .github/blueprint.py checklist",
            "Run it without --dry-run to do it.\n",
        ]
    )


@pytest.mark.parametrize(
    ("changed", "shown"),
    [
        pytest.param(
            {"gh --version": (0, "gh version 2.40.1 (2023-12-13)\n")},
            [
                "  ✘ GitHub CLI 2.40.1: create needs GitHub CLI 2.48 or later",
                "      update GitHub CLI: https://github.com/cli/cli#installation",
            ],
            id="an old GitHub CLI",
        ),
        pytest.param(
            {
                "git var GIT_AUTHOR_IDENT": (
                    128,
                    "Author identity unknown\n\n*** Please tell me who you are.\n\n"
                    '  git config --global user.name "Your Name"\n\n'
                    "fatal: unable to auto-detect email address (got 'me@pc.(none)')",
                )
            },
            [
                "  ✘ Git has no email address to commit with",
                '      git config --global user.email "you@example.com"',
            ],
            id="no email address",
        ),
        pytest.param(
            {
                "git var GIT_COMMITTER_IDENT": (
                    128,
                    "fatal: empty ident name (for <me@email.example>) not allowed",
                )
            },
            [
                "  ✘ Git has no name to commit with",
                '      git config --global user.name "Your Name"',
            ],
            id="no name",
        ),
        pytest.param(
            {
                "gh api --include user": (
                    4,
                    "To get started with GitHub CLI, please run:  gh auth login\n"
                    "Alternatively, populate the GH_TOKEN environment variable.",
                )
            },
            [
                "  ✘ gh is not signed in to github.com: To get started with GitHub "
                "CLI, please run:  gh auth login",
                "      gh auth login --hostname github.com --scopes workflow",
            ],
            id="not signed in",
        ),
        pytest.param(
            {"gh api --include user": (1, "")},
            [
                "  ✘ gh is not signed in to github.com: gh said nothing",
                "      gh auth login --hostname github.com --scopes workflow",
            ],
            id="a sign-in that says nothing",
        ),
        pytest.param(
            {"gh api --include user": (1, "gh: Bad credentials (HTTP 401)")},
            [
                "  ✘ gh is not signed in to github.com: gh: Bad credentials (HTTP 401)",
                "      gh auth login --hostname github.com --scopes workflow",
            ],
            id="a sign-in that GitHub refuses",
        ),
        pytest.param(
            {
                "gh api --include user": (
                    0,
                    preflight.SIGNED_IN.replace(
                        "gist, read:org, repo, workflow", "gist, repo"
                    ),
                )
            },
            [
                "  ✘ gh is signed in to github.com as octocat, without the scopes "
                "workflow, read:org that create needs",
                "      gh auth refresh --hostname github.com --scopes workflow,read:org",
                "  · octo-org is an organization, and whether octocat may create "
                "repositories in it takes the scope read:org",
            ],
            id="missing scopes",
        ),
        pytest.param(
            {"gh api users/octo-org": (1, preflight.NOT_FOUND)},
            [
                "  ✘ GitHub has no account or organization octo-org",
                "      name the repository of an owner on GitHub: "
                "python3 .github/blueprint.py --repo OWNER/NAME create",
            ],
            id="no owner",
        ),
        pytest.param(
            {"gh api users/octo-org": (0, '{"login": "octo-org", "type": "User"}')},
            [
                "  ✘ octo-org is an account of its own, and gh is signed in as octocat",
                "      gh auth switch --user octo-org, or gh auth login as octo-org",
            ],
            id="the account of another user",
        ),
        pytest.param(
            {"gh api user/memberships/orgs/octo-org": (1, preflight.NOT_FOUND)},
            [
                "  ✘ octocat is no member of the organization octo-org",
                "      gh auth login as an owner of octo-org",
            ],
            id="no member",
        ),
        pytest.param(
            {
                "gh api user/memberships/orgs/octo-org": (
                    0,
                    '{"state": "pending", "role": "admin"}',
                )
            },
            [
                "  ✘ octocat is invited to the organization octo-org and hasn't "
                "accepted",
                "      accept the invitation: "
                "https://github.com/orgs/octo-org/invitation",
            ],
            id="an invitation",
        ),
        pytest.param(
            {"gh api repos/octo-org/demo": (0, '{"full_name": "octo-org/demo"}')},
            [
                "  ✘ octo-org/demo is taken on GitHub",
                "      name another: python3 .github/blueprint.py --repo "
                "octo-org/NAME create",
            ],
            id="a name that is taken",
        ),
    ],
)
def test_a_finding_of_the_preflight_stops_create_before_its_first_step(
    root: Path,
    capsys: pytest.CaptureFixture[str],
    changed: dict[str, tuple[int, str]],
    shown: list[str],
) -> None:
    shell = Shell(changed)

    with pytest.raises(CreateError) as error:
        create(root, "A demo", run=shell)

    assert str(error.value) == (
        "the preflight found 1 problem that would stop create, which made nothing: "
        "fix what is marked with ✘, then run it again"
    )
    out = capsys.readouterr().out
    assert "\n".join(shown) in out
    assert out.count("✘") == 1
    assert shell.steps == []


def test_an_old_python_stops_create(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(CreateError, match="found 1 problem"):
        create(root, "A demo", run=Shell(), python=(3, 11, 9))

    assert (
        "  ✘ Python 3.11: the tools of the new repository need Python 3.12 or later\n"
        "      install Python 3.12 or later: https://www.python.org/downloads/\n"
    ) in capsys.readouterr().out


def test_tools_that_are_not_installed_are_named_with_where_to_get_them(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing(
        arguments: Sequence[str], folder: Path
    ) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(arguments[0])

    with pytest.raises(CreateError, match=r"^the preflight found 2 problems that"):
        create(root, "A demo", run=missing, python=PYTHON)

    assert capsys.readouterr().out == "\n".join(
        [
            "The preflight of octo-org/demo:",
            "  ✔ Python 3.13",
            "  ✘ Git is not installed",
            "      install Git: https://git-scm.com/downloads",
            "  ✘ GitHub CLI is not installed",
            "      install GitHub CLI 2.48 or later: "
            "https://github.com/cli/cli#installation\n",
        ]
    )


def test_a_tool_that_fails_at_its_version_counts_as_not_installed(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(CreateError, match="found 1 problem"):
        create(root, "A demo", run=Shell({"git --version": (1, "broken")}))

    out = capsys.readouterr().out
    assert "  ✘ Git is not installed\n" in out
    # Without a Git, nothing asks it about the folder or the identity.
    assert "Git commits as" not in out


@pytest.mark.parametrize(
    ("changed", "shown"),
    [
        pytest.param(
            {"gh --version": (0, "gh version DEV\n")},
            "  · GitHub CLI of a version that it doesn't name: gh version DEV",
            id="a version without a number",
        ),
        pytest.param(
            {
                "gh api --include user": (
                    0,
                    preflight.SIGNED_IN.replace(
                        "X-Oauth-Scopes: gist, read:org, repo, workflow\n", ""
                    ),
                )
            },
            "  · gh is signed in to github.com as octocat, with a token that names "
            "no scopes, such as a fine-grained one: it has to create the "
            "repository, push workflows and administer it",
            id="a fine-grained token",
        ),
        pytest.param(
            {
                "gh api --include user": (
                    1,
                    "error connecting to api.github.com\ncheck your internet connection",
                )
            },
            "  · GitHub didn't say who gh is signed in as: error connecting to "
            "api.github.com",
            id="no answer about the sign-in",
        ),
        pytest.param(
            {
                "gh config get git_protocol --host github.com": (0, "ssh\n"),
                "gh api --include user": (
                    0,
                    preflight.SIGNED_IN.replace(
                        "gist, read:org, repo, workflow", "gist, read:org, repo"
                    ),
                ),
            },
            "  ✔ gh is signed in to github.com as octocat, with the scopes gist, "
            "read:org, repo",
            id="no scope workflow over SSH",
        ),
        pytest.param(
            {"gh api users/octo-org": (1, "error connecting to api.github.com")},
            "  · GitHub didn't say who octo-org is: error connecting to api.github.com",
            id="no answer about the owner",
        ),
        pytest.param(
            {
                "gh api user/memberships/orgs/octo-org": (
                    1,
                    "gh: Resource not accessible (HTTP 403)",
                )
            },
            "  · GitHub didn't say whether octocat may create repositories in "
            "octo-org: gh: Resource not accessible (HTTP 403)",
            id="no answer about the membership",
        ),
        pytest.param(
            {
                "gh api user/memberships/orgs/octo-org": (
                    0,
                    '{"state": "active", "role": "member"}',
                )
            },
            "  · octocat is a member of the organization octo-org, not an owner: gh "
            "repo create works only where octo-org lets its members create "
            "repositories",
            id="a member",
        ),
        pytest.param(
            {"gh api repos/octo-org/demo": (1, "gh: Bad Gateway (HTTP 502)")},
            "  · GitHub didn't say whether octo-org/demo is free: "
            "gh: Bad Gateway (HTTP 502)",
            id="no answer about the name",
        ),
    ],
)
def test_what_the_preflight_cannot_tell_stops_nothing(
    root: Path,
    capsys: pytest.CaptureFixture[str],
    changed: dict[str, tuple[int, str]],
    shown: str,
) -> None:
    shell = Shell(changed)

    assert create(root, "A demo", run=shell) == "octo-org/demo"

    assert f"{shown}\n" in capsys.readouterr().out
    assert shell.steps == [INIT, ADD, COMMIT, GH]


GPGSIGN = "git config --type=bool --get commit.gpgsign"
SIGNINGKEY = "git config --get user.signingkey"
FORMAT = "git config --get gpg.format"
KEY_COMMAND = "git config --get gpg.ssh.defaultKeyCommand"
UNSET = (1, "")


@pytest.mark.parametrize(
    ("changed", "shown"),
    [
        pytest.param(
            {GPGSIGN: UNSET, SIGNINGKEY: UNSET},
            [
                "  · Git signs no commit, and main takes signed commits only",
                f"      set up a key that GitHub verifies: {bootstrap.SIGNING}",
            ],
            id="no signing at all",
        ),
        pytest.param(
            {GPGSIGN: (0, "false\n")},
            [
                "  · Git signs a commit only with --gpg-sign, and main takes signed "
                "commits only",
                "      git config --global commit.gpgsign true",
            ],
            id="a key without commit.gpgsign",
        ),
        pytest.param(
            {SIGNINGKEY: UNSET, FORMAT: (0, "ssh\n"), KEY_COMMAND: UNSET},
            [
                "  · Git signs every commit with SSH, but names no key to sign with",
                "      git config --global user.signingkey ~/.ssh/id_ed25519.pub",
            ],
            id="SSH without a key",
        ),
        pytest.param(
            {SIGNINGKEY: UNSET, FORMAT: (0, "ssh\n"), KEY_COMMAND: (0, "ssh-add -L")},
            ["  ✔ Git signs every commit, as the rules of main ask"],
            id="SSH with the key of the agent",
        ),
        pytest.param(
            {SIGNINGKEY: UNSET, FORMAT: UNSET},
            ["  ✔ Git signs every commit, as the rules of main ask"],
            id="gpg with the key of the email address",
        ),
    ],
)
def test_git_that_may_not_sign_is_a_warning_that_stops_nothing(
    root: Path,
    capsys: pytest.CaptureFixture[str],
    changed: dict[str, tuple[int, str]],
    shown: list[str],
) -> None:
    # The first commit lands before the rules of main, which ask for a signature on
    # every commit after it, such as on the one of app register.
    shell = Shell(changed)

    assert doctor(root, run=shell, python=PYTHON)

    out = capsys.readouterr().out
    assert "\n".join(shown) + "\n" in out
    assert out.endswith("Nothing stops python3 .github/blueprint.py create.\n")
    assert create(root, "A demo", run=shell, python=PYTHON) == "octo-org/demo"
    asked = [step for step in shell.steps if step in changed]
    assert [step for step in shell.steps if step not in asked] == [
        INIT,
        ADD,
        COMMIT,
        GH,
    ]


def test_the_preflight_links_to_a_section_of_the_troubleshooting() -> None:
    page = (ROOT / "docs/troubleshooting.md").read_text(encoding="utf-8")
    anchors = {
        re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^## (.+)$", page, re.MULTILINE)
    }

    assert bootstrap.SIGNING.partition("#")[2] in anchors


def test_a_wider_scope_counts_for_read_org(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    signed_in = preflight.SIGNED_IN.replace("gist, read:org", "admin:org")

    create(root, "A demo", run=Shell({"gh api --include user": (0, signed_in)}))

    assert (
        "  ✔ gh is signed in to github.com as octocat, with the scopes admin:org, "
        "repo, workflow\n"
    ) in capsys.readouterr().out


def test_the_account_that_gh_is_signed_in_as_needs_no_organization(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without read:org, which only an organization needs, and with the headers of a
    # gh on Windows.
    signed_in = preflight.SIGNED_IN.replace("gist, read:org, ", "").replace(
        "\n", "\r\n"
    )
    shell = Shell(
        {
            "gh api --include user": (0, signed_in),
            "gh api users/OctoCat": (0, '{"login": "OctoCat", "type": "User"}'),
        },
        repo="OctoCat/demo",
    )

    assert create(root, "A demo", repo="OctoCat/demo", run=shell) == "OctoCat/demo"

    out = capsys.readouterr().out
    assert "  ✔ OctoCat is the account that gh is signed in as\n" in out
    assert "with the scopes repo, workflow\n" in out
    assert "gh api user/memberships/orgs/OctoCat" not in shell.calls


@pytest.mark.parametrize(
    ("text", "data"),
    [
        ('{"login": "octocat"}', {"login": "octocat"}),
        ("HTTP/2.0 200 OK\r\nA: b\r\n\r\n{}", {}),
        ("[1, 2]", {}),
        ("<html>", {}),
    ],
)
def test_only_an_object_of_json_is_an_answer(text: str, data: dict[str, str]) -> None:
    assert bootstrap.body(Answer(True, text)) == data


PYPI = "https://pypi.org/pypi/tiny-parser/json"
NPM = "https://registry.npmjs.org/tiny-queue"


def a_package(root: Path, registry: str, manifest: str, text: str) -> None:
    """The copy is a package whose releases go to the registry."""
    (root / ".github").mkdir()
    (root / ".github/repository.toml").write_text(
        f'[variables]\nPUBLISH_TO = "{registry}"\n', encoding="utf-8"
    )
    (root / manifest).write_text(text, encoding="utf-8")


def answering(asked: list[str], error: Exception | None = None) -> Callable[..., Any]:
    """An opener that writes down what it is asked, and has the package or fails."""

    def opener(url: str, timeout: float) -> io.BytesIO:
        assert timeout == bootstrap.TIMEOUT
        asked.append(url)
        if error is not None:
            raise error
        return io.BytesIO(b"{}")

    return opener


def refused(url: str, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "Refused", Message(), None)


@pytest.mark.parametrize(
    ("registry", "manifest", "text", "address", "finding"),
    [
        (
            "pypi",
            "pyproject.toml",
            '[project]\nname = "tiny-parser"\n',
            PYPI,
            Finding(
                None,
                "The name tiny-parser is taken on PyPI: "
                "https://pypi.org/project/tiny-parser/",
                "unless that package is yours, name this one otherwise in "
                "pyproject.toml and README.md before the first release, which PyPI "
                "would refuse",
            ),
        ),
        (
            "npm",
            "package.json",
            '{"name": "tiny-queue"}',
            NPM,
            Finding(
                None,
                "The name tiny-queue is taken on npm: "
                "https://www.npmjs.com/package/tiny-queue",
                "unless that package is yours, name this one otherwise in "
                "package.json and README.md before the first release, which npm would "
                "refuse",
            ),
        ),
        (
            "npm",
            "package.json",
            '{"name": "@octo-org/tiny"}',
            "https://registry.npmjs.org/@octo-org%2Ftiny",
            Finding(
                None,
                "The name @octo-org/tiny is taken on npm: "
                "https://www.npmjs.com/package/@octo-org/tiny",
                "unless that package is yours, name this one otherwise in "
                "package.json and README.md before the first release, which npm would "
                "refuse",
            ),
        ),
    ],
)
def test_a_name_that_the_registry_has_warns_before_the_first_release(
    root: Path,
    registry: str,
    manifest: str,
    text: str,
    address: str,
    finding: Finding,
) -> None:
    a_package(root, registry, manifest, text)
    asked: list[str] = []

    assert package_finding(root, answering(asked)) == finding
    assert asked == [address]


@pytest.mark.parametrize(
    ("error", "finding"),
    [
        (refused(PYPI, 404), Finding(True, "The name tiny-parser is free on PyPI")),
        (
            refused(PYPI, 503),
            Finding(
                None,
                "PyPI didn't say whether the name tiny-parser is free there: HTTP 503",
            ),
        ),
        (
            urllib.error.URLError("no network"),
            Finding(
                None,
                "PyPI didn't say whether the name tiny-parser is free there: "
                "<urlopen error no network>",
            ),
        ),
        (
            BadStatusLine("x"),
            Finding(
                None, "PyPI didn't say whether the name tiny-parser is free there: x"
            ),
        ),
    ],
)
def test_a_registry_that_has_no_package_or_no_answer_stops_nothing(
    root: Path, error: Exception, finding: Finding
) -> None:
    a_package(root, "pypi", "pyproject.toml", '[project]\nname = "tiny-parser"\n')

    assert package_finding(root, answering([], error)) == finding


@pytest.mark.parametrize(
    ("registry", "text"),
    [
        # Another delivery, a manifest that names nothing and one that can't be read.
        ("none", '{"name": "tiny"}'),
        ("ghcr", '{"name": "tiny"}'),
        ("npm", "{}"),
        ("npm", '{"name": 7}'),
        ("npm", "[]"),
        ("npm", "{"),
        ("pypi", '{"name": "tiny"}'),
    ],
)
def test_no_registry_is_asked_without_the_name_of_a_package(
    root: Path, registry: str, text: str
) -> None:
    a_package(root, registry, "package.json", text)
    asked: list[str] = []

    assert package_finding(root, answering(asked)) is None
    assert asked == []


def test_the_preflight_asks_the_registry_after_github(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    a_package(root, "pypi", "pyproject.toml", '[project]\nname = "tiny-parser"\n')
    asked: list[str] = []
    monkeypatch.setattr("urllib.request.urlopen", answering(asked))

    # The name may be a package of the same owner, so it stops nothing.
    assert doctor(root, run=Shell(), python=PYTHON)

    assert asked == [PYPI]
    shown = capsys.readouterr().out.splitlines()
    assert shown[: len(SHOWN) + 1] == [
        *SHOWN,
        "  · The name tiny-parser is taken on PyPI: "
        "https://pypi.org/project/tiny-parser/",
    ]
    assert shown[-1] == "Nothing stops python3 .github/blueprint.py create."


def test_doctor_runs_the_preflight_alone(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shell = Shell()

    assert doctor(root, run=shell, python=PYTHON)

    assert shell.calls == ASKED
    assert capsys.readouterr().out == "\n".join(
        [*SHOWN, "Nothing stops python3 .github/blueprint.py create.\n"]
    )


def test_doctor_says_what_to_fix(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shell = Shell({"gh api repos/other/demo": (0, "{}")}, repo="other/demo")

    assert not doctor(root, repo="other/demo", run=shell)

    assert capsys.readouterr().out.endswith(
        "  ✘ other/demo is taken on GitHub\n"
        "      name another: python3 .github/blueprint.py --repo other/NAME create\n"
        "Fix what is marked with ✘, then run python3 .github/blueprint.py create.\n"
    )
    assert shell.steps == []


@pytest.mark.parametrize(
    ("remotes", "address"),
    [
        ("origin\nupstream\n", "https://github.com/other/demo.git"),
        ("origin\n", "https://gitlab.com/octo-org/demo.git"),
        ("upstream\n", None),
    ],
)
def test_a_folder_that_pushes_to_another_repository_is_refused(
    root: Path, remotes: str, address: str | None
) -> None:
    a_repository(root)
    answers = {"git remote": (0, remotes)}
    if address:
        answers["git remote get-url origin"] = (0, address)
    shell = Shell(answers)

    with pytest.raises(
        CreateError, match=r"pushes to .* already, not to octo-org/demo"
    ):
        create(root, "A demo", run=shell)

    assert shell.steps == (
        ["git remote", "git remote get-url origin"] if address else ["git remote"]
    )


@pytest.mark.parametrize(
    "address",
    [
        "https://github.com/octo-org/demo.git",
        "https://x-access-token@github.com/octo-org/demo",
        "git@github.com:Octo-Org/demo.git",
        "ssh://git@github.com/octo-org/demo/",
    ],
)
def test_create_pushes_what_a_run_that_stopped_before_the_push_left(
    root: Path, capsys: pytest.CaptureFixture[str], address: str
) -> None:
    a_repository(root)
    shell = Shell(
        {
            **made_before(address),
            "gh api repos/octo-org/demo/branches/main": (
                1,
                "gh: Branch not found (HTTP 404)",
            ),
        }
    )

    assert create(root, "A demo", run=shell) == "octo-org/demo"

    assert shell.steps == [
        "git remote",
        "git remote get-url origin",
        "git symbolic-ref --short HEAD",
        "git rev-parse --verify --quiet HEAD",
        "git status --porcelain",
        "gh api repos/octo-org/demo/branches/main",
        PUSH,
    ]
    # The first commit is there, so the identity doesn't matter.
    assert "git var GIT_AUTHOR_IDENT" not in shell.calls
    out = capsys.readouterr().out
    assert (
        "  ✔ octo-org/demo is on GitHub, and origin pushes to it: create goes on "
        "from the first step that is left\n"
        "Going on with octo-org/demo on GitHub, from the first step that is left:\n"
        f"  {PUSH}\n"
        "https://github.com/octo-org/demo has the branch main.\n"
    ) in out


def test_create_goes_on_with_the_settings_where_github_has_the_branch(
    root: Path,
) -> None:
    a_repository(root)
    shell = Shell(
        {**made_before(), "gh api repos/octo-org/demo/branches/main": (0, "{}")}
    )

    # The command line applies the settings and shows the checklist then.
    assert create(root, "A demo", run=shell) == "octo-org/demo"

    assert PUSH not in shell.calls
    assert GH not in shell.calls


def test_a_dry_run_shows_where_create_goes_on(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a_repository(root)
    shell = Shell(
        {
            **made_before(),
            "gh api repos/octo-org/demo/branches/main": (
                1,
                "gh: Git Repository is empty. (HTTP 409)",
            ),
        }
    )

    assert create(root, "A demo", dry_run=True, run=shell) is None

    assert PUSH not in shell.calls
    assert capsys.readouterr().out.endswith(
        "create would go on with octo-org/demo on GitHub, with:\n"
        f"  {PUSH}\n"
        "  python3 .github/blueprint.py settings apply\n"
        "  python3 .github/blueprint.py checklist\n"
        "Run it without --dry-run to do it.\n"
    )


def test_a_branch_that_github_does_not_answer_for_stops_create(root: Path) -> None:
    a_repository(root)
    shell = Shell(
        {
            **made_before(),
            "gh api repos/octo-org/demo/branches/main": (1, "gh: HTTP 502"),
        }
    )

    with pytest.raises(
        CreateError, match="didn't say whether octo-org/demo has the branch main"
    ):
        create(root, "A demo", run=shell)

    assert PUSH not in shell.calls


def test_an_origin_that_github_does_not_have_is_named(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a_repository(root)
    shell = Shell(
        {**made_before(), "gh api repos/octo-org/demo": (1, preflight.NOT_FOUND)}
    )

    with pytest.raises(CreateError, match="found 1 problem"):
        create(root, "A demo", run=shell)

    assert (
        "  ✘ origin pushes to octo-org/demo, which GitHub doesn't have\n"
        "      git remote remove origin\n"
    ) in capsys.readouterr().out


def test_a_repository_of_git_init_moves_to_main(root: Path) -> None:
    a_repository(root)
    shell = Shell(
        {
            "git symbolic-ref --short HEAD": (0, "master\n"),
            "git rev-parse --verify --quiet HEAD": (1, ""),
        }
    )

    create(root, "A demo", run=shell)

    assert shell.steps == [
        "git remote",
        "git symbolic-ref --short HEAD",
        "git rev-parse --verify --quiet HEAD",
        "git branch --move main",
        ADD,
        COMMIT,
        GH,
    ]


def test_a_repository_with_its_first_commit_is_pushed_as_it_is(root: Path) -> None:
    a_repository(root)
    shell = Shell({"git symbolic-ref --short HEAD": (0, "main\n")})

    create(root, "A demo", run=shell)

    assert shell.steps == [
        "git remote",
        "git symbolic-ref --short HEAD",
        "git rev-parse --verify --quiet HEAD",
        "git status --porcelain",
        GH,
    ]
    assert "git var GIT_AUTHOR_IDENT" not in shell.calls


def test_changes_that_no_commit_holds_are_refused(root: Path) -> None:
    a_repository(root)
    shell = Shell(
        {
            "git symbolic-ref --short HEAD": (0, "main\n"),
            "git status --porcelain": (0, " M README.md\n"),
        }
    )

    with pytest.raises(CreateError, match="changes that no commit holds"):
        create(root, "A demo", run=shell)

    assert GH not in shell.calls


def test_a_command_that_fails_stops_create_with_its_message(root: Path) -> None:
    shell = Shell({GH: (1, "HTTP 422: Repository creation failed.\n")})

    with pytest.raises(CreateError) as error:
        create(root, "A demo", run=shell)

    assert str(error.value) == f"{GH} failed: HTTP 422: Repository creation failed."
    assert shell.steps == [INIT, ADD, COMMIT, GH]


def test_the_repository_named_by_the_option_wins(root: Path) -> None:
    (root / ".copier-answers.yml").unlink()
    shell = Shell(repo="other/name")

    assert create(root, "A demo", repo="other/name", run=shell) == "other/name"

    assert shell.calls[-1].startswith("gh repo create other/name --public")


@pytest.mark.parametrize("answers", [None, "owner: octo-org\n"])
def test_without_the_answers_of_copier_create_asks_for_the_repository(
    root: Path, answers: str | None
) -> None:
    path = root / ".copier-answers.yml"
    if answers is None:
        path.unlink()
    else:
        path.write_text(answers, encoding="utf-8")

    with pytest.raises(CreateError, match="--repo OWNER/NAME"):
        create(root, "A demo", run=Shell())


def test_a_repository_without_its_owner_is_refused(root: Path) -> None:
    with pytest.raises(CreateError, match="no OWNER/NAME"):
        create(root, "A demo", repo="demo", run=Shell())


@pytest.mark.parametrize("quote", ["'", '"'])
def test_the_answers_that_yaml_quotes_are_read(root: Path, quote: str) -> None:
    # PyYAML quotes an owner or a slug that YAML would read as a number.
    (root / ".copier-answers.yml").write_text(
        f"owner: {quote}1234{quote}\nproject_slug: {quote}2048{quote}\n",
        encoding="utf-8",
    )

    assert bootstrap.answered_repo(root) == "1234/2048"


def test_answers_with_quotes_that_do_not_match_are_not_read(root: Path) -> None:
    (root / ".copier-answers.yml").write_text(
        "owner: 'octo-org\"\nproject_slug: demo\n", encoding="utf-8"
    )

    with pytest.raises(CreateError, match="names no owner"):
        bootstrap.answered_repo(root)


def test_the_answers_of_a_windows_checkout_are_read(root: Path) -> None:
    (root / ".copier-answers.yml").write_bytes(ANSWERS.replace("\n", "\r\n").encode())

    assert bootstrap.answered_repo(root) == "octo-org/demo"


@pytest.fixture
def plain_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Git without the configuration of the machine, which may sign every commit or
    name another first branch."""
    config = tmp_path / "gitconfig"
    config.write_text("[init]\n\tdefaultBranch = master\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")


@pytest.mark.usefixtures("plain_git")
def test_a_new_repository_fails_on_every_violation_from_its_first_run(
    tmp_path: Path,
) -> None:
    # The line baseline = true is for a repository that an update brings the check to.
    root = tmp_path / "demo"
    (root / ".github").mkdir(parents=True)
    (root / ".copier-answers.yml").write_text(ANSWERS, encoding="utf-8")
    accepted = root / ".github/a11y-accepted.toml"
    accepted.write_text(
        "# What it accepts.\n\n# Until the first run.\n# It writes.\nbaseline = true\n",
        encoding="utf-8",
    )
    gh = Shell()

    def git_and_simulated_gh(
        arguments: Sequence[str], folder: Path
    ) -> subprocess.CompletedProcess[str]:
        if arguments[0] == "gh":
            return gh(arguments, folder)
        return bootstrap.run_command(arguments, folder)

    create(root, "A demo", run=git_and_simulated_gh)

    # In bytes: a carriage return on Windows would fail the step Text files of the
    # check of the new repository.
    assert accepted.read_bytes() == b"# What it accepts.\n"
    assert (
        bootstrap.run_command(["git", "status", "--porcelain"], root).stdout.strip()
        == ""
    )


def test_a_repository_without_accepted_violations_starts_all_the_same(
    tmp_path: Path,
) -> None:
    bootstrap.no_baseline(tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.usefixtures("plain_git")
def test_the_first_commit_is_signed_off_on_main_with_every_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "demo"
    (root / "docs").mkdir(parents=True)
    (root / ".copier-answers.yml").write_text(ANSWERS, encoding="utf-8")
    (root / "docs/index.md").write_text("# Demo\n", encoding="utf-8")
    gh = Shell()

    def git_and_simulated_gh(
        arguments: Sequence[str], folder: Path
    ) -> subprocess.CompletedProcess[str]:
        if arguments[0] == "gh":
            return gh(arguments, folder)
        return bootstrap.run_command(arguments, folder)

    create(root, "A demo", run=git_and_simulated_gh)

    def git(*arguments: str) -> str:
        return bootstrap.run_command(["git", *arguments], root).stdout.strip()

    assert gh.steps == [GH]
    # The real git answers the preflight with the identity of the variables.
    assert "  ✔ Git commits as Test <test@example.com>\n" in capsys.readouterr().out
    # Main, although the configuration of Git names master as the first branch.
    assert git("symbolic-ref", "--short", "HEAD") == "main"
    assert git("log", "--format=%B") == (
        "chore: start from the blueprint\n\nSigned-off-by: Test <test@example.com>"
    )
    assert git("ls-files").split() == [".copier-answers.yml", "docs/index.md"]
    # Once committed, create would push it as it is.
    assert git("status", "--porcelain") == ""


@pytest.mark.usefixtures("plain_git")
@pytest.mark.parametrize(
    ("file_mode", "mode"),
    [
        # As Git for Windows has it: no executable bit on the disk, and none read.
        pytest.param("false", 0o644, id="Windows"),
        pytest.param(
            "true",
            0o755,
            id="Linux",
            marks=pytest.mark.skipif(
                os.name == "nt", reason="Windows has no executable files"
            ),
        ),
        # A copy that reached Linux without its bits: create gives them on the disk too.
        pytest.param(
            "true",
            0o644,
            id="Linux without the bits",
            marks=pytest.mark.skipif(
                os.name == "nt", reason="Windows has no executable files"
            ),
        ),
    ],
)
def test_the_real_git_commits_the_scripts_as_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file_mode: str, mode: int
) -> None:
    root = tmp_path / "demo"
    root.mkdir()
    (root / ".copier-answers.yml").write_text(ANSWERS, encoding="utf-8")
    scripts_of_a_copy(root, mode)
    # Over the core.fileMode that git init writes into the repository.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.fileMode")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", file_mode)
    gh = Shell()

    def git_and_simulated_gh(
        arguments: Sequence[str], folder: Path
    ) -> subprocess.CompletedProcess[str]:
        if arguments[0] == "gh":
            return gh(arguments, folder)
        return bootstrap.run_command(arguments, folder)

    create(root, "A demo", run=git_and_simulated_gh)

    def git(*arguments: str) -> str:
        return bootstrap.run_command(["git", *arguments], root).stdout.strip()

    tree = git("ls-tree", "-r", "--format=%(objectmode) %(path)", "HEAD").splitlines()
    assert tree == [
        "100644 .copier-answers.yml",
        *(f"100755 {name}" for name in sorted(SCRIPTS)),
    ]
    # Git takes the mode of the disk for one that it reads, and on Windows none.
    assert git("status", "--porcelain") == ""


def rendered(path: str) -> str:
    """The name of a file of template/ in a copy, without its conditions and .jinja."""
    return re.sub(r"\[%.*?%\]", "", path.removeprefix("template/")).removesuffix(
        ".jinja"
    )


# It asks Git for the modes of the files of the template, which the copy of the
# mutation tests has no Git for.
@pytest.mark.mutation_unsafe
def test_create_knows_every_file_that_the_template_marks_executable() -> None:
    listing = subprocess.run(
        ["git", "ls-files", "--stage", "-z", "--", "template"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        env=git_environment(ROOT),
    ).stdout.decode()
    executable = set()
    for entry in listing.split("\0")[:-1]:
        meta, _, path = entry.partition("\t")
        if meta.startswith("100755 "):
            executable.add(rendered(path))

    assert executable == set(bootstrap.EXECUTABLES)
    assert list(bootstrap.EXECUTABLES) == sorted(bootstrap.EXECUTABLES)


@pytest.mark.usefixtures("plain_git")
def test_the_real_git_names_an_identity_that_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.delenv(f"GIT_{role}_EMAIL")
    # Git falls back to the variable EMAIL, which a machine may set.
    monkeypatch.delenv("EMAIL", raising=False)
    # Git takes the address of the machine where it can make one up, unless told
    # to take only its configuration.
    (tmp_path / "gitconfig").write_text(
        "[user]\n\tuseConfigOnly = true\n", encoding="utf-8"
    )

    finding = bootstrap.identity_finding(bootstrap.run_command, tmp_path)

    assert finding.ok is False
    assert finding.fix == 'git config --global user.email "you@example.com"'


@pytest.mark.usefixtures("plain_git")
@pytest.mark.parametrize(
    ("config", "ok", "fix"),
    [
        ("", None, f"set up a key that GitHub verifies: {bootstrap.SIGNING}"),
        (
            "[commit]\n\tgpgsign = yes\n[gpg]\n\tformat = ssh\n",
            None,
            "git config --global user.signingkey ~/.ssh/id_ed25519.pub",
        ),
        (
            "[commit]\n\tgpgsign = on\n[gpg]\n\tformat = ssh\n"
            "[user]\n\tsigningkey = ~/.ssh/id_ed25519.pub\n",
            True,
            "",
        ),
    ],
)
def test_the_real_git_says_whether_it_signs_every_commit(
    tmp_path: Path, config: str, ok: bool | None, fix: str
) -> None:
    # Git reads a boolean in any of its spellings, and answers 1 for a setting that
    # it doesn't have.
    (tmp_path / "gitconfig").write_text(config, encoding="utf-8")

    finding = bootstrap.signing_finding(bootstrap.run_command, tmp_path)

    assert (finding.ok, finding.fix) == (ok, fix)
