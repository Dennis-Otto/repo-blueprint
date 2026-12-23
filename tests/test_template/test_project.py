"""Tests of the template: project."""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pathspec
import pytest
import workflow_steps
from shared import (
    load_yaml,
)
from shell import BASH
from workflow_steps import (
    condition_of,
    job_in,
    parse,
    step_in,
)

import reference
from blueprint import (
    cli,
    ownership,
)
from blueprint.best_practices import (
    LIMIT,
    PROJECT_ANSWERS,
    Difference,
    anchors,
    edit_url,
)
from blueprint.bot_health import (
    own_issue,
)
from blueprint.checklist import (
    BOT_TOOLS,
    answer_steps,
    bot_tools_allowed,
)
from blueprint.dependency_review import BLUEPRINT_ACTIONS, project_entries
from blueprint.migrate import (
    MOVED,
    NO_BOT_FIXES_LABEL,
    contribution_labels,
    migrate,
    moved_lines,
    no_bot_fixes_label,
)
from test_template.rendering import (
    ANSWERS,
    KINDS,
    NEXT_RUNNER,
    NODE,
    OWNER,
    PSALM,
    ROOT,
    TOOL,
    GuideReleases,
    a_pull_request_on_a_newer_main,
    accepted_dangerous_triggers,
    files_of,
    footer_of,
    names_of,
    render,
    script_of,
    section_of,
    steps_using,
    triggers,
    workflows,
)


@pytest.mark.parametrize("kind", KINDS)
def test_secrets_stay_out_of_git(projects: dict[str, Path], kind: str) -> None:
    # As Git reads the patterns, in their order: the last one that matches decides.
    ignored = pathspec.PathSpec.from_lines(
        "gitignore",
        (projects[kind] / ".gitignore").read_text(encoding="utf-8").splitlines(),
    )
    for secret in (
        ".env",
        ".env.local",
        "demo/.env",
        "signing.key",
        "signing.pem",
        "certificates/windows.pfx",
        "certificates/mac.p12",
        "auth.json",
        "credentials.json",
        "credentials-store.json",
        "secrets/token.txt",
    ):
        assert ignored.match_file(secret), secret
    # The example names the variables and holds none of their values.
    for example in (".env.example", "demo/.env.example"):
        assert not ignored.match_file(example), example


@pytest.mark.parametrize("kind", KINDS)
def test_what_coding_agents_keep_on_the_machine_stays_out_of_git(
    projects: dict[str, Path], kind: str
) -> None:
    ignored = (projects[kind] / ".gitignore").read_text(encoding="utf-8").split("\n")
    for pattern in (
        "/.claude/settings.local.json",
        "/.claude/worktrees/",
        "/.playwright-mcp/",
    ):
        assert pattern in ignored, pattern


def files_of_the_project() -> list[str]:
    """The patterns of _skip_if_exists in copier.yml: the files that belong to a
    project after its first copy, which an update never overwrites."""
    config = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    return list(config["_skip_if_exists"])


def test_updates_reach_every_file_of_the_blueprint() -> None:
    # Copier matches _skip_if_exists like .gitignore; a pattern without a slash
    # would match at any depth and keep the blueprint's files from their updates.
    skip = files_of_the_project()
    assert "/*.py" in skip
    # The patterns as Copier reads them.
    matcher = pathspec.PathSpec.from_lines("gitignore", skip)
    for owned in (
        "README.md",
        "CHANGELOG.md",
        "mkdocs.yml",
        "docs/index.md",
        "issue_assistant.py",
        "Dockerfile",
        "img/app.svg",
        "tests/test_demo.py",
        "tests/bootstrap.php",
        "custom_components/demo/__init__.py",
        ".github/labels.toml",
        ".github/checks.project.toml",
        "docs/security.md",
        ".github/agents.project.md",
        "scripts/release-assets.sh",
    ):
        assert matcher.match_file(owned), owned
    for updated in (
        *(f".github/{name}" for name in TOOL),
        ".devcontainer/Dockerfile",
        ".github/social-preview/Dockerfile",
        ".github/workflows/ci.yml",
        ".github/workflows/docs.yml",
        ".github/docs-requirements.txt",
        ".github/checks.toml",
        "docs/README.md",
        "scripts/check.sh",
        "scripts/diagrams.sh",
        "scripts/markdownlint.sh",
        "changelog.d/.gitkeep",
        "AGENTS.md",
        "CLAUDE.md",
    ):
        assert not matcher.match_file(updated), updated


def listed_files_of_the_project(agents: str) -> list[str]:
    """The patterns that the list of the files of the project in an AGENTS.md names,
    one per code span, from the line that introduces the list to the next heading."""
    start = agents.index("\nThe files of this project, as `_skip_if_exists`")
    end = agents.index("\n## ", start)
    patterns = []
    for line in agents[start:end].splitlines()[1:]:
        if line.startswith("- **"):
            patterns += re.findall(r"`([^`]+)`", line.split(":** ", 1)[1])
    return patterns


# The commands that set up the tools of each kind of project and run its tests,
# which AGENTS.md names for coding agents.
AGENT_COMMANDS = {
    "home-assistant": [
        "pip install --require-hashes -r requirements-test.txt",
        "coverage run -m pytest && coverage report",
        "`pytest -n logical --maxprocesses=8 --cov` runs them on every core",
    ],
    "nextcloud-app": ["composer install", "vendor/bin/phpunit"],
    "github-action": [
        "pip install --require-hashes -r requirements-dev.txt",
        "coverage run -m pytest && coverage report",
        "`pytest -n logical --maxprocesses=8 --cov` runs them on every core",
    ],
    "python-package": [
        "pip install --require-hashes -r requirements-dev.txt",
        "coverage run -m pytest && coverage report",
        "`pytest -n logical --maxprocesses=8 --cov` runs them on every core",
    ],
    "node-package": [
        "npm ci --ignore-scripts",
        "`npm test`",
        "`npx --no -- biome check --write .`",
    ],
    "chrome-extension": [
        "npm ci --ignore-scripts",
        "`npm test`",
        "`npx --no -- biome check --write .`",
    ],
    "electron-app": [
        "npm ci --ignore-scripts",
        "`npm test`",
        "`npx --no -- biome check --write .`",
        "`npm start`",
        "`node scripts/e2e-app.mjs`",
        "`bash scripts/build-installers.sh`",
    ],
    "cloudflare-worker": [
        "npm ci --ignore-scripts",
        "`npm test`: the tests in workerd",
        "`npx --no -- biome check --write .`",
        "`npm run dev`",
        "`npx wrangler secret put NAME`",
    ],
    "container": ["docker run --rm demo-project:check --self-test"],
    "generic": [
        "The blueprint brings no build and no tests",
        "in `scripts/check-project",
    ],
}


def test_an_import_in_a_test_leaves_no_bytecode_next_to_the_file(
    tmp_path: Path,
) -> None:
    # The tests share the rendered projects, and some import the hooks of a website
    # from there: a __pycache__ beside them would count as a file of the project.
    (tmp_path / "hooks.py").write_text("LOADED = True\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("hooks", tmp_path / "hooks.py")
    assert spec is not None
    assert spec.loader is not None
    hooks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hooks)
    assert hooks.LOADED
    assert not (tmp_path / "__pycache__").exists()


@pytest.mark.parametrize("kind", KINDS)
def test_the_list_of_a_project_names_exactly_the_files_of_the_blueprint(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    owned = ownership.load(project)
    assert owned is not None
    # A file that the project doesn't get leaves no empty line, and the end is a line
    # break as in every other file.
    text = (project / ownership.LIST).read_text(encoding="utf-8")
    assert "\n\n" not in text
    assert text.endswith("\n")
    # The patterns as Copier reads them.
    matcher = pathspec.PathSpec.from_lines("gitignore", files_of_the_project())
    rendered = {
        path.relative_to(project).as_posix()
        for path in project.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(project).parts
    }
    assert owned == {
        path
        for path in rendered
        if path != ".copier-answers.yml"
        and path not in reference.OWNED_EXCEPTIONS
        and not matcher.match_file(path)
    }
    # The list names itself, and what the pull requests of player-switch changed.
    assert {
        ownership.LIST.as_posix(),
        ".github/workflows/lint.yml",
        ".github/workflows/codeql.yml",
        "scripts/check.sh",
        "CONTRIBUTING.md",
    } <= owned
    # The file of a project is on no list, and neither is a workflow of its own.
    assert (
        not {
            "README.md",
            ".github/repository.project.toml",
            ".github/workflows/e2e.yml",
            "scripts/check-project.sh",
        }
        & owned
    )


# In the copy of the mutation tests, the step starts the tool of the project, which is
# the code with the mutants and fails in that process.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("mode", "code", "level"), [("", 0, "notice"), ("fail", 1, "error")]
)
def test_the_step_of_a_project_annotates_what_the_pull_request_changes(
    tmp_path: Path,
    projects: dict[str, Path],
    mode: str,
    code: int,
    level: str,
) -> None:
    # The step as it is, with the command of a project, in a repository whose pull
    # request changes a document and a file of the blueprint and moves another one.
    changes: dict[str, str | None] = {
        "lychee.toml": "changed\n",
        "docs/guide.md": "->docs/moved.md",
        "docs/own.md": "new\n",
    }
    repository = a_pull_request_on_a_newer_main(tmp_path, changes, True).repository
    made = projects["python-package"] / ".github"
    shutil.copytree(made / "blueprint", repository / ".github/blueprint")
    shutil.copy(made / "blueprint.py", repository / ".github/blueprint.py")
    (repository / ownership.UPDATES).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(
        projects["python-package"] / ownership.UPDATES, repository / ownership.UPDATES
    )
    (repository / ownership.LIST).write_text(
        "lychee.toml\ndocs/guide.md\nCHANGELOG.md\n", encoding="utf-8"
    )
    result = workflow_steps.run_step(
        tmp_path,
        "lint.yml",
        "lint",
        "Find the changed files of the blueprint",
        env={
            "BASE_REF": "main",
            "BRANCH": "topic",
            "HEAD_REPO": "o/r",
            "AUTHOR_TYPE": "User",
            "BLUEPRINT_OWNERSHIP": mode,
            "GITHUB_REPOSITORY": "o/r",
        },
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"'},
        workspace=repository,
    )
    assert result.returncode == code, result.stderr
    # Both paths of the move and the changed file, and neither the document of the
    # project nor a file of the blueprint that only main changed.
    assert re.findall(r"^::(\w+) file=([^,]+),", result.stdout, re.MULTILINE) == [
        (level, "docs/guide.md"),
        (level, "lychee.toml"),
    ]


# In the copy of the mutation tests, the step starts the tool of the project, which is
# the code with the mutants and fails in that process.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "end", "heading"),
    [
        ("CONTRIBUTING.md", ownership.RELEASES_END, "## Releases"),
        ("SUPPORT.md", ownership.SUPPORT_END, "## What happens with your issue"),
        ("SUPPORT.md", ownership.ISSUES_END, "## What happens with your issue"),
        ("SECURITY.md", ownership.SECURITY_END, "## What happens next"),
        ("GOVERNANCE.md", ownership.MAINTAINERS_END, "## Maintainers and access"),
        ("GOVERNANCE.md", ownership.DECISIONS_END, "## Reviews"),
        (".gitignore", ownership.IGNORED_END, "/.venv-docs/"),
    ],
)
@pytest.mark.parametrize(
    ("project_part", "code", "level"), [(True, 0, ""), (False, 1, "error")]
)
def test_the_step_of_a_project_leaves_its_part_of_the_guide_alone(
    tmp_path: Path,
    projects: dict[str, Path],
    name: str,
    end: str,
    heading: str,
    project_part: bool,
    code: int,
    level: str,
) -> None:
    # The step as it is, with the command of a project and the guide of a project: a
    # pull request that writes between the two marked lines changes nothing that an
    # update can conflict with, even in the mode that fails.
    made = projects["python-package"]
    repository = tmp_path / "repository"
    repository.mkdir()
    shutil.copytree(made / ".github/blueprint", repository / ".github/blueprint")
    shutil.copy(made / ".github/blueprint.py", repository / ".github/blueprint.py")
    (repository / ownership.UPDATES).parent.mkdir()
    for each in (*ownership.PARTS, ownership.UPDATES.as_posix()):
        shutil.copy(made / each, repository / each)
    guide = (made / name).read_text(encoding="utf-8")

    def git(*arguments: str) -> None:
        identity = ["-c", "user.name=Dev", "-c", "user.email=dev@example.com"]
        subprocess.run(
            ["git", *identity, "-c", "commit.gpgsign=false", *arguments],
            cwd=repository,
            capture_output=True,
            check=True,
        )

    git("init", "--quiet", "--initial-branch=main")
    git("add", "--all")
    git("commit", "--quiet", "-m", "main")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    changed = (
        guide.replace(end, f"Ours.\n{end}")
        if project_part
        else guide.replace(f"{heading}\n", f"{heading}\n\nOurs.\n")
    )
    assert changed != guide
    (repository / name).write_text(changed, encoding="utf-8", newline="\n")
    git("add", "--all")
    git("commit", "--quiet", "-m", "pull request")
    result = workflow_steps.run_step(
        tmp_path,
        "lint.yml",
        "lint",
        "Find the changed files of the blueprint",
        env={
            "BASE_REF": "main",
            "BRANCH": "topic",
            "HEAD_REPO": "o/r",
            "AUTHOR_TYPE": "User",
            "BLUEPRINT_OWNERSHIP": "fail",
            "GITHUB_REPOSITORY": "o/r",
        },
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"'},
        workspace=repository,
    )
    assert result.returncode == code, result.stderr
    annotations = re.findall(r"^::(\w+) file=([^,]+),", result.stdout, re.MULTILINE)
    assert annotations == ([(level, name)] if level else [])


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_tells_coding_agents_its_rules(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    # The commands of the kind of project, and the rules of every pull request.
    for command in (*AGENT_COMMANDS[kind], "bash scripts/check.sh"):
        assert command in agents, command
    for rule in (
        "`git commit -s`",
        # The entry of the changelog is a fragment, which conflicts with no other
        # pull request, and a diagram a picture of its source, never a mermaid block.
        "a new file `changelog.d/<branch>.md`",
        "`python3 .github/blueprint.py fragments`",
        "`docs/diagrams/<name>.mmd`",
        "`bash scripts/diagrams.sh`",
        "Never write a `mermaid` block",
        "Conventional Commit",
        "`fix` and `perf` a patch, `feat` a minor",
        "`Fixes #123`",
        "`--no-verify`",
        "`scripts/check-project.sh`",
        "`.github/repository.project.toml`",
        "`python3 .github/blueprint.py fix run`",
    ):
        assert rule in agents, rule
    # A check of the project's own workflows holds the auto-merge of an update only
    # when it is required, and a required check reports on every pull request: the
    # visual check of homedarts-for-autodarts#845 failed, and the update of Renovate
    # merged all the same (decision 1286).
    for rule in (
        "auto-merge of an update, such as one of Renovate, waits for the required"
        " checks alone",
        "only when `required_checks` of `[branch]` there names it",
        "such a check has to report on every pull request",
        "a check that only reports stays off the list",
    ):
        assert rule in agents, rule
    # The line with which a workflow of the project keeps an issue of its own about
    # its failures is the one that the bot-health bot reads.
    line = "`# bot-health: own-issue`"
    assert line in agents
    assert own_issue(line.strip("`"))
    # A test's own repository leaves the one that runs the tests alone; a generic
    # project has no tests.
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    clear = "`unset $(git rev-parse --local-env-vars)`"
    assert (clear in agents, clear in contributing) == (kind != "generic",) * 2
    # The files of the project are exactly those that an update never overwrites,
    # so that the list for coding agents can't drift from copier.yml.
    listed = listed_files_of_the_project(agents)
    assert sorted(listed) == sorted(files_of_the_project())
    assert len(listed) == len(set(listed))
    # It ends with the notes of the project, which belong to the project.
    assert agents.endswith(
        "## Project notes\n\nSee [.github/agents.project.md](.github/agents.project.md).\n"
    )
    notes = (project / ".github/agents.project.md").read_text(encoding="utf-8")
    assert "Demo Project: A " in notes
    assert "## Where things are" in notes
    # Every link of AGENTS.md to a file of the repository leads to one.
    for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", agents):
        if not link.startswith("https://"):
            assert (project / link).is_file(), link
    # Claude Code reads AGENTS.md and the notes through the imports of CLAUDE.md,
    # each on a line of its own; Codex and GitHub Copilot read AGENTS.md directly.
    claude = (project / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    assert "@AGENTS.md" in claude
    assert "@.github/agents.project.md" in claude


@pytest.mark.parametrize("kind", KINDS)
def test_the_setup_on_windows_fits_the_kind(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    home_assistant = kind == "home-assistant"
    # The lock file of an integration is compiled for Linux: on Windows, pip stops at
    # the winrt-runtime of bleak, and pytest at the fcntl of the runner of Home
    # Assistant; on macOS, pip stops at the pyobjc-core of bleak. So an integration
    # sends Windows to WSL 2 or the dev container and macOS to the dev container, in
    # AGENTS.md and CONTRIBUTING.md alike, and never to Git Bash, which every other
    # kind takes.
    phrases = [
        "Home Assistant runs on Linux and macOS, but",
        "run on Linux alone",
        # The file of the project that decides it, not what a new project finds there.
        "`requirements-test.txt`, as the blueprint compiles it for Linux,",
        "the `winrt-runtime` that bleak needs on Windows",
        "the `pyobjc-core` that it needs on macOS",
        "On macOS, run",
        "imports `fcntl`, a module of Python for Unix alone",
        "pytest-homeassistant imports",
        "WSL 2",
        "in the Linux file system of",
        "`~/demo-project`",
        "`devcontainer up --workspace-folder .`",
        "`devcontainer exec --workspace-folder . bash scripts/check.sh`",
        # A worktree on a drive of Windows names its main checkout by a path that
        # git on Linux can't follow.
        "a worktree that Git for Windows made",
    ]
    if home_assistant:
        pyproject = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
        version = pyproject["tool"]["mypy"]["python_version"]
        phrases.append(f"with Python {version}")
        # The dev container that both name sets up the tools of the checks as it
        # starts, also for the CLI of dev containers.
        container = json.loads(
            (project / ".devcontainer/devcontainer.json").read_text(encoding="utf-8")
        )
        assert container["postCreateCommand"] == "bash .devcontainer/setup.sh"
    for text in (agents, contributing):
        for phrase in phrases:
            assert (phrase in text) == home_assistant, phrase
    assert ("On Windows, run them in Git Bash" in agents) != home_assistant
    # The preview of the website runs on Windows, the strict build of the checks not.
    assert (
        "The preview runs on Windows and macOS that way, but `bash scripts/check.sh`"
        " runs on Linux alone" in contributing
    ) == home_assistant
    launcher = (
        "On Windows, run them in Git Bash, with `py -3` in place of `python3` and"
        " `.venv/Scripts/` in place of `.venv/bin/`."
    )
    assert (launcher in agents) == (kind in ("github-action", "python-package"))
    # The quicker steps of the checks follow either way.
    assert (
        "the quicker steps of the checks:\n\n- `coverage run -m pytest" in agents
    ) == (kind in ("home-assistant", "github-action", "python-package"))


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_changes_an_answer_on_the_release_that_it_is_on(
    projects: dict[str, Path], kind: str
) -> None:
    # A bare copier update brings the latest release as well and asks every question
    # again, and main takes no push: an answer changes as the checklist, app register
    # and the FAQ change it, on the release that _commit names, with every other answer
    # kept, on a branch and in a pull request.
    steps = answer_steps(["copier", "update"], ["--data", "name=value"])
    (command,) = [shlex.join(step) for step in steps if step[0] == "copier"]
    assert command == "copier update --defaults --vcs-ref=:current: --data name=value"
    faq = (ROOT / "docs/faq.md").read_text(encoding="utf-8")
    assert "\n## How do I change an answer later?\n" in faq
    link = (
        "https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/faq.md"
        "#how-do-i-change-an-answer-later"
    )
    project = projects[kind]
    answers = (project / ".copier-answers.yml").read_text(encoding="utf-8")
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    for text in (answers, agents):
        assert f"`{command}`" in text
        assert link in text
        assert "copier update --data" not in text
    # The lines of the comment leave the answers as they are.
    assert load_yaml(answers)["project_type"] == kind


def test_the_blueprint_tells_coding_agents_its_rules() -> None:
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for rule in (
        "bash scripts/check.sh",
        "`pytest -n logical --maxprocesses=8 --cov`",
        "`git commit -s`",
        "a new file `changelog.d/<branch>.md`",
        "`python3 blueprint.py fragments`",
        "`docs/diagrams/<name>.mmd`",
        "`bash scripts/diagrams.sh`",
        "Never write a `mermaid` block",
        "`Fixes #123`",
        "`README.md` and `README.de.md` together",
        "`tests/test_template/`",
        "`_skip_if_exists`",
        "`template/AGENTS.md.jinja`",
        "`git_environment` of `tests/shared.py`",
    ):
        assert rule in agents, rule
    assert agents.endswith(
        "## Project notes\n\nSee [.github/agents.project.md](.github/agents.project.md).\n"
    )
    for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", agents):
        if not link.startswith("https://"):
            assert (ROOT / link).is_file(), link
    notes = (ROOT / ".github/agents.project.md").read_text(encoding="utf-8")
    assert "`docs/diagrams/<name>.mmd`" in notes
    assert "never a `mermaid` block" in notes
    # Its CLAUDE.md is the one of every repository, which test_the_blueprint_
    # follows_its_own_template keeps equal.
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    assert "@AGENTS.md" in claude
    assert "@.github/agents.project.md" in claude


@pytest.mark.parametrize("kind", KINDS)
def test_agents_and_contributors_push_once_and_leave_the_update_to_the_branch_bot(
    projects: dict[str, Path], kind: str
) -> None:
    # Every push starts every check again, and the branch bot brings the pull
    # requests with auto-merge up to date one after the other (decision 0028). The
    # blueprint and every kind of project say so in the same words, to coding agents
    # and to people, so that a change of the rule changes all of them.
    heading = "## Commits and pull requests"
    rules = section_of((ROOT / "AGENTS.md").read_text(encoding="utf-8"), heading)
    workflow = section_of(
        (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8"), "## Workflow"
    )
    steps = re.findall(r"^[578]\. .*$", workflow, re.MULTILINE)
    assert len(steps) == 3
    for rule in (
        "Run `scripts/check.sh`, then push once.",
        "push a second time before the first round of checks has answered only to fix",
        "Turn on auto-merge",
        "leave the update to the branch bot",
        "is not in the bot's line",
        "neither with *Update branch* on GitHub nor with a merge of `main`",
        "yourself only in two cases",
        "in the same push as your fix, with a signed merge commit",
        "never by a rebase through GitHub",
        "the label `merge-conflict`",
        "why GitHub starts no run of the pull request at all",
        "a required check fails and `main` holds its fix",
    ):
        assert rule.lower() in rules.lower(), rule
        assert rule.lower() in "\n".join(steps).lower(), rule
    project = projects[kind]
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert section_of(agents, heading) == rules
    contributing = section_of(
        (project / "CONTRIBUTING.md").read_text(encoding="utf-8"), "## Workflow"
    )
    assert re.findall(r"^[578]\. .*$", contributing, re.MULTILINE) == steps
    # Every kind of project has the bot and the label that the rule names.
    assert (project / ".github/workflows/update-branches.yml").is_file()
    labels = (project / ".github/labels.toml").read_text(encoding="utf-8")
    assert 'name = "merge-conflict"' in labels


def test_copying_runs_no_code_of_the_blueprint() -> None:
    # Without tasks, migrations or Jinja extensions, Copier only renders the template
    # in its sandbox and needs no --trust; docs/security.md promises it.
    config = (ROOT / "copier.yml").read_text(encoding="utf-8")
    for key in ("_tasks", "_migrations", "_jinja_extensions"):
        assert not re.search(rf"^{key}:", config, re.MULTILINE), key


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_documents_its_security_and_its_roles(
    projects: dict[str, Path], kind: str
) -> None:
    def lines(name: str) -> list[str]:
        return (projects[kind] / name).read_text(encoding="utf-8").splitlines()

    security = lines("SECURITY.md")
    for heading in (
        "## Verify a release",
        "## Assurance case",
        "### Threat model",
        "### Trust boundaries",
        "### Secure design principles",
        "### Common weaknesses",
    ):
        assert heading in security, heading
    assert "gh release verify vX.Y.Z --repo Dennis-Otto/demo-project" in security
    # The assurance case leads to the security design of the software, which the
    # project keeps after the first copy.
    assert "(docs/security.md)" in "\n".join(security)
    design = lines("docs/security.md")
    for heading in (
        "## What you can expect",
        "## Trust boundaries",
        "## Threats and countermeasures",
        "## Residual risks",
    ):
        # Every section has its content for the kind of project.
        index = design.index(heading)
        assert design[index + 1] == "", heading
        assert design[index + 2].startswith(("- ", "1. ", "| ")), heading
    governance = lines("GOVERNANCE.md")
    assert "## Roles and responsibilities" in governance
    assert "the bus factor of the project is 1" in "\n".join(governance)
    assert "A successor is planned" in "\n".join(governance)
    contributing = lines("CONTRIBUTING.md")
    assert contributing[contributing.index("## Coding standards") + 2].startswith(
        "- **"
    )
    # A project with code requires tests for every new function and every fix.
    assert ("## Tests" in contributing) == (kind != "generic")


def test_a_release_names_the_files_to_verify(projects: dict[str, Path]) -> None:
    def security(kind: str) -> str:
        return (projects[kind] / "SECURITY.md").read_text(encoding="utf-8")

    assert "gh attestation verify demo_project.zip" in security("home-assistant")
    nextcloud = security("nextcloud-app")
    assert "gh attestation verify demo_project.tar.gz" in nextcloud
    assert "app-certificate-requests/master/demo_project/demo_project.crt" in nextcloud
    # The key that signs the app lives only in signing, never in release (#530).
    assert "is the one secret of the environment `signing`" in nextcloud
    assert "secret of the environment `release`" not in nextcloud
    assert "gh attestation verify ./*.whl" in security("python-package")
    assert "npm audit signatures" in security("node-package")
    assert "oci://ghcr.io/dennis-otto/demo-project:X.Y.Z" in security("container")
    # The zip of a Chrome extension, which its users load by hand and the store gets
    # only after the same check; no other kind verifies its package by the glob ./*.zip.
    extension = security("chrome-extension")
    assert (
        "gh release download vX.Y.Z --repo Dennis-Otto/demo-project --pattern '*.zip'\n"
        "gh attestation verify ./*.zip --repo Dennis-Otto/demo-project"
    ) in extension
    assert "The Chrome Web Store gets exactly this zip" in extension
    for kind in KINDS:
        zipped = "gh attestation verify ./*.zip" in security(kind)
        assert zipped == (kind == "chrome-extension"), kind
    # A project that no registry delivers verifies each asset, those of its own
    # scripts/release-assets.sh too, such as the zip of a browser extension.
    generic = security("generic")
    assert (
        "--pattern 'demo-project.spdx.json'\ngh attestation verify demo-project.spdx.json"
    ) in generic
    # A name in < and > is a redirection of the shell, so no command holds one.
    for kind in KINDS:
        for block in re.findall(r"```sh\n(.*?)```", security(kind), re.DOTALL):
            assert not re.search(r"<\w+>", block), kind
    assert "those that the project builds itself with `scripts/release-assets.sh`" in (
        generic
    )
    assert "the zips and tarballs of that script" in generic
    # Each attestation only of the workflow that builds the release: the isolated
    # build of build-release.yml, and that of build-image.yml for the image, so that
    # one of another workflow of the repository fails.
    for kind in KINDS:
        verify = [
            line
            for line in security(kind).splitlines()
            # Not that of the website, which the Docs workflow signs.
            if line.startswith("gh attestation verify ") and "artifact.tar" not in line
        ]
        assert len(verify) == 1, kind
        workflow = "build-image.yml" if kind == "container" else "build-release.yml"
        # And only of a run for main, the only branch whose runs make releases, on a
        # runner of GitHub, not on a machine that someone else controls.
        for line in verify:
            assert line.endswith(
                " --repo Dennis-Otto/demo-project --signer-workflow"
                f" Dennis-Otto/demo-project/.github/workflows/{workflow}"
                " --source-ref refs/heads/main --deny-self-hosted-runners"
            ), line
        explained = "`--source-ref` only that of a run for `main`" in security(kind)
        assert explained == bool(verify), kind
    # The releases of the blueprint itself are verified the same way.
    assert (
        "--signer-workflow Dennis-Otto/repo-blueprint/.github/workflows/build-release.yml"
        " --source-ref refs/heads/main --deny-self-hosted-runners"
    ) in (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    # The image has the provenance of an isolated build of its own, SLSA Build Level 3
    # like every other asset, and no page of a project claims less (#531).
    for kind in KINDS:
        level = "the image in the registry carries the signed provenance of its own"
        assert (level in security(kind)) == (kind == "container"), kind
        assert "Level 2" not in security(kind), kind
    readme = (projects["container"] / "README.md").read_text(encoding="utf-8")
    assert (
        "gh attestation verify oci://ghcr.io/dennis-otto/demo-project:latest"
        " --repo Dennis-Otto/demo-project --signer-workflow"
        " Dennis-Otto/demo-project/.github/workflows/build-image.yml"
        " --source-ref refs/heads/main --deny-self-hosted-runners\n"
    ) in readme
    assert "SLSA Build Level 3" in readme
    assert "release.yml" not in readme


@pytest.mark.parametrize("kind", KINDS)
def test_a_release_tells_how_to_scan_what_it_ships(
    projects: dict[str, Path], kind: str
) -> None:
    security = (projects[kind] / "SECURITY.md").read_text(encoding="utf-8")
    verify = security[
        security.index("## Verify a release") : security.index("## Assurance case")
    ]
    # The SBOMs and the OpenVEX document under the names that build-release.yml gives
    # them, and the root of the SBOMs by the name of the repository.
    assert (
        "gh release download vX.Y.Z --repo Dennis-Otto/demo-project"
        " --pattern 'demo-project.*.json'\n"
        "grype sbom:demo-project.spdx.json --vex demo-project.openvex.json\n"
    ) in verify
    assert "under the name `demo-project` and the version of the release" in verify
    package = kind in (
        "home-assistant",
        "nextcloud-app",
        "python-package",
        "node-package",
        "chrome-extension",
    )
    assert ("the package that you install" in verify) == package
    assert ("the files of its tag, without those that only" in verify) != package
    assert ("The image carries an SBOM" in verify) == (kind == "container")


@pytest.mark.parametrize("kind", KINDS)
def test_an_existing_repository_takes_no_sample_code(tmp_path: Path, kind: str) -> None:
    # An update would bring the samples back that an adopted repository deleted.
    project = render(
        tmp_path,
        project_name="Demo",
        description="A demo.",
        project_type=kind,
        sample_code=False,
    )
    for sample in (
        "fuzz",
        "docs/index.md",
        "src",
        "test",
        "lib",
        "app",
        "Dockerfile",
        "custom_components",
        "action.yml",
        "extension",
        "store",
        "electron-builder.yml",
        "wrangler.jsonc",
        "demo.py",
        "scripts/screenshots.sh",
        ".github/screenshots-paths.txt",
    ):
        assert not (project / sample).exists(), sample
    # Nor does its guide describe the starter script that it lacks.
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "`scripts/screenshots.sh` renders the social preview" not in contributing
    assert "\n- The screenshot bot (`screenshot-bot.yml`)" in contributing
    # Nor does its social preview, which still shows the drawing of its kind.
    preview = (project / ".github/social-preview.html").read_text(encoding="utf-8")
    assert "data-default-panel" in preview
    assert "screenshots.sh" not in preview
    assert "\n- `.github/screenshots.toml`, which this project adds" in contributing
    # No sample test either: a Nextcloud app gets only the files that its psalm.xml
    # and phpunit.xml name, which belong to the blueprint.
    assert sorted(files_of(project / "tests")) == (
        ["bootstrap.php", "stubs/Emitter.php", "stubs/OC.php"]
        if kind == "nextcloud-app"
        else []
    )
    if kind == "nextcloud-app":
        assert_psalm_and_phpunit_find_every_file_they_name(project)
    assert (project / "scripts/check.sh").exists()
    assert (project / ".github/workflows/ci.yml").exists()
    # The website waits for the pages of the project; the check docs passes until then.
    assert (project / "mkdocs.yml").exists()
    assert "sample_code: false" in (project / ".copier-answers.yml").read_text(
        encoding="utf-8"
    )


def assert_psalm_and_phpunit_find_every_file_they_name(project: Path) -> None:
    # psalm.xml and phpunit.xml belong to the blueprint and reach an app adopted
    # without the sample code as well; psalm stops at a stub it can't find, phpunit
    # at a missing bootstrap, before either looks at the code.
    psalm = ElementTree.parse(project / "psalm.xml").getroot()
    stubs = [
        str(stub.get("name")) for stub in psalm.findall("psalm:stubs/psalm:file", PSALM)
    ]
    bootstrap = str(
        ElementTree.parse(project / "phpunit.xml").getroot().get("bootstrap")
    )
    # The files that the bootstrap loads before the autoloader of Composer.
    loaded = [
        f"tests/{name}"
        for name in re.findall(
            r"^require_once __DIR__ \. '/([^']+)';$",
            (project / bootstrap).read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        if not name.startswith("../vendor/")
    ]
    assert stubs == ["tests/stubs/Emitter.php"]
    assert loaded == ["tests/stubs/Emitter.php", "tests/stubs/OC.php"]
    for name in (*stubs, bootstrap, *loaded):
        assert (project / name).is_file(), name


def test_psalm_and_phpunit_find_every_file_they_name(projects: dict[str, Path]) -> None:
    # With the sample code; test_an_existing_repository_takes_no_sample_code checks
    # the app adopted without it.
    assert_psalm_and_phpunit_find_every_file_they_name(projects["nextcloud-app"])


def test_adopting_a_nextcloud_app_keeps_its_own_tests(tmp_path: Path) -> None:
    # An app adopted before the blueprint brought its bootstrap carries its own;
    # /tests in _skip_if_exists keeps every file of it, and only what is missing
    # comes from the blueprint, on the copy as on every update.
    own = {
        "tests/bootstrap.php": "<?php\n\nrequire_once __DIR__ . '/stubs/Emitter.php';\n",
        "tests/stubs/Emitter.php": "<?php\n\nnamespace OC\\Hooks;\n\ninterface Emitter {\n}\n",
        "tests/Unit/ServiceTest.php": "<?php\n\nfinal class ServiceTest {\n}\n",
    }
    for name, text in own.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")
    render(
        tmp_path,
        overwrite=True,
        project_name="Demo",
        description="A demo.",
        project_type="nextcloud-app",
        sample_code=False,
    )

    for name, text in own.items():
        assert (tmp_path / name).read_text(encoding="utf-8") == text, name
    assert (tmp_path / "tests/stubs/OC.php").is_file()
    assert sorted(files_of(tmp_path / "tests")) == [
        "Unit/ServiceTest.php",
        "bootstrap.php",
        "stubs/Emitter.php",
        "stubs/OC.php",
    ]


def test_the_digest_of_the_issue_assistant_has_its_labels(
    projects: dict[str, Path],
) -> None:
    # The first label of the group is the one that the digest tells the maintainer to add.
    for project in (ROOT, *projects.values()):
        labels = tomllib.loads(
            (project / ".github/labels.toml").read_text(encoding="utf-8")
        )["label"]
        names = [label["name"] for label in labels if label["group"] == "contribution"]
        assert names == ["good first issue", "help wanted"], project


def test_the_check_of_the_issue_assistant_accepts_the_group_contribution() -> None:
    # check of a release before 1.9.0 refuses the group, and it runs from this pin.
    lint = (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    pin = re.search(r"Dennis-Otto/issue-assistant@[0-9a-f]{40} # v(\d+)\.(\d+)\.", lint)
    assert pin is not None
    assert (int(pin[1]), int(pin[2])) >= (1, 9)


def test_a_new_repository_has_nothing_left_to_move(projects: dict[str, Path]) -> None:
    for project in (ROOT, *projects.values()):
        assert not migrate(project, fix=False), project


@pytest.mark.parametrize("kind", KINDS)
def test_the_move_of_the_labels_gives_what_a_new_repository_has(
    projects: dict[str, Path], kind: str
) -> None:
    new = (projects[kind] / ".github/labels.toml").read_text(encoding="utf-8")
    section = re.search(r"# Contribution: .*?(?=# Release: )", new, re.DOTALL)
    assert section is not None
    wanted = re.findall(r"\[\[label\]\]\n(?:.+\n)+", section[0])
    # As a repository has the file up to that release: the labels in the decisions,
    # help wanted first, and no word of the group in the comment at the top.
    old = new.replace(section[0], "")
    old = re.sub(r"#   contribution .*\n", "", old)
    old = old.replace(
        '[[label]]\nname = "no-bot-fixes"',
        "\n".join(reversed(wanted)).replace("contribution", "decision")
        + '\n[[label]]\nname = "no-bot-fixes"',
    )
    assert 'group = "contribution"' not in old
    assert contribution_labels(old) == new


@pytest.mark.parametrize("kind", KINDS)
def test_the_label_no_bot_fixes_comes_where_a_new_repository_has_it(
    projects: dict[str, Path], kind: str
) -> None:
    # As a repository has the file that took release 1.1.0 by an update.
    new = (projects[kind] / ".github/labels.toml").read_text(encoding="utf-8")
    old = new.replace(f"{NO_BOT_FIXES_LABEL}\n\n", "")
    assert old != new
    assert no_bot_fixes_label(old) == new


def test_the_checklist_asks_for_each_tool_that_a_new_repository_allows(
    projects: dict[str, Path],
) -> None:
    # The step of the checklist knows the tools of the blueprint bot that the template
    # allows, since an update leaves the file of the project as it is.
    for project in (ROOT, *projects.values()):
        review = (project / ".github/dependency-review.yml").read_text(encoding="utf-8")
        block = re.search(
            r"  # The tools of the blueprint bot\b.*?\n((?:  - [^\n]*\n)+)",
            review,
            re.DOTALL,
        )
        assert block is not None, project
        assert tuple(re.findall(r"  - (\S+)", block[1])) == BOT_TOOLS, project
        assert bot_tools_allowed(project).done, project


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_blueprints_own_actions_are_those_that_its_workflows_use(
    projects: dict[str, Path], kind: str
) -> None:
    # The review compares namespace and name exactly: each action and reusable
    # workflow of the blueprint that a workflow uses needs its own entry, so that a
    # new one can't come without it.
    root = ROOT if kind == "blueprint" else projects[kind]
    used = {
        f"pkg:githubactions/{found}"
        for text in workflows(root).values()
        for found in re.findall(
            r"^\s*(?:- )?uses: (Dennis-Otto/[^@\s]+)@[0-9a-f]{40}\b", text, re.M
        )
    }
    assert used == set(BLUEPRINT_ACTIONS), kind
    assert len(set(BLUEPRINT_ACTIONS)) == len(BLUEPRINT_ACTIONS)
    # The command reads exactly the entries of the project's own file, as YAML does.
    review = (root / ".github/dependency-review.yml").read_text(encoding="utf-8")
    entries = load_yaml(review)["allow-dependencies-licenses"]
    assert project_entries(review) == entries, kind


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_dependency_review_lets_the_blueprints_own_actions_pass_by_name(
    projects: dict[str, Path], kind: str
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    job = job_in(
        (root / ".github/workflows/quick-checks.yml").read_text("utf-8"),
        "dependency-review",
    )
    names = names_of(job)
    exceptions = step_in(job, "Allow the blueprint's own action and reusable workflows")
    review = step_in(job, "Check dependency changes for known vulnerabilities")
    assert names.index(exceptions["name"]) + 1 == names.index(review["name"])
    assert exceptions["id"] == "exceptions"
    # Only where the review runs, after the checkout. The review's own condition
    # stays as before, so that its line merges beside a pin that a repository moved.
    assert condition_of(exceptions) == (
        "${{ !cancelled() && steps.checkout.outcome == 'success'"
        " && vars.DEPENDENCY_REVIEW != 'off' }}"
    )
    assert steps_using(job, "actions/checkout")[0]["id"] == "checkout"
    assert condition_of(review) == "vars.DEPENDENCY_REVIEW != 'off'"
    assert exceptions["run"].endswith(
        'python3 "$script" dependency-review --output "$GITHUB_OUTPUT"\n'
    )
    # The input takes the place of that one key of the file, every other key stays.
    assert review["with"]["config-file"] == "./.github/dependency-review.yml"
    assert review["with"]["allow-dependencies-licenses"] == (
        "${{ steps.exceptions.outputs.allow-dependencies-licenses }}"
    )


# In the copy of the mutation tests, the step starts the tool of the project, which is
# the code with the mutants and fails in that process.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_step_hands_the_review_the_project_entries_and_the_blueprints(
    tmp_path: Path, projects: dict[str, Path], kind: str
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    done = workflow_steps.run_step(
        tmp_path,
        "quick-checks.yml",
        "dependency-review",
        "Allow the blueprint's own action and reusable workflows",
        root=root,
        workspace=root,
        # The python3 of the runner, as the Python of the tests.
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
    )

    assert done.returncode == 0, done.stderr
    review = (root / ".github/dependency-review.yml").read_text(encoding="utf-8")
    own = load_yaml(review)["allow-dependencies-licenses"]
    assert done.outputs["allow-dependencies-licenses"].split(",") == [
        *own,
        *BLUEPRINT_ACTIONS,
    ]


def test_the_update_of_every_kind_finishes_as_the_fix_bot_does() -> None:
    # The update keeps the files of the project, and the step of scripts/check.sh then
    # asks for what a release moves in them, which the fix bot brings to a real update.
    script = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    update = script.index(
        'copier update --defaults --conflict inline --vcs-ref "$commit"'
    )
    move = script.index('(cd "$PROJECT" && python3 .github/blueprint.py migrate --fix)')
    assert update < move < script.index('git -C "$PROJECT" add --all', update)
    # The guard against a release that removes a file of the blueprint without its
    # entry in MOVED compares the owned.txt of the latest release with the update.
    owned = script.index(
        'git -C "$PROJECT" show HEAD:.github/blueprint/owned.txt > "$RUNNER_TEMP/owned.txt"'
    )
    guard = script.index(
        '(cd "$PROJECT" && python3 .github/blueprint.py migrate --since '
        '"$RUNNER_TEMP/owned.txt")'
    )
    assert owned < update < guard < move


def test_each_removed_file_is_gone_and_its_successor_is_there(
    projects: dict[str, Path],
) -> None:
    # A file of MOVED is one that a release no longer brings to some kind of project,
    # and the file that took its place is there wherever the old one is gone. A file
    # that one kind loses and the others keep is gone only from that kind: the guard
    # of the Variants workflow asks for its entry all the same.
    assert MOVED
    for old, new in MOVED.items():
        gone = [kind for kind in KINDS if not (projects[kind] / old).exists()]
        assert gone, old
        for kind in gone:
            assert new is None or (projects[kind] / new).is_file(), (kind, new)


def test_a_new_repository_names_no_removed_file(projects: dict[str, Path]) -> None:
    for kind in KINDS:
        assert not moved_lines(projects[kind]), kind


def test_the_update_points_the_badge_of_a_removed_workflow_at_its_successor(
    projects: dict[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # As five repositories had their READMEs after release 1.22.0: the badge of Secret
    # scan, which Quick checks replaced. The step Files of the project fails on the
    # update with the entries of MOVED, and the fix bot commits migrate --fix onto it.
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    project = shutil.copytree(projects["generic"], tmp_path / "generic")
    address = f"https://github.com/{OWNER}/demo-project/actions/workflows"
    badge = (
        f"[![Secret scan]({address}/secret-scan.yml/badge.svg)]"
        f"({address}/secret-scan.yml)"
    )
    readme = project / "README.md"
    readme.write_text(f"{readme.read_text(encoding='utf-8')}\n{badge}\n", "utf-8")
    review = project / ".github/dependency-review.yml"
    review.write_text(
        "# Rules of the dependency review (.github/workflows/dependency-review.yml).\n"
        + review.read_text(encoding="utf-8"),
        "utf-8",
    )
    assert cli.main(["migrate"], root=project) == 1
    assert cli.main(["migrate", "--fix"], root=project) == 0
    assert badge.replace("secret-scan", "quick-checks") in readme.read_text("utf-8")
    assert (project / ".github/workflows/quick-checks.yml").is_file()
    # The comment of the project's own configuration stays with a person, and fails
    # nothing.
    assert cli.main(["migrate"], root=project) == 0
    assert ".github/dependency-review.yml:1: names" in capsys.readouterr().out


def test_the_check_moves_what_a_release_moves() -> None:
    for name in ("scripts/check.sh", "template/scripts/check.sh.jinja"):
        script = (ROOT / name).read_text(encoding="utf-8")
        step = script.split('step "Files of the project"\n', 1)[1].split('\nstep "', 1)[
            0
        ]
        assert '"$python" "$tool" migrate\n' in step, name
    checks = tomllib.loads((ROOT / ".github/checks.toml").read_text(encoding="utf-8"))
    assert checks["step"]["Files of the project"]["autofix"] == [
        "{blueprint} migrate --fix"
    ]


def test_the_area_labels_of_pull_requests_exist() -> None:
    labels = tomllib.loads((ROOT / ".github/labels.toml").read_text(encoding="utf-8"))
    defined = {label["name"] for label in labels["label"]}
    rules = (ROOT / ".github/labeler.yml").read_text(encoding="utf-8")
    used = set(re.findall(r'^"([^"]+)":$', rules, re.MULTILINE))
    assert used
    assert used <= defined, used - defined


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_starts_with_area_rules(
    projects: dict[str, Path], kind: str
) -> None:
    rules = (projects[kind] / ".github/labeler.yml").read_text(encoding="utf-8")
    # No areas yet: an empty mapping, which the labeler accepts.
    assert rules.rstrip().endswith("{}")


def test_the_website_of_the_owner_lives_at_the_root(tmp_path: Path) -> None:
    project = render(
        tmp_path,
        project_name="Dennis Otto",
        project_slug="dennis-otto.github.io",
        description="The projects of the owner.",
        project_type="generic",
    )
    config = (project / "mkdocs.yml").read_text(encoding="utf-8")

    assert "\nsite_url: https://dennis-otto.github.io/\n" in config
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert settings["repository"]["homepage"] == "https://dennis-otto.github.io/"
    assert (
        "\nrepo_url: https://github.com/Dennis-Otto/dennis-otto.github.io\n" in config
    )
    # Its footer leads to no website of itself.
    assert footer_of(project) == [
        "https://github.com/Dennis-Otto",
        "https://github.com/sponsors/Dennis-Otto",
    ]


@pytest.mark.parametrize("kind", KINDS)
def test_the_issue_assistant_shows_its_limits_of_the_ai_runs(
    projects: dict[str, Path], kind: str
) -> None:
    # The defaults of the issue assistant since 1.3.0, which config.toml shows, so a
    # maintainer finds them; the blueprint's own config has them too.
    for root in (projects[kind], ROOT):
        config = tomllib.loads(
            (root / ".github/issue-assistant/config.toml").read_text(encoding="utf-8")
        )
        assert config["engine"] == {
            "name": "claude",
            "max_per_day": 20,
            "max_per_author_per_day": 3,
            "release_replies": 2,
        }


@pytest.mark.parametrize("kind", KINDS)
def test_the_ai_reaches_the_hosts_of_its_own_engine_alone(
    projects: dict[str, Path], kind: str
) -> None:
    # A host of another engine is open for nothing, and check of the issue assistant
    # names it.
    for root in (projects[kind], ROOT):
        config = tomllib.loads(
            (root / ".github/issue-assistant/config.toml").read_text(encoding="utf-8")
        )
        text = (root / ".github/egress-firewall.yaml").read_text(encoding="utf-8")
        policy = load_yaml(text)
        assert policy["mode"] == "enforce"
        assert {"api.github.com", "api.anthropic.com"} <= set(policy["allow"])
        assert set(re.findall(r"# Engine (\w+):", text)) == {config["engine"]["name"]}
        assert not {
            "api.openai.com",
            "generativelanguage.googleapis.com",
            "api.githubcopilot.com",
        } & set(policy["allow"])


def test_actionlint_knows_the_next_runner() -> None:
    # A project may test on it before the jobs move, as the Action test of the issue
    # assistant does in a matrix, and actionlint 1.7.12 doesn't know the label yet.
    config = load_yaml((ROOT / ".github/actionlint.yaml").read_text(encoding="utf-8"))
    assert NEXT_RUNNER in config["self-hosted-runner"]["labels"]


@pytest.mark.parametrize("kind", KINDS)
def test_actionlint_ignores_only_the_queue_of_three_workflows(
    projects: dict[str, Path], kind: str
) -> None:
    config = (projects[kind] / ".github/actionlint.yaml").read_text(encoding="utf-8")
    assert config == (ROOT / ".github/actionlint.yaml").read_text(encoding="utf-8")
    # actionlint 1.7.12 doesn't know the queue of a concurrency group: only that
    # message, and only in the workflows that have one. That of the issue assistant has
    # an entry of its own, which install of the issue assistant looks for by its path
    # and would write once more.
    message = {"ignore": ['unexpected key "queue" for "concurrency" section']}
    assert load_yaml(config)["paths"] == {
        ".github/workflows/issue-assistant.yml": message,
        ".github/workflows/{publish-store,release}.yml": message,
    }
    assert {
        path.stem
        for path in (ROOT / ".github/workflows").glob("*.yml")
        if "\n  queue: max\n" in path.read_text(encoding="utf-8")
    } == {"issue-assistant", "publish-store", "release"}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_zizmor_accepts_only_the_comment_trigger_of_the_issue_assistant(
    projects: dict[str, Path], project: str
) -> None:
    # The issue assistant answers a new comment, so it starts on issue_comment, which
    # zizmor reports as a dangerous trigger since its action 0.7.1. It is accepted for
    # that rule and that workflow alone, with the reason in the configuration: the
    # workflow checks out nothing, and its jobs read the comment only as text.
    root = ROOT if project == "blueprint" else projects[project]
    text = (root / ".github/workflows/issue-assistant.yml").read_text(encoding="utf-8")
    assert set(triggers(text)) == {"issues", "issue_comment", "workflow_dispatch"}
    assert triggers(text)["issue_comment"] == ["    types: [created]"]
    assert "actions/checkout" not in text
    zizmor = (root / ".github/zizmor.yml").read_text(encoding="utf-8")
    assert zizmor == (ROOT / ".github/zizmor.yml").read_text(encoding="utf-8")
    rules = load_yaml(zizmor)["rules"]
    accepted = {
        rule
        for rule, found in rules.items()
        if "issue-assistant.yml" in found["ignore"]
    }
    assert accepted == {"dangerous-triggers"}
    assert "issue-assistant.yml" in accepted_dangerous_triggers()


def test_the_issue_forms_point_to_the_documentation(tmp_path: Path) -> None:
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="A project with a website.",
        project_type="generic",
        homepage="https://dennis-otto.github.io/demo-project/",
    )
    config = (project / ".github/ISSUE_TEMPLATE/config.yml").read_text(encoding="utf-8")

    assert config.index("name: Documentation") < config.index(
        "name: Security vulnerability"
    )
    assert "url: https://dennis-otto.github.io/demo-project/" in config


def test_a_designated_successor_continues_the_project(tmp_path: Path) -> None:
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="An app with a successor.",
        project_type="nextcloud-app",
        successor=True,
    )
    governance = (project / "GOVERNANCE.md").read_text(encoding="utf-8")

    assert "GitHub's account successor setting" in governance
    assert "the bus factor of the project is 2" in governance
    assert "don't pass with the repository" in governance
    assert "A successor is planned" not in governance
    assert "bus factor of the project is 1" not in governance


# The criteria of OpenSSF Best Practices, of its levels passing, silver and gold and
# of the OSPS Baseline, as bestpractices.dev knows them; the file names their source.
BEST_PRACTICES: dict[str, dict[str, Any]] = json.loads(
    (ROOT / "blueprint/bestpractices-criteria.json").read_text(encoding="utf-8")
)["criteria"]


# What only a project knows, of its software or of its people, and no file of the
# blueprint can promise: .bestpractices.json leaves it out, so that bestpractices.dev
# keeps the answers that a maintainer gives there. So do the criteria of crypto_.
PROJECT_SPECIFIC = {
    "description_good",
    "interact",
    "documentation_basics",
    "documentation_interface",
    "maintained",
    "report_responses",
    "enhancement_responses",
    "release_notes_vulns",
    "vulnerability_report_response",
    "build",
    "know_secure_design",
    "know_common_errors",
    "test_most",
    "tests_are_added",
    "warnings_strict",
    "vulnerabilities_fixed_60_days",
    "vulnerabilities_critical_fixed",
    "dynamic_analysis_unsafe",
    "dynamic_analysis_enable_assertions",
    "documentation_roadmap",
    "documentation_architecture",
    "documentation_security",
    "documentation_quick_start",
    "documentation_achievements",
    "internationalization",
    "regression_tests_added50",
    "test_statement_coverage80",
    "implement_secure_design",
    "input_validation",
    "hardening",
    "assurance_case",
    # Multi-factor authentication, the user guides, the design, the interfaces, the
    # security assessment and a second person's review.
    "osps_ac_01_01",
    "osps_do_01_01",
    "osps_sa_01_01",
    "osps_sa_02_01",
    "osps_sa_03_01",
    "osps_qa_07_01",
    # The check of the website only reports for now, and the user interface of an app
    # or of the cards of an integration is the project's own.
    "accessibility_best_practices",
    # The other repositories of a project: N/A only when every release builds from
    # this one alone, which only the owner knows.
    "osps_qa_04_01",
    "osps_qa_04_02",
    # A statement in each source file: REUSE.toml gives them for every file at once.
    "copyright_per_file",
    "license_per_file",
    # The coverage that the files of the project ask for, of the code that it measures,
    # and a build that only a project can make reproducible.
    "test_statement_coverage90",
    "test_branch_coverage80",
    "build_reproducible",
    # What only the people of a project can say.
    "security_review",
    "contributors_unassociated",
    "two_person_review",
    "secure_2FA",
}


# Every answer of a repository: none of them can do without these.
GUARANTEED = {
    "contribution",
    "license_location",
    "vulnerability_report_private",
    "static_analysis",
    "dco",
    "governance",
    "signed_releases",
    "version_tags_signed",
    "osps_ac_03_01",
    "osps_ac_03_02",
    "osps_ac_04_02",
    "osps_br_01_03",
    "osps_br_07_01",
    "osps_gv_01_01",
    "osps_le_01_01",
    "osps_le_03_01",
    "osps_qa_03_01",
    "osps_vm_02_01",
    "osps_vm_04_02",
    "osps_vm_06_02",
    # The rules of GOVERNANCE.md and SECURITY.md, and the step Binary files.
    "small_tasks",
    "code_review_standards",
    "osps_ac_02_01",
    "osps_br_07_02",
    "osps_do_06_01",
    "osps_gv_04_01",
    "osps_qa_05_01",
    "osps_qa_05_02",
}


MAX_JUSTIFICATION = 8192


def best_practices(project: Path) -> dict[str, str]:
    """The answers of .bestpractices.json, which may name each field only once."""

    def once_each(pairs: list[tuple[str, str]]) -> dict[str, str]:
        names = [name for name, _ in pairs]
        assert len(names) == len(set(names)), names
        return dict(pairs)

    answers: dict[str, str] = json.loads(
        (project / ".bestpractices.json").read_text(encoding="utf-8"),
        object_pairs_hook=once_each,
    )
    return answers


def proposed_criteria(project: Path, repository: str) -> set[str]:
    """The criteria that the .bestpractices.json of a project answers, once each of
    them is an answer that bestpractices.dev takes and every file that it names, with
    its heading, is there."""
    answers = best_practices(project)
    criteria = {name.rsplit("_", 1)[0] for name in answers}
    assert set(answers) == {
        f"{criterion}_{field}"
        for criterion in criteria
        for field in ("status", "justification")
    }
    assert criteria <= set(BEST_PRACTICES), criteria - set(BEST_PRACTICES)
    assert not criteria & PROJECT_SPECIFIC
    assert not [criterion for criterion in criteria if criterion.startswith("crypto_")]
    files = f"https://github.com/{repository}/blob/main/"
    for criterion in criteria:
        justification = answers[f"{criterion}_justification"]
        assert answers[f"{criterion}_status"] == "Met", criterion
        # The longest justification that bestpractices.dev takes: MAX_TEXT_LENGTH of
        # app/models/project.rb of its badge app.
        assert len(justification) <= MAX_JUSTIFICATION, criterion
        links = re.findall(r"https://\S+", justification)
        if BEST_PRACTICES[criterion]["met_url_required"]:
            assert links, criterion
        for link in links:
            assert link.startswith(f"https://github.com/{repository}"), (
                criterion,
                link,
            )
            if not link.startswith(files):
                continue
            path, _, anchor = link.removeprefix(files).partition("#")
            if not (project / path).is_file() and not anchor:
                # The manifest of an integration, which a rendering without sample
                # code leaves to the project's own code: the step Version of its
                # scripts/check.sh fails without it (issue 1109).
                check = (project / "scripts/check.sh").read_text(encoding="utf-8")
                assert f"\nversion_in {path} '" in check, (criterion, path)
                continue
            assert (project / path).is_file(), (criterion, path)
            if anchor:
                markdown = (project / path).read_text(encoding="utf-8")
                assert anchor in anchors(markdown), (criterion, link)
    return criteria


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_proposes_its_answers_of_openssf_best_practices(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    criteria = proposed_criteria(project, "Dennis-Otto/demo-project")

    assert criteria >= GUARANTEED
    # The test suite of scripts/check.sh, and the manifests of the dependencies.
    tested = kind not in ("generic", "container")
    for criterion in ("test", "automated_integration_testing", "osps_qa_06_01"):
        assert (criterion in criteria) == tested, criterion
    for criterion in ("external_dependencies", "osps_qa_02_01"):
        assert (criterion in criteria) == tested, criterion
    assert ("dynamic_analysis" in criteria) == (
        kind in ("python-package", "github-action")
    )
    # The sites are on GitHub, and only a designated successor continues a project.
    assert {"sites_https", "osps_br_03_01"} <= criteria
    assert not {"access_continuity", "bus_factor"} & criteria
    answers = best_practices(project)
    assert "GitHub Discussions" in answers["discussion_justification"]
    # What osps_ac_04_01 says: every workflow starts with read-only permissions or none.
    for name, workflow in workflows(project).items():
        top = parse(workflow).get("permissions")
        assert top in ({}, "read-all") or (
            isinstance(top, dict) and set(top.values()) == {"read"}
        ), name


# What the answers of each kind say that the files of the kind make true, beyond the
# words of every kind, and which kinds say it: an answer of bestpractices.dev that
# names it would otherwise lose it to the links of the bot (issue 1075).
PYTHON_STACKS = {"home-assistant", "github-action", "python-package"}


WORDS_OF_A_KIND: list[tuple[str, str, set[str]]] = [
    # A Nextcloud app: its signed package, its standards, its tools and its store.
    ("signed_releases", "certificate of the app", {"nextcloud-app"}),
    ("delivery_mitm", "certificate of the app", {"nextcloud-app"}),
    ("osps_br_03_02", "certificate of the app", {"nextcloud-app"}),
    ("coding_standards", "PSR-1 and PSR-2", {"nextcloud-app"}),
    ("coding_standards_enforced", ".php-cs-fixer.dist.php", {"nextcloud-app"}),
    ("coding_standards_enforced", "error level 1 of psalm.xml", {"nextcloud-app"}),
    ("external_dependencies", "appinfo/info.xml", {"nextcloud-app"}),
    ("installation_development_quick", "composer install", {"nextcloud-app"}),
    ("dependency_monitoring", "composer audit", {"nextcloud-app"}),
    ("test", "lib/", {"nextcloud-app"}),
    ("updateable_reused_components", ".nextcloudignore", {"nextcloud-app"}),
    ("sites_password_security", "Nextcloud App Store", {"nextcloud-app"}),
    # A Home Assistant integration: hassfest and HACS, and the oldest Home Assistant.
    ("coding_standards", "hassfest", {"home-assistant"}),
    ("coding_standards_enforced", "hassfest", {"home-assistant"}),
    ("automated_integration_testing", "hassfest", {"home-assistant"}),
    ("automated_integration_testing", "oldest Home Assistant", {"home-assistant"}),
    ("delivery_mitm", "HACS", {"home-assistant"}),
    ("sites_password_security", "HACS", {"home-assistant"}),
    ("installation_development_quick", "requirements-test.txt", {"home-assistant"}),
    # The manifest of the integration, whose packages Home Assistant installs, and the
    # fuzzing of a Python package and an action, beside the tests and checks (issue
    # 1109).
    *(
        (criterion, words, kinds)
        for criterion in ("external_dependencies", "osps_qa_02_01")
        for words, kinds in (
            ("manifest.json lists in requirements", {"home-assistant"}),
            ("requirements-fuzz.in", {"python-package", "github-action"}),
        )
    ),
    # A GitHub Action: the required check that runs it, and the pinned commit.
    ("automated_integration_testing", "action-test.yml", {"github-action"}),
    ("delivery_mitm", "commit hash", {"github-action"}),
    ("osps_br_03_02", "commit hash", {"github-action"}),
    # A Chrome extension: the signature of its store.
    ("signed_releases", "signs every package", {"chrome-extension"}),
    ("delivery_mitm", "signs every package", {"chrome-extension"}),
    # The tools of each stack.
    ("coding_standards", "PEP 8", PYTHON_STACKS),
    ("coding_standards_enforced", "ruff format --check", PYTHON_STACKS),
    (
        "installation_development_quick",
        "requirements-dev.txt",
        PYTHON_STACKS - {"home-assistant"},
    ),
    ("coding_standards", "Biome", set(NODE)),
    ("coding_standards_enforced", "tsconfig.json", set(NODE)),
    ("installation_development_quick", "npm ci --ignore-scripts", set(NODE)),
    ("coding_standards", "hadolint", {"container"}),
    ("coding_standards_enforced", "the CI hadolint", {"container"}),
    # The written policy of the section Tests, which every kind but generic has.
    ("test_policy_mandated", "CONTRIBUTING.md#tests", set(KINDS) - {"generic"}),
    (
        "test_policy_mandated",
        "in the automated test suite",
        set(KINDS) - {"generic"},
    ),
    # The policy of generic, whose CONTRIBUTING.md names no test suite (issue 1092).
    ("test_policy_mandated", "changes need tests,", {"generic"}),
    # What every kind says.
    ("vulnerability_response_process", "credit for the reporter", set(KINDS)),
    ("vulnerability_response_process", "at least every 14 days", set(KINDS)),
    ("signed_releases", "publishes the website signs the provenance", set(KINDS)),
    ("dependency_monitoring", "the dependency review", set(KINDS)),
    ("coding_standards", "ShellCheck for the shell scripts", set(KINDS)),
    ("installation_development_quick", "core.hooksPath .githooks", set(KINDS)),
    # What GOVERNANCE.md, CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md, the settings
    # as code and the Release verification make true for every kind (issue 1087).
    ("governance", "project direction", set(KINDS)),
    ("governance", "least permissions it needs", set(KINDS)),
    ("roles_responsibilities", "which role and which access", set(KINDS)),
    ("code_of_conduct", "private reporting to the maintainer", set(KINDS)),
    ("dco", "part of the required check lint", set(KINDS)),
    # The commits that the check DCO lets through without one (issue 1092).
    ("dco", "a bot's own commits", set(KINDS)),
    ("osps_le_01_01", "a bot's own commits", set(KINDS)),
    # The merge commits, which it doesn't read, such as those of the branch bot.
    ("dco", "other than a merge", set(KINDS)),
    ("osps_le_01_01", "other than a merge", set(KINDS)),
    ("contribution_requirements", "a signature that GitHub verifies", set(KINDS)),
    ("contribution_requirements", "a line under Unreleased", set(KINDS)),
    ("contribution_requirements", "for new functionality", set(KINDS) - {"generic"}),
    ("documentation_current", "true to the latest release", set(KINDS)),
    ("documentation_current", "keeps an issue open", set(KINDS)),
    ("test_policy_mandated", "GOVERNANCE.md asks every contributor", {"generic"}),
    ("version_tags_signed", "the Release verification checks its", set(KINDS)),
    ("signed_releases", "the Release verification checks both", set(KINDS)),
    ("vulnerability_response_process", "a GitHub security advisory", set(KINDS)),
    ("dependency_monitoring", "Dependabot alerts", set(KINDS)),
    ("coding_standards_enforced", "zizmor's audit of the workflows", set(KINDS)),
    ("coding_standards_enforced", "an exception to a rule be rare", set(KINDS)),
    (
        "static_analysis_common_vulnerabilities",
        "after every change of main and every week",
        set(KINDS),
    ),
    ("installation_development_quick", ".venv-docs", set(KINDS)),
    # What the Psalm and the coverage of a Nextcloud app and the builds of the stores
    # check.
    ("static_analysis_common_vulnerabilities", "a header unescaped", {"nextcloud-app"}),
    ("automated_integration_testing", "a line of lib/", {"nextcloud-app"}),
    ("version_unique", "appinfo/info.xml in the signed package", {"nextcloud-app"}),
    ("version_unique", "zip for HACS", {"home-assistant"}),
]


# The words of each answer of issue 1087 beside those of the file that makes them true
# in the rendered project, so that a change of the source fails the answer, and the
# kinds whose answer has the words, as WORDS_OF_A_KIND lists them.
SOURCES_OF_THE_ANSWERS: list[tuple[str, str, str, str]] = [
    ("governance", "project direction", "GOVERNANCE.md", "and project direction."),
    (
        "governance",
        "least permissions it needs",
        "GOVERNANCE.md",
        "Bots do the routine work, each with the least permissions it needs",
    ),
    (
        "roles_responsibilities",
        "which role and which access",
        "GOVERNANCE.md",
        "| Person | Role | Access |",
    ),
    (
        "code_of_conduct",
        "private reporting to the maintainer",
        "CODE_OF_CONDUCT.md",
        "Report behavior that violates this code privately to the maintainer",
    ),
    ("dco", "part of the required check lint", ".github/repository.toml", '"lint",'),
    *(
        (criterion, "a bot's own commits", path, source)
        for criterion in ("dco", "osps_le_01_01")
        for path, source in (
            (
                ".github/workflows/lint.yml",
                'if [[ "$PR_AUTHOR" == *"[bot]" && "$name" == "$PR_AUTHOR" ]]; then',
            ),
            (
                "CONTRIBUTING.md",
                "A bot's own commits in its own pull request, such as an update of a"
                " dependency, of the blueprint or a release, need none, since a bot"
                " can't sign the certificate; the check *DCO* lets only those through,"
                " and reads no merge commit, which only brings the base branch in.",
            ),
        )
    ),
    *(
        (criterion, "other than a merge", path, source)
        for criterion in ("dco", "osps_le_01_01")
        for path, source in (
            (
                ".github/workflows/lint.yml",
                'done < <(git rev-list --reverse --no-merges "origin/$BASE_REF..$HEAD_SHA")',
            ),
            (
                "CONTRIBUTING.md",
                "and reads no merge commit, which only brings the base branch in.",
            ),
        )
    ),
    (
        "test_policy_mandated",
        "changes need tests,",
        "CONTRIBUTING.md",
        "- Changes need tests, and the checks of `scripts/check.sh` pass.",
    ),
    (
        "contribution_requirements",
        "a signature that GitHub verifies",
        "CONTRIBUTING.md",
        "a signature that GitHub verifies, as the rules of `main` require",
    ),
    (
        "contribution_requirements",
        "a line under Unreleased",
        "CONTRIBUTING.md",
        "a line under `## Unreleased` in `CHANGELOG.md` works as well",
    ),
    (
        "contribution_requirements",
        "for new functionality",
        "CONTRIBUTING.md",
        "A bug fix comes with a test that fails without the fix",
    ),
    (
        "documentation_current",
        "true to the latest release",
        "GOVERNANCE.md",
        "the documentation true to the latest release",
    ),
    (
        "documentation_current",
        "keeps an issue open",
        ".github/workflows/links.yml",
        "the weekly run keeps one issue with the broken links open",
    ),
    (
        "test_policy_mandated",
        "GOVERNANCE.md asks every contributor",
        "GOVERNANCE.md",
        "tests for every new function and every fix",
    ),
    (
        "version_tags_signed",
        "the Release verification checks its",
        ".github/workflows/verify-release.yml",
        "verify-tag",
    ),
    (
        "signed_releases",
        "the Release verification checks both",
        ".github/workflows/verify-release.yml",
        "is not signed.",
    ),
    (
        "vulnerability_response_process",
        "a GitHub security advisory",
        "SECURITY.md",
        "in a GitHub security advisory and the release notes",
    ),
    (
        "dependency_monitoring",
        "Dependabot alerts",
        ".github/repository.toml",
        "\ndependabot_alerts = true\n",
    ),
    (
        "coding_standards_enforced",
        "zizmor's audit of the workflows",
        ".github/repository.toml",
        '{ tool = "zizmor", alerts_threshold = "all"',
    ),
    (
        "coding_standards_enforced",
        "an exception to a rule be rare",
        "CONTRIBUTING.md",
        "An exception to a rule is rare",
    ),
    (
        "static_analysis_common_vulnerabilities",
        "after every change of main and every week",
        ".github/workflows/codeql.yml",
        "on:\n  push:\n    branches: [main]\n  pull_request:",
    ),
    (
        "installation_development_quick",
        ".venv-docs",
        "CONTRIBUTING.md",
        ".venv-docs/bin/pip install --require-hashes -r .github/docs-requirements.txt",
    ),
    (
        "static_analysis_common_vulnerabilities",
        "a header unescaped",
        "scripts/check.sh",
        "# or a header unescaped",
    ),
    (
        "automated_integration_testing",
        "a line of lib/",
        "scripts/check.sh",
        'echo "Every line of lib/ is covered."',
    ),
    (
        "version_unique",
        "appinfo/info.xml in the signed package",
        ".github/workflows/build-release.yml",
        "- name: Check the version of the signed Nextcloud app\n"
        "        if: env.PUBLISH_TO == 'nextcloud-appstore'",
    ),
    (
        "version_unique",
        "zip for HACS",
        ".github/workflows/build-release.yml",
        "The zip for HACS has no manifest.json of $domain $VERSION at its root.",
    ),
    *(
        (
            criterion,
            "manifest.json lists in requirements",
            "custom_components/demo_project/manifest.json",
            '"requirements":',
        )
        for criterion in ("external_dependencies", "osps_qa_02_01")
    ),
]


@pytest.mark.parametrize("kind", KINDS)
def test_the_answers_of_openssf_best_practices_say_what_their_files_say(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    answers = best_practices(project)
    listed = {(criterion, words) for criterion, words, _ in WORDS_OF_A_KIND}

    for criterion, words, path, source in SOURCES_OF_THE_ANSWERS:
        assert (criterion, words) in listed, (criterion, words)
        if words in answers.get(f"{criterion}_justification", ""):
            assert source in (project / path).read_text(encoding="utf-8"), (
                criterion,
                path,
            )
    # The file of the website's tools that the quick set-up names is there.
    if ".venv-docs" in answers["installation_development_quick_justification"]:
        assert (project / ".github/docs-requirements.txt").is_file()
    # The direct dependencies are where the answers say: pyproject.toml lists some only
    # with a table [project], and each file of requirements that they name is there
    # (issue 1109).
    for criterion in ("external_dependencies", "osps_qa_02_01"):
        words = answers.get(f"{criterion}_justification", "").rpartition(": ")[0]
        if "pyproject.toml" in words:
            pyproject = tomllib.loads(
                (project / "pyproject.toml").read_text(encoding="utf-8")
            )
            assert "dependencies" in pyproject.get("project", {}), (criterion, kind)
        for name in re.findall(r"requirements-[\w-]+\.(?:in|txt)\b", words):
            assert (project / name).is_file(), (criterion, name)
    # Each answer, with its status, fits into one link of the bot's issue, also where
    # the entry has an answer that the link has to replace.
    for name, justification in answers.items():
        if not name.endswith("_justification"):
            continue
        assert len(justification) < 1000, name
        criterion = name.removesuffix("_justification")
        both = [
            Difference(
                f"{criterion}_{field}", "passing", answers[f"{criterion}_{field}"], "?"
            )
            for field in ("status", "justification")
        ]
        assert len(edit_url("16429", "passing", both)) <= LIMIT, name


@pytest.mark.parametrize("kind", KINDS)
def test_the_answers_of_openssf_best_practices_say_what_each_kind_does(
    projects: dict[str, Path], kind: str
) -> None:
    answers = best_practices(projects[kind])

    for criterion, words, kinds in WORDS_OF_A_KIND:
        answer = answers.get(f"{criterion}_justification", "")
        assert (words in answer) == (kind in kinds), (criterion, words)
    # The strict mode of mypy and the coverage of every line and branch are set by
    # pyproject.toml and package.json, files of the project (decision 0129).
    for answer in answers.values():
        assert "strict mode of mypy" not in answer
        assert "mypy checks in its strict mode" not in answer
        assert "every line and branch" not in answer
        # The check DCO lets a bot's own commits through without a sign-off, and GitHub
        # signs off only what a person commits in its web interface (issue 1092).
        assert "Every commit carries" not in answer
        assert "commits made on github.com" not in answer
    # The page of the security policy shows what the answer of the store says.
    security = (projects[kind] / "SECURITY.md").read_text(encoding="utf-8")
    assert (
        "The Chrome Web Store signs every package that it delivers" in security
    ) == (kind == "chrome-extension")


def test_the_answers_of_openssf_best_practices_follow_those_of_copier(
    tmp_path: Path,
) -> None:
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="A demo.",
        project_type="python-package",
        sample_code=False,
        successor=True,
        discussions=False,
        homepage="http://demo.example",
    )
    criteria = proposed_criteria(project, "Dennis-Otto/demo-project")
    answers = best_practices(project)

    # The project on PyPI doesn't pass with the repository to the successor.
    assert "bus_factor" in criteria
    assert "access_continuity" not in criteria
    # Without the fuzz targets of the samples, nothing says that fuzzing finds anything.
    assert "dynamic_analysis" not in criteria
    # A site of its own, which the blueprint can't vouch for.
    assert not {"sites_https", "sites_password_security", "osps_br_03_01"} & criteria
    assert "Discussions" not in answers["discussion_justification"]
    assert "discussions" not in answers["osps_gv_02_01_justification"]
    assert "from PyPI" in answers["delivery_mitm_justification"]


def test_a_successor_alone_cannot_release_in_a_store(tmp_path: Path) -> None:
    # GOVERNANCE.md says that the entry of the App Store doesn't pass with the
    # repository, so the successor can't release there within a week on their own.
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="A demo.",
        project_type="nextcloud-app",
        successor=True,
    )
    criteria = proposed_criteria(project, "Dennis-Otto/demo-project")

    assert "bus_factor" in criteria
    assert "access_continuity" not in criteria
    answers = best_practices(project)
    assert (
        "Psalm's taint analysis"
        in answers["static_analysis_common_vulnerabilities_justification"]
    )
    assert "who can take the repository over" in answers["bus_factor_justification"]
    governance = (project / "GOVERNANCE.md").read_text(encoding="utf-8")
    assert "the successor can, once GitHub has confirmed it, transfer" in governance


def test_a_successor_continues_a_project_outside_the_stores(tmp_path: Path) -> None:
    # What GOVERNANCE.md says of the successor, the answers say too (issue 1087).
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="A demo.",
        project_type="github-action",
        successor=True,
    )
    criteria = proposed_criteria(project, "Dennis-Otto/demo-project")
    answers = best_practices(project)
    governance = (project / "GOVERNANCE.md").read_text(encoding="utf-8")

    assert {"access_continuity", "bus_factor"} <= criteria
    continuity = answers["access_continuity_justification"]
    assert "should the owner die" in continuity
    assert "or archive it" in continuity
    assert (
        "Should the owner die, the successor can, once GitHub has confirmed it,"
        " transfer the repository to their own account or to an organization and"
        " carry it on there with administrator access, or archive it."
    ) in governance
    # GOVERNANCE.md says that the bots go on only of the project as it runs today.
    assert "bots" not in continuity
    assert "who can take the repository over" in answers["bus_factor_justification"]
    assert "the bus factor of the project is 2" in governance


def package_that_publishes_nowhere(folder: Path, kind: str) -> Path:
    """The project of the kind, as Projects renders it, that answers no."""
    return render(
        folder,
        project_name="Demo Project",
        description=f'A {kind} of the tests, with "quotes" and Ümlauts.',
        project_type=kind,
        publish_package=False,
    )


def what_a_project_says_of_its_delivery(project: Path) -> str:
    return "\n".join(
        (project / name).read_text(encoding="utf-8")
        for name in (
            "README.md",
            "SECURITY.md",
            "GOVERNANCE.md",
            "CONTRIBUTING.md",
            ".bestpractices.json",
        )
    )


@pytest.mark.parametrize(
    ("kind", "registry", "words"),
    [
        (
            "node-package",
            "npm",
            (
                "npm install demo-project",
                "--pattern '*.tgz'",
                "gh attestation verify ./*.tgz",
                "npm audit signatures",
                "the package on npm",
                "from npm",
                "to npm",
                "the package that you install",
            ),
        ),
        (
            "python-package",
            "pypi",
            (
                "pip install demo-project",
                "--pattern '*.whl'",
                "gh attestation verify ./*.whl",
                "the project on PyPI",
                "from PyPI",
                "to PyPI",
                "the package that you install",
            ),
        ),
    ],
)
def test_a_package_that_publishes_nowhere_speaks_of_no_registry(
    tmp_path: Path,
    projects: dict[str, Path],
    kind: str,
    registry: str,
    words: tuple[str, ...],
) -> None:
    # What a repository tells its users follows its real target: a *.tgz that its
    # releases don't have can't be verified (issue 446).
    published = projects[kind]
    nowhere = package_that_publishes_nowhere(tmp_path / "nowhere", kind)

    for word in words:
        assert word in what_a_project_says_of_its_delivery(published), word
        assert word not in what_a_project_says_of_its_delivery(nowhere), word
    # The commands that hold for any asset, as for a project that has no package.
    security = (nowhere / "SECURITY.md").read_text(encoding="utf-8")
    assert ".spdx.json'\ngh attestation verify " in security
    contributing = (nowhere / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "creates the release with its SBOM and signed provenance." in contributing
    # Its social preview installs it from GitHub.
    install = words[0]
    preview = (nowhere / ".github/social-preview.html").read_text(encoding="utf-8")
    assert install in (published / ".github/social-preview.html").read_text(
        encoding="utf-8"
    )
    assert install not in preview
    assert "Dennis-Otto/demo-project</b>" in preview

    # The release and the settings say the same, and the update keeps the answer.
    def settings(project: Path) -> dict[str, Any]:
        text = (project / ".github/repository.toml").read_text(encoding="utf-8")
        return tomllib.loads(text)

    assert settings(published)["variables"]["PUBLISH_TO"] == registry
    assert registry in settings(published)["environments"]
    assert registry in settings(published)["repository"]["topics"]
    assert settings(nowhere)["variables"]["PUBLISH_TO"] == "none"
    assert registry not in settings(nowhere)["environments"]
    assert registry not in settings(nowhere)["repository"]["topics"]
    answers = (nowhere / ".copier-answers.yml").read_text(encoding="utf-8")
    assert load_yaml(answers)["publish_package"] is False


def test_a_python_package_that_publishes_nowhere_says_how_to_install_it(
    tmp_path: Path, projects: dict[str, Path]
) -> None:
    # pip builds it from the tag of a release; no registry has it.
    nowhere = package_that_publishes_nowhere(tmp_path, "python-package")
    install = "pip install git+https://github.com/Dennis-Otto/demo-project@vX.Y.Z\n"
    for project, said in ((nowhere, True), (projects["python-package"], False)):
        readme = (project / "README.md").read_text(encoding="utf-8")
        assert (f"## Installation\n\n```sh\n{install}```\n" in readme) is said
        assert "Describe here how to use the project." not in readme


@pytest.mark.parametrize(
    ("homepage", "package", "project"),
    [
        (
            "https://octo-org.github.io/demo-project/",
            "https://octo-org.github.io/demo-project/",
            "https://octo-org.github.io/demo-project/",
        ),
        (
            "",
            "https://github.com/octo-org/demo-project#readme",
            "https://github.com/octo-org/demo-project",
        ),
    ],
)
def test_npm_and_pypi_link_the_website_of_a_package(
    tmp_path: Path, homepage: str, package: str, project: str
) -> None:
    answers: dict[str, Any] = {
        "owner": "octo-org",
        "project_name": "Demo Project",
        "description": "A demo",
        "homepage": homepage,
    }
    node = render(
        tmp_path / "node", only=["package.json"], project_type="node-package", **answers
    )
    manifest = json.loads((node / "package.json").read_text(encoding="utf-8"))
    assert manifest["homepage"] == package
    python = render(
        tmp_path / "python",
        only=["pyproject.toml"],
        project_type="python-package",
        **answers,
    )
    urls = tomllib.loads((python / "pyproject.toml").read_text(encoding="utf-8"))
    assert urls["project"]["urls"]["Homepage"] == project
    # Beside the website, both name the repository.
    repository = "https://github.com/octo-org/demo-project"
    assert manifest["repository"]["url"] == f"git+{repository}.git"
    assert urls["project"]["urls"]["Repository"] == repository


def test_a_node_package_that_publishes_nowhere_is_private(
    tmp_path: Path, projects: dict[str, Path]
) -> None:
    def manifest(project: Path) -> dict[str, Any]:
        text = (project / "package.json").read_text(encoding="utf-8")
        found: dict[str, Any] = json.loads(text)
        return found

    assert "private" not in manifest(projects["node-package"])
    nowhere = package_that_publishes_nowhere(tmp_path, "node-package")
    assert manifest(nowhere)["private"] is True
    # npm refuses to publish it, not to pack it, which scripts/check.sh does.
    assert "npm pack --dry-run" in (nowhere / "scripts/check.sh").read_text(
        encoding="utf-8"
    )


def test_a_python_package_that_publishes_nowhere_is_one_that_pypi_refuses(
    tmp_path: Path, projects: dict[str, Path]
) -> None:
    def classifiers(project: Path) -> list[str]:
        text = (project / "pyproject.toml").read_text(encoding="utf-8")
        found: list[str] = tomllib.loads(text)["project"]["classifiers"]
        return found

    refused = "Private :: Do Not Upload"
    assert refused not in classifiers(projects["python-package"])
    nowhere = package_that_publishes_nowhere(tmp_path, "python-package")
    assert refused in classifiers(nowhere)


@pytest.mark.parametrize("kind", KINDS)
def test_only_a_package_of_a_registry_answers_whether_it_publishes(
    projects: dict[str, Path], kind: str
) -> None:
    answers = (projects[kind] / ".copier-answers.yml").read_text(encoding="utf-8")
    asked = kind in {"node-package", "python-package"}
    assert load_yaml(answers).get("publish_package") is (True if asked else None)


def test_the_answer_changes_nothing_of_a_kind_that_it_doesnt_ask(
    tmp_path: Path, projects: dict[str, Path]
) -> None:
    # An extension delivers to its store, whatever an answer of another kind says.
    kind = "chrome-extension"
    project = package_that_publishes_nowhere(tmp_path, kind)
    for name in (".github/repository.toml", "SECURITY.md", "package.json"):
        assert (project / name).read_text(encoding="utf-8") == (
            projects[kind] / name
        ).read_text(encoding="utf-8"), name
    assert "publish_package" not in (project / ".copier-answers.yml").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize(
    "name", sorted(path.stem for path in (ROOT / "tests/answers").glob("*.yml"))
)
def test_the_downstream_repositories_propose_their_answers(
    repositories: Mapping[str, Path], name: str
) -> None:
    # The answers of the real repositories, which the Rollout brings the file to:
    # every file and heading that their .bestpractices.json names is there.
    data = ANSWERS[name]
    criteria = proposed_criteria(
        repositories[name], f"{data['owner']}/{data['project_slug']}"
    )

    assert criteria >= GUARANTEED


def test_the_blueprint_proposes_its_own_answers_of_openssf_best_practices() -> None:
    # Its own .bestpractices.json is that of the GitHub Action it is rendered as, which
    # test_the_blueprint_follows_its_own_template keeps equal; its files are its own.
    criteria = proposed_criteria(ROOT, "Dennis-Otto/repo-blueprint")

    assert criteria >= GUARANTEED | {"sites_https", "access_continuity", "test"}


# It runs the copy of blueprint.py in a rendered project, which the mutation tests don't
# change.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_weekly_run_of_links_compares_the_entry_on_bestpractices_dev(
    projects: dict[str, Path], project: str
) -> None:
    # bestpractices.dev never replaces an answer that its entry gives, so a job of the
    # weekly run of Links reads the public entry and keeps the issue with the links
    # that take in a changed answer of .bestpractices.json (decision 1046).
    root = ROOT if project == "blueprint" else projects[project]
    job = job_in(workflows(root)["links.yml"], "best-practices")
    assert job["if"] == (
        "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'"
    )
    # It reads the entry and the issues, writes only the issue and needs no secret.
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    assert "secrets." not in str(job)
    (hardening,) = steps_using(job, "step-security/harden-runner")
    assert hardening["with"]["egress-policy"] == "block"
    assert hardening["with"]["allowed-endpoints"].split() == [
        "api.github.com:443",
        "github.com:443",
        "www.bestpractices.dev:443",
    ]
    script = script_of(
        job, "Compare the entry on bestpractices.dev with .bestpractices.json"
    )
    assert 'python3 "$script" --repo "$GITHUB_REPOSITORY" best-practices' in script
    if project == "blueprint":
        return
    # Every repository has the criteria of each level, which the bot reads.
    assert (root / ".github/blueprint/bestpractices-criteria.json").read_bytes() == (
        ROOT / "blueprint/bestpractices-criteria.json"
    ).read_bytes()
    # A new repository shows no badge yet: its own copy of the bot asks nothing.
    done = subprocess.run(
        [sys.executable, ".github/blueprint.py", "--repo", "o/r", "best-practices"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert done.stdout.splitlines()[-1] == (
        "The README shows no badge of bestpractices.dev: nothing to compare."
    )


# It runs the copy of blueprint.py in a rendered project, which the mutation tests don't
# change.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_has_a_file_of_its_own_answers_of_bestpractices_dev(
    projects: dict[str, Path], kind: str
) -> None:
    # .bestpractices.json belongs to the blueprint, which renders it anew with every
    # update: an answer that only the repository can give goes into a file of the
    # project, which each kind gets with its comment alone (decision 1088).
    project = projects[kind]
    own = (project / PROJECT_ANSWERS).read_text(encoding="utf-8")
    assert own == (ROOT / "template" / PROJECT_ANSWERS).read_text(encoding="utf-8")
    assert tomllib.loads(own) == {}
    assert "never into .bestpractices.json" not in own
    assert (
        "Never change that file: an\n# answer of this repository alone goes here"
        in (own)
    )
    # The step of scripts/check.sh passes on it, with the repository's own copy of
    # blueprint.py.
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    assert 'step "Answers for bestpractices.dev"' in check
    assert '"$python" "$tool" best-practices --verify\n' in check
    done = subprocess.run(
        [sys.executable, ".github/blueprint.py", "best-practices", "--verify"],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert done.stdout.splitlines()[-1] == (
        f"{PROJECT_ANSWERS} gives no answer of its own: the answers are those of "
        ".bestpractices.json."
    )
    # A file of the project: no update overwrites it, a pull request that changes it
    # gets no notice, and AGENTS.md lists it and says what goes there.
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert ".bestpractices.json" in owned.splitlines()
    assert PROJECT_ANSWERS not in owned.splitlines()
    assert pathspec.PathSpec.from_lines("gitignore", files_of_the_project()).match_file(
        PROJECT_ANSWERS
    )
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert PROJECT_ANSWERS in listed_files_of_the_project(agents)
    assert f"go into `{PROJECT_ANSWERS}`, never into `.bestpractices.json`" in agents


def test_an_update_keeps_the_answers_of_the_repository_for_bestpractices_dev(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    releases = GuideReleases(tmp_path, monkeypatch)
    template = releases.blueprint / "template" / PROJECT_ANSWERS
    template.parent.mkdir()
    shutil.copy(ROOT / "template" / PROJECT_ANSWERS, template)
    releases.release("v1.0.0", releases.current)
    releases.copy("v1.0.0", "generic")
    own = releases.project / PROJECT_ANSWERS
    answered = own.read_text(encoding="utf-8") + (
        '\n[security_review]\nstatus = "Met"\njustification = "A review of 2026."\n'
    )
    own.write_text(answered, encoding="utf-8", newline="\n")
    releases.commit(releases.project)

    # A release that changes the comment of the file reaches only new repositories.
    template.write_text(
        template.read_text(encoding="utf-8") + "# A new line of the blueprint.\n",
        encoding="utf-8",
        newline="\n",
    )
    releases.release("v2.0.0", releases.current)
    releases.update("v2.0.0")

    assert own.read_text(encoding="utf-8") == answered


@pytest.mark.parametrize("kind", KINDS)
def test_releases_are_announced_in_the_discussions(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    for form in ("q-a.yml", "ideas.yml"):
        assert (project / ".github/DISCUSSION_TEMPLATE" / form).is_file(), form
    release = workflows(project)["release.yml"]
    publish = job_in(release, "publish")
    assert publish["permissions"]["discussions"] == "write"
    # Only a release for everybody, not a prerelease, is announced.
    script = script_of(publish, "Make the complete release public")
    assert script.index("exit 0") < script.index(
        "announce=(--discussion-category Announcements)"
    )
    assert "has_discussions = true" in (project / ".github/repository.toml").read_text(
        encoding="utf-8"
    )


def test_a_project_without_discussions(tmp_path: Path) -> None:
    project = render(
        tmp_path,
        project_name="Demo",
        description="A demo.",
        project_type="generic",
        discussions=False,
    )

    assert not (project / ".github/DISCUSSION_TEMPLATE").exists()
    assert "discussions" not in (project / "SUPPORT.md").read_text(encoding="utf-8")
    assert "has_discussions = false" in (project / ".github/repository.toml").read_text(
        encoding="utf-8"
    )


def test_a_nextcloud_app_covers_every_line(projects: dict[str, Path]) -> None:
    project = projects["nextcloud-app"]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    assert "--coverage-cobertura build/coverage.xml" in check
    assert '["line-rate"]' in check
    assert "<directory>lib</directory>" in (project / "phpunit.xml").read_text(
        encoding="utf-8"
    )
    ci = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    assert "coverage: pcov" in ci
