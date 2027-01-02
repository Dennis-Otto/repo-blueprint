"""Tests of the template: tools."""

from __future__ import annotations

import ast
import configparser
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shared import (
    git_environment,
    set_up_of,
)
from shell import BASH
from workflow_steps import (
    condition_of,
    job_in,
    parse,
    step_in,
)

from blueprint import (
    bootstrap,
    ownership,
)
from blueprint.best_practices import (
    repository_license,
)
from blueprint.locks import PATTERN as LOCK_FILES
from test_template.rendering import (
    HADOLINT,
    IDENTITY,
    KINDS,
    NODE,
    NPM,
    ROOT,
    TOOL,
    answers_of,
    biome_of,
    fields_of,
    path_without,
    paths_of,
    render,
    run_the_steps,
    runs_for,
    step_named,
    steps_using,
    text_files,
    without_bytecode_prefix,
    workflows,
)


def test_the_blueprint_follows_its_own_template(tmp_path: Path) -> None:
    project = render(
        tmp_path,
        project_name="Repo Blueprint",
        project_slug="repo-blueprint",
        description="Copier template for self-maintaining GitHub repos (Home Assistant/HACS, Nextcloud apps, GitHub Actions, Python, Node/TypeScript, Chrome extensions, Cloudflare Workers, containers): CI, signed SLSA L3 releases, Renovate, OpenSSF Scorecard, settings as code, and a bot that rolls out every template update.",
        project_type="github-action",
        python_package="blueprint",
        license="MIT-0",
        # The year of the first release, which the license keeps. The default is the
        # year of today, with which this test failed from the first of January on.
        copyright="2026 Dennis Otto",
        successor=True,
        homepage="https://dennis-otto.github.io/repo-blueprint/",
    )
    for name in (
        ".bestpractices.json",
        ".editorconfig",
        ".gitattributes",
        ".gitignore",
        "CLAUDE.md",
        "CODE_OF_CONDUCT.md",
        "GOVERNANCE.md",
        "LICENSE",
        "SECURITY.md",
        "SUPPORT.md",
        "release-please-config.json",
        "scripts/check.sh",
        "scripts/diagrams.sh",
        "scripts/markdownlint.sh",
        ".github/FUNDING.yml",
        ".github/findings.toml",
        ".github/checks.toml",
        ".github/pull_request_template.md",
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/DISCUSSION_TEMPLATE/q-a.yml",
        ".github/DISCUSSION_TEMPLATE/ideas.yml",
        ".github/social-preview/Dockerfile",
        ".github/actionlint.yaml",
        ".github/egress-firewall.yaml",
        ".github/markdownlint.jsonc",
        ".github/prose/cspell.json",
        ".github/prose/package.json",
        ".github/prose/package-lock.json",
        ".github/a11y/check.mjs",
        ".github/a11y/package.json",
        ".github/a11y/package-lock.json",
        ".github/mkdocs-blueprint.css",
        ".github/mkdocs-blueprint-fonts.css",
        ".github/mkdocs-blueprint-pins.toml",
        ".github/mkdocs-blueprint.js",
        ".github/cspell-words.txt",
        ".vale.ini",
        ".github/sign-tag.sh",
        ".github/download.sh",
        ".github/gitleaks.sh",
        ".github/lychee.sh",
        ".github/renovate-blueprint.json5",
        ".github/mkdocs-blueprint.yml",
        ".github/mkdocs_blueprint.py",
        ".github/github_anchors.py",
        ".markdownlint-cli2.jsonc",
        ".markdownlint.jsonc",
        ".devcontainer/devcontainer.json",
        ".devcontainer/devcontainer-lock.json",
        ".devcontainer/Dockerfile",
        ".devcontainer/setup.sh",
    ):
        own = (ROOT / name).read_text(encoding="utf-8")
        if name == ".devcontainer/setup.sh":
            # The blueprint keeps the tools of the website in stacks/docs/, from where
            # every repository gets them as .github/docs-requirements.txt, and
            # ShellCheck in stacks/devcontainer/, which every repository gets as
            # .devcontainer/shellcheck-requirements.txt.
            own = own.replace(
                "stacks/docs/requirements-docs.txt", ".github/docs-requirements.txt"
            ).replace(
                "stacks/devcontainer/requirements.txt",
                ".devcontainer/shellcheck-requirements.txt",
            )
        if name == "SECURITY.md":
            own = as_an_action(own)
        if name == ".bestpractices.json":
            own = answers_of_an_action(own)
        if name == ".github/renovate-blueprint.json5":
            # The blueprint runs its blueprint.py from its root, where every
            # repository has it as .github/blueprint.py.
            for command in ("locks --refresh", "npm-overrides --fix"):
                own = own.replace(
                    f"python3 blueprint.py {command}",
                    f"python3 .github/blueprint.py {command}",
                )
        rendered = (project / name).read_text(encoding="utf-8")
        if name == ".github/ISSUE_TEMPLATE/feature_request.yml":
            # A project adds its areas to both forms, so that an idea gets the label of
            # its area as a bug does.
            areas = fields_of((ROOT / name).with_name("bug_report.yml"))["Area"]
            options = areas["attributes"]["options"]
            assert options[-2:] == ["Documentation", "Other"]
            rendered = rendered.replace(
                "        - Documentation\n        - Other\n",
                "".join(f"        - {area}\n" for area in options),
            )
        assert own == rendered, name


def as_an_action(security: str) -> str:
    """The security policy of the blueprint as that of the GitHub Action it is
    rendered as: the blueprint is a template, so a repository made from it receives a
    fix with its blueprint bot, which verifies the signed tag of a release, where users
    of an action pin a commit."""
    security, supported = re.subn(
        r"A repository made from the blueprint receives a fix .*",
        "Repositories that use the action pin its commit hash; merge the update pull"
        " request of Dependabot or Renovate for a new release to receive a fix.",
        security,
    )
    security, verified = re.subn(
        r"Copier renders a repository from the tag of a release.*?\n```\n",
        "Repositories that use the action pin the commit hash of a release;"
        " `gh release verify` shows which commit the tag of a release stands for.\n",
        security,
        flags=re.DOTALL,
    )
    # The Dashboard workflow publishes the website of the blueprint, with the
    # dashboard, where the Docs workflow publishes that of every other repository.
    security, website = re.subn(
        r"(## Verify the website\n.*?)(?=\n## )",
        lambda section: (
            section[1]
            .replace("The Dashboard workflow", "The Docs workflow")
            .replace("/.github/workflows/dashboard.yml", "/.github/workflows/docs.yml")
        ),
        security,
        flags=re.DOTALL,
    )
    assert (supported, verified, website) == (1, 1, 1)
    return security


def answers_of_an_action(answers: str) -> str:
    """The answers of OpenSSF Best Practices of the blueprint as those of the GitHub
    Action it is rendered as: the blueprint has no action.yml, and its Action test
    workflow runs only by hand, so its own answers say how a repository receives it
    and what tests every kind of project, where an action says how it is pinned and
    that its required check runs it."""
    files = "https://github.com/Dennis-Otto/repo-blueprint/blob/main/"
    delivered = (
        ", where Copier renders a repository from the tag of a release, which the"
        " blueprint bot of each repository verifies before every update",
        ", where the README asks each repository that uses the action to pin the"
        " commit hash of a release",
    )
    tested = (
        "; the Variants workflow renders every kind of project and runs its checks"
        f" with their real tools: {files}.github/workflows/variants.yml",
        "; the required check action, of the Action test workflow, runs the action"
        f" itself: {files}.github/workflows/action-test.yml",
    )
    counts: dict[str, int] = {}
    for criterion, (blueprint, action) in {
        "delivery_mitm": delivered,
        "osps_br_03_02": delivered,
        "automated_integration_testing": tested,
    }.items():
        answers, counts[criterion] = re.subn(
            rf'("{criterion}_justification": "[^"\n]*){re.escape(blueprint)}',
            r"\g<1>" + action,
            answers,
        )
    assert set(counts.values()) == {1}, counts
    return answers


@pytest.mark.parametrize("kind", ["python-package", "github-action"])
def test_python_projects_are_fuzzed(projects: dict[str, Path], kind: str) -> None:
    project = projects[kind]

    assert (project / "fuzz/fuzz_demo_project.py").read_text(encoding="utf-8").count(
        "import atheris"
    ) == 1
    assert "atheris==" in (project / "requirements-fuzz.txt").read_text(
        encoding="utf-8"
    )
    assert "FuzzingID" not in (project / ".github/findings.toml").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_gets_the_settings_tool(
    projects: dict[str, Path], kind: str
) -> None:
    github = projects[kind] / ".github"
    copies = sorted(
        path.relative_to(github).as_posix()
        for path in [github / "blueprint.py", *(github / "blueprint").iterdir()]
        # The list of the files of the blueprint is no part of the tool: it is data of
        # this kind of project, not a copy of a file of the blueprint.
        if path.is_file() and path != projects[kind] / ownership.LIST
    )

    assert copies == TOOL
    for name in TOOL:
        copy = (github / name).read_text(encoding="utf-8")
        assert copy == (ROOT / name).read_text(encoding="utf-8"), name


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("kind", KINDS)
def test_the_settings_tool_runs_in_every_repository(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    # On a copy, and without the folder for bytecode of the run, so that a tool that
    # wrote __pycache__ would write it here, and not into the project of every test.
    project = shutil.copytree(projects[kind], tmp_path / kind)
    # As the workflows run it: the script imports the package next to it.
    result = subprocess.run(
        [sys.executable, ".github/blueprint.py", "--help"],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        env=without_bytecode_prefix(os.environ),
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("usage: blueprint.py")
    assert "The settings of a repository as code" in result.stdout
    # Every copy brings create and its preflight alone, for the folder that copier
    # copy wrote, adopt for an existing repository that it wrote into, and what
    # registers its release app after them.
    persons = result.stdout.partition("\nsteps of the bots")[0]
    for name in ("app", "create", "doctor", "adopt"):
        assert f"\n  {name} " in persons
    # Its files are the same in every kind, as the test above compares them, so one
    # kind stands for all with the commands that need a process of their own.
    for action in ("register", "connect") if kind == "generic" else ():
        command = subprocess.run(
            [sys.executable, ".github/blueprint.py", "app", action, "--help"],
            cwd=project,
            capture_output=True,
            encoding="utf-8",
            env=without_bytecode_prefix(os.environ),
            check=False,
        )
        assert command.returncode == 0, command.stderr
        assert "--no-update" in command.stdout
    # Like the single file it was, the tool leaves no __pycache__ in the repository.
    assert not (project / ".github/blueprint/__pycache__").exists()


# On a copy of the tool, as the test above runs it: its Python knows nothing of the
# switch of mutmut.
@pytest.mark.mutation_unsafe
def test_the_settings_tool_keeps_bytecode_only_in_the_folder_that_the_machine_names(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    project = shutil.copytree(projects["generic"], tmp_path / "generic")
    folder = tmp_path / "bytecode"
    command = [sys.executable, ".github/blueprint.py", "--help"]
    environment = {
        **without_bytecode_prefix(os.environ),
        "PYTHONPYCACHEPREFIX": str(folder),
    }

    subprocess.run(
        command, cwd=project, env=environment, check=True, capture_output=True
    )
    written = {path: path.stat().st_mtime_ns for path in folder.rglob("cli.*.pyc")}
    assert len(written) == 1
    subprocess.run(
        command, cwd=project, env=environment, check=True, capture_output=True
    )

    # The second start reads what the first one wrote, and compiles nothing.
    assert {path: path.stat().st_mtime_ns for path in written} == written
    assert not (project / ".github/blueprint/__pycache__").exists()


def test_the_settings_tool_keeps_the_ruff_settings_of_the_blueprint() -> None:
    # Ruff uses the closest configuration of each file and no other: in a repository,
    # .github/blueprint/ keeps these settings, not those of the project.
    own = tomllib.loads((ROOT / "blueprint/ruff.toml").read_text(encoding="utf-8"))
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert own.pop("src") == [".."]
    assert own == pyproject["tool"]["ruff"]


def python_of_the_blueprint(project: Path) -> list[str]:
    """The Python files of the blueprint in a project, as its owned.txt lists them."""
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    return [
        path
        for path in owned.splitlines()
        if path.endswith(".py") and (project / path).is_file()
    ]


def ruff(project: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """The Ruff of the blueprint in the project, as its own check runs it."""
    return subprocess.run(
        [sys.executable, "-m", "ruff", *arguments],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


@pytest.mark.parametrize("kind", KINDS)
def test_the_lint_takes_the_ruff_with_which_the_blueprint_checks_its_code(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    lock = (project / ".github/ruff-requirements.txt").read_text(encoding="utf-8")
    development = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    # The entry of Ruff of requirements-dev.txt, with each of its hashes, and nothing
    # else: Ruff needs no other package.
    entry = re.search(
        r"^ruff==\S+ \\\n(?:    --hash=\S+ \\\n)*    --hash=\S+\n", development, re.M
    )
    assert entry
    assert lock.endswith(f"/repo-blueprint\n{entry[0]}")
    assert [line for line in lock.splitlines() if not line.startswith("#")] == entry[
        0
    ].splitlines()
    assert lock.count("--hash=sha256:") > 10
    # Renovate of the project leaves it alone: it is no lock file of pip-compile,
    # whose name begins with requirements, and pip_requirements is off.
    assert not LOCK_FILES.search(".github/ruff-requirements.txt")
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert ".github/ruff-requirements.txt\n" in owned
    # The step takes the settings of .github/blueprint/, those of the blueprint.
    assert (project / ".github/blueprint/ruff.toml").read_text(encoding="utf-8") == (
        ROOT / "blueprint/ruff.toml"
    ).read_text(encoding="utf-8")
    assert python_of_the_blueprint(project)[0] == ".github/blueprint.py"
    assert ".github/blueprint/cli.py" in python_of_the_blueprint(project)
    # Only a Python project has a Ruff of its own, with the settings of pyproject.toml.
    python = kind in {"home-assistant", "github-action", "python-package"}
    assert (project / ".github/ruff.toml").is_file() == python
    assert (".github/ruff.toml\n" in owned) == python


@pytest.mark.parametrize("kind", ["home-assistant", "github-action", "python-package"])
def test_the_ruff_of_a_project_leaves_out_the_code_of_the_blueprint(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    project = projects[kind]
    blueprint = python_of_the_blueprint(project)
    assert len(blueprint) > 40

    def checked(*arguments: str) -> set[str]:
        done = ruff(project, "check", "--no-cache", "--show-files", *arguments)
        assert done.returncode == 0, done.stdout + done.stderr
        root = project.resolve()
        return {
            Path(line).resolve().relative_to(root).as_posix()
            for line in done.stdout.splitlines()
            if line.strip()
        }

    # The Ruff of check.sh, on every file of the project, which the code of its kind
    # needs, and none of the blueprint.
    found = checked(".")
    assert not found & set(blueprint)
    assert any(path.startswith("tests/") for path in found) or kind == "github-action"
    assert ".github/ruff.toml" in found
    # Those in .github/ itself also by the paths that a hook of pre-commit names; for
    # a file in .github/blueprint/, Ruff takes the settings of the blueprint there, so
    # a hook leaves the folder out by its own pattern.
    assert checked("--force-exclude", *blueprint) == {
        path for path in blueprint if path.startswith(".github/blueprint/")
    }
    # A file of the project's own in .github/ keeps the settings of pyproject.toml,
    # with the root of the repository as the source of its first-party modules, and
    # the cache of Ruff stays at the root.
    copy = tmp_path / "project"
    shutil.copytree(project / ".github", copy / ".github")
    shutil.copy(project / "pyproject.toml", copy)
    (copy / "mine").mkdir()
    (copy / "mine/__init__.py").write_text("", encoding="utf-8")
    (copy / ".github/scripts").mkdir()
    (copy / ".github/scripts/own.py").write_text(
        "import json\n\nimport yaml\n\nimport mine\n\nprint(json, yaml, mine)\n",
        encoding="utf-8",
    )
    # Code of the blueprint that the Ruff of the blueprint would fail on: the Ruff of
    # the project checks neither its format nor its rules.
    planted = "import os\nx=1\n"
    for path in blueprint:
        (copy / path).write_text(planted, encoding="utf-8")
    done = ruff(copy, "check", ".")
    assert done.returncode == 0, done.stdout + done.stderr
    done = ruff(copy, "format", "--check", ".")
    assert done.returncode == 0, done.stdout + done.stderr
    (copy / ".github/scripts/own.py").write_text("import os\n", encoding="utf-8")
    done = ruff(copy, "check", "--output-format=concise", ".")
    assert done.returncode == 1
    assert "own.py:1:8: F401" in done.stdout
    assert (copy / ".ruff_cache").is_dir()
    assert not (copy / ".github/.ruff_cache").exists()


# The step that checks the code of the blueprint with the tools of the blueprint, each
# part where its lock is: Ruff in every kind of project, Biome in a Node project.
BLUEPRINT_CODE = "Lint the code of the blueprint"


def after_the_checkout_with(*locks: str) -> str:
    """The condition of a step of lint that runs once the checkout has the locks."""
    files = ", ".join(f"'{lock}'" for lock in locks)
    return (
        "${{ !cancelled() && steps.checkout.outcome == 'success' &&"
        f" hashFiles({files}) != '' }}}}"
    )


def ruff_of_this_run(calls: Path) -> str:
    """A uv that makes the folder of a virtual environment whose Ruff is the one of
    this run, and writes each call into calls."""
    return f"""echo "uv $*" >> "{calls.as_posix()}"
if [[ "$1" == venv ]]; then
  mkdir -p "$3/bin"
  printf '#!/usr/bin/env bash\\nexec "%s" -m ruff "$@"\\n' "{Path(sys.executable).as_posix()}" > "$3/bin/ruff"
  chmod +x "$3/bin/ruff"
fi
"""


def test_the_lint_checks_the_code_of_the_blueprint_where_it_has_a_lock() -> None:
    found = workflow_steps.step("lint.yml", "lint", BLUEPRINT_CODE)
    ruff = ".github/ruff-requirements.txt"
    biome = ".github/biome-package-lock.json"
    assert found["if"] == after_the_checkout_with(ruff, biome)
    assert found["id"] == "blueprint-code"
    # The tools of each part come only where its lock is, before the step.
    steps = workflow_steps.job("lint.yml", "lint")["steps"]
    uv, node = steps[steps.index(found) - 2 : steps.index(found)]
    assert uv["uses"].startswith("astral-sh/setup-uv@")
    assert uv["if"] == after_the_checkout_with(ruff)
    assert node["uses"].startswith("actions/setup-node@")
    assert node["if"] == after_the_checkout_with(biome)
    assert node["with"] == {"node-version": 24}
    # Each part runs only where its lock is.
    assert f"if [[ -f {ruff} ]]; then" in found["run"]
    assert f"if [[ -f {biome} ]]; then" in found["run"]


# In the copy of the mutation tests, Ruff finds more in the mutants of a function.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("finding", [False, True])
def test_the_lint_checks_the_code_of_the_blueprint_with_its_ruff(
    projects: dict[str, Path], tmp_path: Path, finding: bool
) -> None:
    # Every kind of project, which each has the code of the blueprint: a Nextcloud app
    # without a Ruff of its own as well.
    workspace = tmp_path / "workspace"
    shutil.copytree(projects["nextcloud-app"] / ".github", workspace / ".github")
    if finding:
        cli = workspace / ".github/blueprint/cli.py"
        code = cli.read_text(encoding="utf-8")
        line = code.count("\n") + 4
        cli.write_text(
            f"{code}\n\ndef planted() -> None:\n    unused = 1\n", encoding="utf-8"
        )
    calls = tmp_path / "calls"
    calls.touch()
    # A Nextcloud app has no Biome of the blueprint, so only Ruff runs.
    assert not (workspace / ".github/biome-package-lock.json").exists()

    done = workflow_steps.run_step(
        tmp_path,
        "lint.yml",
        "lint",
        BLUEPRINT_CODE,
        stubs={"uv": ruff_of_this_run(calls)},
        workspace=workspace,
    )

    runner = (tmp_path / "runner").as_posix()
    assert calls.read_text(encoding="utf-8").splitlines() == [
        f"uv venv --quiet {runner}/ruff",
        f"uv pip install --quiet --python {runner}/ruff --require-hashes"
        " -r .github/ruff-requirements.txt",
    ]
    if finding:
        assert done.returncode == 1
        log = done.stdout.replace("\\", "/")
        assert "::error title=ruff (F841),file=" in log
        assert f".github/blueprint/cli.py,line={line}," in log
        # The format of the code is the blueprint's, so only the rule fails.
        assert "+++ " not in log
        return
    assert done.returncode == 0, done.stdout + done.stderr
    count = len(python_of_the_blueprint(workspace))
    assert done.stdout.endswith(
        f", with which the blueprint checks its code, finds nothing in its {count}"
        " Python files.\n"
    )


def settings_code() -> list[str]:
    """The modules of the package whose code settings apply runs: the command line,
    blueprint.settings and what it imports of the package, and so on."""
    found = {"__init__.py", "cli.py"}
    unread = ["settings.py"]
    while unread:
        name = unread.pop()
        found.add(name)
        tree = ast.parse((ROOT / "blueprint" / name).read_text(encoding="utf-8"))
        imported = [
            f"{node.module.removeprefix('blueprint.')}.py"
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("blueprint.")
        ]
        unread += [module for module in imported if module not in found]
    return sorted(found)


@pytest.mark.parametrize("kind", KINDS)
def test_the_settings_bot_runs_when_its_code_changes(
    projects: dict[str, Path], kind: str
) -> None:
    # A release of the blueprint that changes how a setting is applied reaches GitHub
    # with the merge of its update, not with the weekly run.
    rendered = paths_of(workflows(projects[kind])["settings.yml"], "push")
    own = paths_of(
        (ROOT / ".github/workflows/settings.yml").read_text(encoding="utf-8"), "push"
    )
    modules = settings_code()

    assert {"github.py", "settings.py"} < set(modules)
    for name in modules:
        assert runs_for(rendered, [f".github/blueprint/{name}"]), name
        assert runs_for(own, [f"blueprint/{name}"]), name
    for path in (
        ".github/blueprint.py",
        ".github/repository.toml",
        ".github/repository.project.toml",
        ".github/workflows/settings.yml",
    ):
        assert runs_for(rendered, [path]), path
    # A workflow or an action that runs a new action, also in turn: the check of the
    # allowed actions comes with its merge.
    for path in (
        ".github/workflows/ci.yml",
        ".github/actions/setup/action.yml",
        "action.yml",
    ):
        assert runs_for(rendered, [path]), path
        assert runs_for(own, [path]), path
    assert runs_for(own, ["blueprint.py"])
    # In the blueprint, a change of another bot starts no run.
    assert not runs_for(own, ["blueprint/coach.py"])
    # A change of the labels is the Labels workflow's: two workflows that create the
    # same label at once would fail one of them.
    assert not runs_for(rendered, [".github/labels.toml"])


def test_the_readme_of_an_integration_works_in_hacs(projects: dict[str, Path]) -> None:
    # HACS shows the README outside GitHub, where relative links lead nowhere.
    readme = (projects["home-assistant"] / "README.md").read_text(encoding="utf-8")

    targets = [
        *re.findall(r"\]\(([^)\s]+)\)", readme),
        # The pictures and links that Markdown can't write, such as one with a width.
        *re.findall(r"\b(?:src|href|srcset)=\"([^\"]+)\"", readme),
    ]
    # The badge of the license leads to a file of the repository.
    base = "https://github.com/Dennis-Otto/demo-project/blob/main"
    assert f"{base}/LICENSE" in targets
    for target in targets:
        assert target.startswith(("https://", "#")), target


def test_an_integration_is_validated_by_the_current_images_of_hacs_and_hassfest(
    projects: dict[str, Path],
) -> None:
    ci = (projects["home-assistant"] / ".github/workflows/ci.yml").read_text(
        encoding="utf-8"
    )
    # Their moving images, as their actions run them, but without the actions: a pin
    # to a commit of their branches falls behind with every commit to them.
    assert "uses: hacs/action" not in ci
    assert "uses: home-assistant/actions" not in ci
    # One job runs both, and neither has a job of its own any more (#447).
    names = {job.get("name") for job in parse(ci)["jobs"].values()}
    assert "home-assistant" in names
    assert not {"hacs", "hassfest"} & names
    job = job_in(ci, "home-assistant")
    validation = step_in(job, "Validate the HACS metadata")
    assert validation["run"].endswith("\n  ghcr.io/hacs/action:main\n")
    # HACS reads the repository through the API, so it runs also without the
    # checkout, which only hassfest needs.
    assert condition_of(validation) == "${{ !cancelled() }}"
    [checkout] = steps_using(job, "actions/checkout")
    assert job["steps"].index(checkout) < job["steps"].index(validation)
    # hassfest checks the checkout, read-only, exactly as the Variants workflow does.
    command = (
        'docker run --rm --volume "$PWD:/github/workspace:ro"'
        " ghcr.io/home-assistant/hassfest:latest\n"
    )
    assert command in step_in(job, "Validate the integration")["run"]
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    assert command.replace("$PWD", "$PWD/$PROJECT") in variants


def run_the_step_with_docker(
    tmp_path: Path, step: Mapping[str, Any], environment: dict[str, str]
) -> tuple[str, list[str]]:
    # The step runs in the folder workspace/, as in the checkout of a runner.
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "step.sh").write_text(step["run"], encoding="utf-8", newline="\n")
    # docker writes down what the container would get: its variables, its mounts,
    # with the folder of the step as $PWD, its folder, its image and its command.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        """#!/usr/bin/env bash
[[ "$1" == run ]] || exit 1
shift
while (($#)); do
  case "$1" in
    --rm) ;;
    --env) shift; if [[ "$1" == *=* ]]; then echo "env $1"; else echo "env $1=${!1}"; fi ;;
    --volume) shift; echo "volume ${1/#"$PWD"/\\$PWD}" ;;
    --workdir) shift; echo "workdir $1" ;;
    *) echo "image $1"; shift; if (($#)); then echo "command $*"; fi; break ;;
  esac
  shift
done >> "$CALLS"
""",
        encoding="utf-8",
        newline="\n",
    )
    docker.chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    # As GitHub runs a step: bash -e.
    assert BASH
    result = subprocess.run(
        [BASH, "-e", "step.sh"],
        cwd=workspace,
        env={
            **os.environ,
            **environment,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(calls),
        },
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout, calls.read_text(encoding="utf-8").splitlines()


def test_an_integration_is_validated_in_pull_requests_and_each_week_not_after_a_merge(
    projects: dict[str, Path],
) -> None:
    # A merge holds the tree that its pull request was checked with, and this job keeps
    # no baseline on main (decision 0009). The tests leave the merge out as well, once the
    # look at the pull request handed on its coverage (decision 1472).
    ci = parse(workflows(projects["home-assistant"])["ci.yml"])
    assert set(ci["on"]) == {"push", "pull_request", "schedule", "workflow_dispatch"}
    assert condition_of(ci["jobs"]["home-assistant"]) == "github.event_name != 'push'"
    assert condition_of(ci["jobs"]["check"]) == (
        "${{ !cancelled() && needs.same-files.outputs.passed != 'true' }}"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_hacs_gets_the_inputs_of_its_action(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    ci = (projects["home-assistant"] / ".github/workflows/ci.yml").read_text(
        encoding="utf-8"
    )
    job = job_in(ci, "home-assistant")
    hacs = step_in(job, "Validate the HACS metadata")
    # The inputs of the action reach its image as INPUT_ variables, as GitHub passes
    # them, and the event as a file, from which it reads the branch to validate.
    inputs = {
        name: value.replace("${{ github.token }}", "the token")
        for name, value in hacs["env"].items()
        if name.startswith("INPUT_")
    }
    event = (tmp_path / "event.json").as_posix()

    _, calls = run_the_step_with_docker(
        tmp_path,
        hacs,
        {
            **job["env"],
            **inputs,
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_EVENT_PATH": event,
            "RUNNER_TEMP": tmp_path.as_posix(),
        },
    )

    assert calls == [
        "env INPUT_CATEGORY=integration",
        "env INPUT_COMMENT=false",
        "env INPUT_GITHUB_TOKEN=the token",
        "env GITHUB_REPOSITORY=o/r",
        "env GITHUB_EVENT_PATH=/github/workflow/event.json",
        f"volume {event}:/github/workflow/event.json:ro",
        "image ghcr.io/hacs/action:main",
    ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_hassfest_shows_its_errors_as_annotations(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    ci = (projects["home-assistant"] / ".github/workflows/ci.yml").read_text(
        encoding="utf-8"
    )
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()

    job = job_in(ci, "home-assistant")
    output, calls = run_the_step_with_docker(
        tmp_path,
        step_in(job, "Validate the integration"),
        {**job["env"], "RUNNER_TEMP": runner_temp.as_posix()},
    )

    assert calls == [
        "volume $PWD:/github/workspace:ro",
        "image ghcr.io/home-assistant/hassfest:latest",
    ]
    # The problem matcher of its action turns each error and warning into one.
    assert f"::add-matcher::{runner_temp.as_posix()}/hassfest.json\n" in output
    matcher = json.loads((runner_temp / "hassfest.json").read_text(encoding="utf-8"))
    pattern = matcher["problemMatcher"][0]["pattern"][0]
    error = re.match(
        pattern["regexp"],
        "* [ERROR] [MANIFEST] Invalid manifest: value must be one of"
        " ['assumed_state', 'calculated'] at 'iot_class'. Got 'nonsense'",
    )
    assert error
    assert error[pattern["severity"]] == "ERROR"
    assert error[pattern["message"]].startswith("[MANIFEST] Invalid manifest: ")
    assert not re.match(pattern["regexp"], "Integrations: 1")


OLDEST = "Load the integration on the oldest Home Assistant"


def a_home_assistant(folder: Path, refused: str) -> Path:
    """A package homeassistant of 2026.8.0, as the image of that release has it, whose
    install_package writes each requirement down and refuses the one refused."""
    package = folder / "homeassistant"
    (package / "util").mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "util/__init__.py").write_text("", encoding="utf-8")
    (package / "util/package.py").write_text(
        "import os\n\n\n"
        "def install_package(package, upgrade=True, target=None, constraints=None):\n"
        '    with open(os.environ["INSTALLED"], "a", encoding="utf-8") as log:\n'
        "        print(package, upgrade, os.path.basename(constraints), file=log)\n"
        f"    return package != {refused!r}\n",
        encoding="utf-8",
    )
    metadata = folder / "homeassistant-2026.8.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: homeassistant\nVersion: 2026.8.0\n",
        encoding="utf-8",
    )
    return folder


def run_on_the_oldest(
    tmp_path: Path, project: Path, files: Mapping[str, str], refused: str = ""
) -> tuple[workflow_steps.StepResult, list[str]]:
    """The step of the oldest Home Assistant of the project, with a docker that runs
    the Python it gets on this machine, in the checkout, with a fake Home Assistant;
    with the requirements that it installed."""
    packages = a_home_assistant(tmp_path / "packages", refused)
    installed = tmp_path / "installed.txt"
    installed.touch()
    result = workflow_steps.run_step(
        tmp_path,
        "ci.yml",
        "home-assistant",
        OLDEST,
        root=project,
        files=files,
        stubs={
            "docker": workflow_steps.recording("docker", 'exec "$PYTHON" -X utf8 -')
        },
        env={
            "PYTHON": Path(sys.executable).as_posix(),
            "PYTHONPATH": str(packages),
            "INSTALLED": str(installed),
        },
    )
    return result, installed.read_text(encoding="utf-8").splitlines()


INTEGRATION = {
    "hacs.json": '{"name": "Example", "homeassistant": "2026.8.0"}\n',
    "custom_components/__init__.py": "",
    "custom_components/example/manifest.json": '{"domain": "example"}\n',
    "custom_components/example/__init__.py": "DOMAIN = 'example'\n",
    "custom_components/example/sensor.py": "from . import DOMAIN\n",
    "custom_components/example/helpers/__init__.py": "",
    "custom_components/example/helpers/time.py": "import datetime\n",
}


@pytest.mark.skipif(
    BASH is None or workflow_steps.JQ is None, reason="the step runs in bash, with jq"
)
def test_an_integration_loads_on_the_oldest_home_assistant_of_its_hacs_json(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    result, installed = run_on_the_oldest(
        tmp_path, projects["home-assistant"], INTEGRATION
    )

    assert result.returncode == 0, result.stdout + result.stderr
    # The image of the release that hacs.json names, with the checkout read-only.
    [docker] = result.stubbed
    assert docker.startswith("docker run --rm --interactive --volume ")
    assert docker.endswith(
        ":/github/workspace:ro --workdir /github/workspace --entrypoint python3"
        " ghcr.io/home-assistant/home-assistant:2026.8.0 -"
    )
    assert "Home Assistant 2026.8.0 on Python " in result.stdout
    # Every module, a package by its own name; a manifest without requirements
    # installs nothing.
    assert re.findall(r"^(\S+) imports\.$", result.stdout, re.M) == [
        "custom_components.example",
        "custom_components.example.helpers",
        "custom_components.example.helpers.time",
        "custom_components.example.sensor",
    ]
    assert installed == []


@pytest.mark.skipif(
    BASH is None or workflow_steps.JQ is None, reason="the step runs in bash, with jq"
)
def test_an_integration_that_needs_a_newer_home_assistant_fails_on_its_oldest(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    files = {
        **INTEGRATION,
        "custom_components/example/manifest.json": (
            '{"domain": "example", "requirements": ["good==1.0", "bad==2.0"]}\n'
        ),
        # Something that came with a newer Home Assistant than the minimum.
        "custom_components/example/sensor.py": (
            "from homeassistant.helpers.newer import Thing\n"
        ),
    }

    result, installed = run_on_the_oldest(
        tmp_path, projects["home-assistant"], files, refused="bad==2.0"
    )

    assert result.returncode == 1
    # The requirements of the manifest install as Home Assistant installs them, with
    # its constraints, and each one that doesn't is an error of the manifest.
    assert installed == [
        "good==1.0 False package_constraints.txt",
        "bad==2.0 False package_constraints.txt",
    ]
    assert (
        "::error file=custom_components/example/manifest.json,title=A requirement"
        " that doesn't install::bad==2.0 doesn't install on the oldest Home Assistant."
    ) in result.stdout
    # The module that needs more, at its file and with its error; the others load.
    assert (
        "::error file=custom_components/example/sensor.py,title=Not on the oldest"
        " Home Assistant::custom_components.example.sensor doesn't import:"
        " ModuleNotFoundError: No module named 'homeassistant.helpers'"
    ) in result.stdout
    assert "Traceback" in result.stderr
    assert "custom_components.example.helpers.time imports." in result.stdout


@pytest.mark.skipif(
    BASH is None or workflow_steps.JQ is None, reason="the step runs in bash, with jq"
)
@pytest.mark.parametrize(
    ("hacs", "code", "said"),
    [
        (None, 0, "There is no hacs.json to name the oldest Home Assistant"),
        ('{"name": "Example"}', 0, "hacs.json names no oldest Home Assistant"),
        (
            '{"name": "Example", "homeassistant": "2026.8.x"}',
            1,
            "::error file=hacs.json,title=No release of Home Assistant::hacs.json"
            " names 2026.8.x as the oldest Home Assistant",
        ),
    ],
)
def test_the_oldest_home_assistant_is_the_one_that_hacs_json_names(
    projects: dict[str, Path],
    tmp_path: Path,
    hacs: str | None,
    code: int,
    said: str,
) -> None:
    files = {key: value for key, value in INTEGRATION.items() if key != "hacs.json"}
    if hacs is not None:
        files["hacs.json"] = hacs + "\n"

    result, _ = run_on_the_oldest(tmp_path, projects["home-assistant"], files)

    assert result.returncode == code
    assert said in result.stdout
    # Without a release to run, no image.
    assert result.stubbed == []


@pytest.mark.skipif(
    BASH is None or workflow_steps.JQ is None, reason="the step runs in bash, with jq"
)
def test_a_minimum_without_a_patch_number_is_the_first_release_of_its_month(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # HACS reads 2026.8 as 2026.8.0, so the step runs that image.
    files = {
        **INTEGRATION,
        "hacs.json": '{"name": "Example", "homeassistant": "2026.8"}\n',
    }

    result, _ = run_on_the_oldest(tmp_path, projects["home-assistant"], files)

    assert result.returncode == 0, result.stdout + result.stderr
    [docker] = result.stubbed
    assert docker.endswith(" ghcr.io/home-assistant/home-assistant:2026.8.0 -")


def test_the_example_promises_a_home_assistant_no_newer_than_it_tests(
    projects: dict[str, Path],
) -> None:
    # The step runs the example on a release, and the lock file of its tests is no
    # older than that minimum.
    project = projects["home-assistant"]
    hacs = json.loads((project / "hacs.json").read_text(encoding="utf-8"))
    minimum = hacs["homeassistant"]
    assert re.fullmatch(r"\d{4}\.\d{1,2}\.\d+", minimum)
    lock = (project / "requirements-test.txt").read_text(encoding="utf-8")
    locked = re.search(r"^homeassistant==(\d+)\.(\d+)\.(\d+)", lock, re.M)
    assert locked
    assert tuple(map(int, minimum.split("."))) <= tuple(map(int, locked.groups()))
    ci = (project / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    step = step_in(job_in(ci, "home-assistant"), OLDEST)
    assert condition_of(step) == (
        "${{ !cancelled() && steps.checkout.outcome == 'success' }}"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_hadolint_runs_in_its_image_and_shows_its_findings_as_annotations(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # Not by its action, whose Dockerfile every job that names it built at its start,
    # in the Variants all fourteen, although only the container needs it.
    for folder in (ROOT, *projects.values()):
        for name, text in workflows(folder).items():
            assert "hadolint/hadolint-action" not in text, name
    ci = (projects["container"] / ".github/workflows/ci.yml").read_text(
        encoding="utf-8"
    )
    step = step_named(ci, "Lint the Dockerfile")
    image = HADOLINT.search(step["run"])
    assert image
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()

    output, calls = run_the_step_with_docker(
        tmp_path, step, {"RUNNER_TEMP": runner_temp.as_posix()}
    )

    # In the checkout, read-only, where Hadolint finds the .hadolint.yaml of the
    # project and names the file as GitHub knows it.
    assert calls == [
        "volume $PWD:/repo:ro",
        "workdir /repo",
        f"image {image[0]}",
        "command hadolint --no-color Dockerfile",
    ]
    # The problem matcher of its action turns each finding into an annotation, of
    # this step alone: it goes when the step ends, also when Hadolint fails, before
    # the checks of the image, whose output it would otherwise read as findings too.
    assert f"::add-matcher::{runner_temp.as_posix()}/hadolint.json\n" in output
    assert output.endswith("::remove-matcher owner=hadolint::\n")
    assert "trap 'echo \"::remove-matcher owner=hadolint::\"' EXIT\n" in step["run"]
    matcher = json.loads((runner_temp / "hadolint.json").read_text(encoding="utf-8"))
    pattern = matcher["problemMatcher"][0]["pattern"][0]
    # As Hadolint 2.15 writes a finding without colors.
    finding = re.match(
        pattern["regexp"],
        "Dockerfile:2 DL3018 warning: Pin versions in apk add."
        " Instead of `apk add <package>` use `apk add <package>=<version>`",
    )
    assert finding
    assert finding[pattern["file"]] == "Dockerfile"
    assert finding[pattern["line"]] == "2"
    assert finding[pattern["code"]] == "DL3018"
    assert finding[pattern["severity"]] == "warning"
    assert finding[pattern["message"]].startswith("Pin versions in apk add.")
    assert not re.match(
        pattern["regexp"], "Dockerfile:2 DL3018 \x1b[93mwarning\x1b[0m: x"
    )
    # The Variants workflow runs the same image in the container it renders, and only
    # there.
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    lint = step_named(variants, "Lint the Dockerfile")
    assert (
        condition_of(lint) == "matrix.start != 'adopted' && matrix.kind == 'container'"
    )
    command = step["run"][step["run"].index("docker run ") :].rstrip()
    assert lint["run"].rstrip().endswith(command.replace('"$PWD:', '"$PWD/$PROJECT:'))
    assert HADOLINT.findall(variants) == [image[0]]


@pytest.mark.parametrize("kind", KINDS)
def test_python_projects_run_property_tests_every_night(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    workflow = project / ".github/workflows/properties.yml"

    if kind in ("home-assistant", "python-package", "github-action"):
        assert workflow.exists()
        assert LOCAL_PROFILE in (project / "tests/conftest.py").read_text(
            encoding="utf-8"
        )
    else:
        assert not workflow.exists()


# The profile of the nightly run, and as it was until January 2027.
LOCAL_PROFILE = 'settings.register_profile("local", deadline=None, derandomize=False)\n'
INHERITED = 'settings.register_profile("local", deadline=None)\n'
# A property test that keeps what it tries.
TRIES = """import os

from hypothesis import given, settings
from hypothesis import strategies as st


@settings(max_examples=5)
@given(st.integers())
def test_any_number(number: int) -> None:
    with open(os.environ["TRIED"], "a", encoding="utf-8") as tried:
        print(number, file=tried)
"""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_property_tests_of_the_night_follow_their_seed(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    conftests = {
        (projects[kind] / "tests/conftest.py").read_text(encoding="utf-8")
        for kind in ("home-assistant", "python-package", "github-action")
    }
    [conftest] = conftests

    def night(
        name: str, seed: int, conftest: str
    ) -> tuple[workflow_steps.StepResult, str]:
        folder = tmp_path / name
        folder.mkdir()
        tried = folder / "tried.txt"
        tried.touch()
        done = workflow_steps.run_step(
            folder,
            "properties.yml",
            "properties",
            "Run the property tests with random inputs",
            env={"SEED": str(seed), "TRIED": tried.as_posix()},
            stubs={"python": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
            files={"tests/conftest.py": conftest, "tests/test_any.py": TRIES},
            root=projects["python-package"],
        )
        return done, tried.read_text(encoding="utf-8")

    first, tried = night("first", 5, conftest)
    again, same = night("again", 5, conftest)
    second, other = night("second", 6, conftest)

    # The run is one of the CI, where Hypothesis starts with fixed inputs.
    for done in (first, again, second):
        assert done.returncode == 0, done.stdout + done.stderr
        assert "fixed inputs" not in done.stdout
    assert tried
    assert tried == same
    assert tried != other

    # A project whose conftest.py is older hears of it, and what it has to change.
    assert LOCAL_PROFILE in conftest
    fixed, _ = night("fixed", 5, conftest.replace(LOCAL_PROFILE, INHERITED))

    assert fixed.returncode == 1, fixed.stdout + fixed.stderr
    assert "::error title=Property tests with fixed inputs::" in fixed.stdout
    assert LOCAL_PROFILE.strip() in fixed.summary

    # A project without a property test passes, as before.
    nothing, _ = night("nothing", 5, f"{conftest}\ncollect_ignore = ['test_any.py']\n")

    assert nothing.returncode == 0, nothing.stdout + nothing.stderr
    assert "No property tests to run." in nothing.summary


def test_several_copyright_holders(tmp_path: Path) -> None:
    project = render(
        tmp_path,
        project_name="Demo",
        description="A demo.",
        project_type="generic",
        copyright="2024 Example contributors; 2026 Dennis Otto",
    )

    lines = (project / "LICENSE").read_text(encoding="utf-8").splitlines()
    assert lines[2:4] == [
        "Copyright (c) 2024 Example contributors",
        "Copyright (c) 2026 Dennis Otto",
    ]
    reuse = tomllib.loads((project / "REUSE.toml").read_text(encoding="utf-8"))
    assert reuse["annotations"][0]["SPDX-FileCopyrightText"] == [
        "2024 Example contributors",
        "2026 Dennis Otto",
        "Contributors to Demo",
    ]


@pytest.mark.parametrize("kind", KINDS)
def test_the_license_of_every_file_is_the_one_that_bestpractices_dev_should_give(
    projects: Mapping[str, Path], kind: str
) -> None:
    # The bot of the entry on bestpractices.dev compares its license with the
    # annotation `path = "**"` of REUSE.toml, which gives the answer license.
    project = projects[kind]
    reuse = tomllib.loads((project / "REUSE.toml").read_text(encoding="utf-8"))

    assert reuse["annotations"][0]["path"] == "**"
    assert repository_license(project) == answers_of(project)["license"]


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_has_a_dev_container(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    config = json.loads(
        (project / ".devcontainer/devcontainer.json").read_text(encoding="utf-8")
    )
    dockerfile = (project / ".devcontainer/Dockerfile").read_text(encoding="utf-8")
    setup = (project / ".devcontainer/setup.sh").read_text(encoding="utf-8")

    assert config["postCreateCommand"] == "bash .devcontainer/setup.sh"
    # Every Feature is locked; Docker for all, Node for the projects with a frontend.
    lock = json.loads(
        (project / ".devcontainer/devcontainer-lock.json").read_text(encoding="utf-8")
    )
    assert set(config["features"]) == set(lock["features"])
    node = "ghcr.io/devcontainers/features/node:2" in config["features"]
    assert node == (kind in ("home-assistant", "nextcloud-app"))
    if node:
        # The Features that Dependabot keeps current in the blueprint.
        watched = json.loads(
            (ROOT / "stacks/devcontainer/.devcontainer/devcontainer.json").read_text(
                encoding="utf-8"
            )
        )
        assert watched["features"] == config["features"]
    assert re.search(
        r"^FROM mcr\.microsoft\.com/devcontainers/\S+@sha256:[0-9a-f]{64}$",
        dockerfile,
        re.M,
    )
    assert "git config core.hooksPath .githooks" in setup
    # Where Git ignores the modes of the files, the hook gets its mode on disk.
    assert "chmod +x .githooks/*" in setup
    # ShellCheck, which no image of a dev container has, from the hash-pinned lock
    # file of the blueprint, which every kind gets as it is.
    assert (project / ".devcontainer/shellcheck-requirements.txt").read_text(
        encoding="utf-8"
    ) == (ROOT / "stacks/devcontainer/requirements.txt").read_text(encoding="utf-8")
    assert (
        '\n"$shellcheck_venv/bin/pip" install --require-hashes'
        " -r .devcontainer/shellcheck-requirements.txt\n"
    ) in setup
    requirements = {
        "home-assistant": "requirements-test.txt",
        "python-package": "requirements-dev.txt",
        "github-action": "requirements-dev.txt",
    }
    if kind in requirements:
        assert f"-r {requirements[kind]}" in setup
        assert (project / requirements[kind]).exists()
        assert "charliermarsh.ruff" in config["customizations"]["vscode"]["extensions"]
    biome = "biomejs.biome" in config["customizations"]["vscode"]["extensions"]
    assert biome == (kind in NODE)


@pytest.mark.parametrize("kind", KINDS)
def test_npm_never_runs_the_install_scripts_of_the_packages(
    projects: dict[str, Path], kind: str
) -> None:
    # The scripts that a package runs as it installs are how a package that was taken
    # over reaches a machine: the CI, the dev container and every command that the
    # documentation gives install without them.
    project = projects[kind]
    for path in text_files(project):
        text = path.read_text(encoding="utf-8", errors="replace")
        for line in re.findall(r"^.*\bnpm ci\b.*$", text, re.MULTILINE):
            assert "--ignore-scripts" in line, f"{path.relative_to(project)}: {line}"
    if kind in NODE:
        setup = (project / ".devcontainer/setup.sh").read_text(encoding="utf-8")
        limited = "\nexport NPM_CONFIG_FETCH_TIMEOUT=30000\nnpm ci --ignore-scripts\n"
        assert limited in setup
        for name in ("CONTRIBUTING.md", "AGENTS.md"):
            text = (project / name).read_text(encoding="utf-8")
            assert "npm ci --ignore-scripts\nbash scripts/check.sh\n" in text, name


@pytest.mark.parametrize("kind", KINDS)
def test_npx_never_fetches_a_package_in_place_of_biome(
    projects: dict[str, Path], kind: str
) -> None:
    # The unscoped package `biome` on npm is not Biome: without --no, npx fetches
    # and runs it when @biomejs/biome is not installed, and in the CI or for an
    # agent it asks no question first. Every documented install skips the scripts.
    project = projects[kind]
    for path in text_files(project):
        text = path.read_text(encoding="utf-8", errors="replace")
        where = path.relative_to(project)
        for line in re.findall(r"^.*\bnpx\b.*\bbiome\b.*$", text, re.MULTILINE):
            assert not re.search(r"\bnpx (?!--no -- )", line), f"{where}: {line}"
        adds = r"^.*\bnpm (?:install|i) (?:--save-dev|-D)\b.*$"
        for line in re.findall(adds, text, re.MULTILINE):
            assert "--ignore-scripts" in line, f"{where}: {line}"


def biome_settings(path: Path) -> dict[str, Any]:
    """The settings of Biome in a file of JSONC whose comments are whole lines."""
    text = path.read_text(encoding="utf-8")
    settings: dict[str, Any] = json.loads(re.sub(r"^//.*\n", "", text, flags=re.M))
    return settings


def outside_github(project: Path) -> list[str]:
    """The files of the blueprint outside .github/ in a project, as its owned.txt lists
    them."""
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    return [
        path
        for path in owned.splitlines()
        if path and not path.startswith(("#", ".github/"))
    ]


def left_to_the_blueprint(project: Path) -> list[str]:
    """The files of the blueprint that the Biome of a Node package leaves out by name:
    those outside .github/, other than its Markdown and YAML, which it leaves out by
    their kind, and biome.jsonc, which it reads in any case."""
    return [
        path
        for path in outside_github(project)
        if not path.endswith((".md", ".yml", ".yaml")) and path != "biome.jsonc"
    ]


@pytest.mark.parametrize("kind", KINDS)
def test_a_node_package_lints_and_formats_its_code_with_biome(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    node = kind in NODE

    assert (project / "biome.jsonc").is_file() == node
    assert ('\nstep "Lint and format"\n' in check) == node
    if not node:
        return
    # Before the types and the tests, as Ruff in a Python project; a warning fails.
    assert check.index('\nstep "Lint and format"\n') < check.index('\nstep "Types"\n')
    assert "\n  npx --no -- biome ci --error-on-warnings .\n" in check
    manifest = json.loads((project / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((project / "package-lock.json").read_text(encoding="utf-8"))
    assert "@biomejs/biome" in manifest["devDependencies"]
    # Locked with its hash, as every package of the lock.
    biome = lock["packages"]["node_modules/@biomejs/biome"]
    assert biome["integrity"].startswith("sha512-")
    # The settings: the files of the blueprint in .github/ keep its format, Biome 2.6
    # stays out of the Markdown and the YAML that the blueprint renders and out of the
    # pictures that Mermaid draws, and the indentation comes from .editorconfig, which
    # has it for JSONC, and for the stylesheets beside the scripts, too.
    # And every other file of the blueprint, which the check lint checks with the
    # Biome of the blueprint.
    config = biome_settings(project / "biome.jsonc")
    assert config["files"]["includes"] == [
        "**",
        "!.github",
        "!**/*.md",
        "!**/*.yml",
        "!**/*.yaml",
        "!docs/images/diagrams",
        *(f"!{path}" for path in left_to_the_blueprint(project)),
    ]
    assert config["formatter"]["useEditorconfig"] is True
    assert config["linter"]["rules"]["preset"] == "recommended"
    assert config["vcs"]["useIgnoreFile"] is True
    editorconfig = configparser.ConfigParser()
    editorconfig.read_string(
        "[top]\n" + (project / ".editorconfig").read_text(encoding="utf-8")
    )
    [two_spaces] = [name for name in editorconfig if name.startswith("*.{json,")]
    assert editorconfig[two_spaces]["indent_size"] == "2"
    # Every kind of file of TypeScript and JavaScript, not only .ts, .js and .mjs, but
    # for a .cts: the check of an Electron app from an earlier release would fail on its
    # preload script, which an update can't format anew.
    endings = set(two_spaces.removeprefix("*.{").removesuffix("}").split(","))
    assert {"ts", "tsx", "mts", "js", "jsx", "mjs", "cjs"} <= endings
    assert "cts" not in endings
    # The coverage of the tests as the LCOV report that the CI keeps, which git and
    # the package leave out: node:test writes it, and for a Worker the coverage of
    # Vitest, one folder above its own.
    if kind == "cloudflare-worker":
        assert manifest["scripts"]["test"] == "vitest run --coverage"
        vitest = (project / "vitest.config.ts").read_text(encoding="utf-8")
        assert '["lcovonly", { file: "../lcov.info" }]' in vitest
    else:
        assert "--test-reporter-destination=lcov.info" in manifest["scripts"]["test"]
        assert (
            "--test-reporter=spec --test-reporter-destination=stdout"
            in (manifest["scripts"]["test"])
        )
    ignored = (project / ".gitignore").read_text(encoding="utf-8").split("\n")
    assert "/lcov.info" in ignored
    # A package of npm holds its build; a Chrome extension reaches no registry.
    assert manifest.get("files") == (["dist"] if kind == "node-package" else None)


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(NPM is None, reason="Biome installs with npm")
@pytest.mark.parametrize("kind", NODE)
def test_biome_passes_what_the_tools_of_a_node_package_write(
    projects: dict[str, Path],
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    kind: str,
) -> None:
    # The real Biome of the lock file, as the step Lint and format runs it, on what
    # nobody can fix by hand because a tool writes it again.
    project = shutil.copytree(projects[kind], tmp_path / kind)
    biome = biome_of(
        project / "package.json", project / "package-lock.json", tmp_path_factory
    )
    # A picture as scripts/diagrams.sh draws it, whose role and styles Mermaid chooses.
    script = (project / "scripts/diagrams.sh").read_text(encoding="utf-8")
    pictures = re.search(r"^pictures=(.+)$", script, re.MULTILINE)
    assert pictures
    drawn = min((ROOT / "docs/images/diagrams").glob("*.svg"))
    code = drawn.read_text(encoding="utf-8")
    assert 'role="graphics-document document"' in code
    assert "!important" in code
    folder = project / pictures[1]
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(drawn, folder)
    # The JSON of a release pull request, as release-please writes it: every item of
    # an array on a line of its own, where Biome would keep a short one on one line.
    config = json.loads(
        (project / "release-please-config.json").read_text(encoding="utf-8")
    )
    rewritten = [".release-please-manifest.json", "package.json"] + [
        extra["path"]
        for extra in config["packages"]["."].get("extra-files", [])
        if extra["type"] == "json"
    ]
    assert ("extension/manifest.json" in rewritten) == (kind == "chrome-extension")
    for name in rewritten:
        data = json.loads((project / name).read_text(encoding="utf-8"))
        (project / name).write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    # A stylesheet of the project, which Biome formats by the indentation of its scripts.
    stylesheet = project / "style.css"
    stylesheet.write_text("a {\n  color: red;\n}\n", encoding="utf-8", newline="\n")

    lint = [str(biome), "ci", "--error-on-warnings", "."]
    done = subprocess.run(
        lint, cwd=project, capture_output=True, encoding="utf-8", check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    # It reads none of the files of the blueprint, not even biome.jsonc for more than its
    # settings: those that the Biome of the blueprint fails on pass, so a newer Biome of
    # the project can't fail on them either.
    assert "biome.jsonc" in plant_blank_lines(project)
    done = subprocess.run(
        lint, cwd=project, capture_output=True, encoding="utf-8", check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    if kind == "chrome-extension":
        # The manifest as an update of the blueprint keeps it, which is the project's:
        # a release of the blueprint wrote a short array on one line.
        manifest = project / "extension/manifest.json"
        written = manifest.read_text(encoding="utf-8")
        collapsed = re.sub(r'\[\s*("storage")\s*\]', r"[\1]", written)
        assert collapsed != written
        manifest.write_text(collapsed, encoding="utf-8", newline="\n")
        done = subprocess.run(
            lint, cwd=project, capture_output=True, encoding="utf-8", check=False
        )
        assert done.returncode == 0, done.stdout + done.stderr
    # It still checks that stylesheet, so the exceptions don't hide the files around them.
    stylesheet.write_text("a {\n    color: red;\n}\n", encoding="utf-8", newline="\n")
    done = subprocess.run(
        lint, cwd=project, capture_output=True, encoding="utf-8", check=False
    )
    assert done.returncode != 0
    assert "style.css" in done.stdout + done.stderr


# The files that Biome reads, by their extensions: those of JSON and of the scripts.
BIOME_FILES = (".json", ".jsonc", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")


def plant_blank_lines(project: Path) -> list[str]:
    """Blank lines at the end of each file of the blueprint outside .github/ that Biome
    reads, which its format takes away; the files, by their paths."""
    planted = [path for path in outside_github(project) if path.endswith(BIOME_FILES)]
    for path in planted:
        with (project / path).open("a", encoding="utf-8", newline="\n") as file:
            file.write("\n\n")
    return planted


@pytest.mark.parametrize("kind", KINDS)
def test_the_blueprint_checks_its_files_with_the_biome_of_its_node_stack(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    github = project / ".github"
    names = ["biome-package.json", "biome-package-lock.json", "biome-blueprint.jsonc"]
    owned = (github / "blueprint/owned.txt").read_text(encoding="utf-8").splitlines()
    for name in names:
        assert (github / name).is_file() == (kind in NODE), name
        assert (f".github/{name}" in owned) == (kind in NODE), name
        # Renovate, the lock refresh and the dependency graph of GitHub leave it alone,
        # so only the update of the blueprint moves it: npm reads package.json alone,
        # by the default pattern of Renovate, and pip-compile requirements*.txt.
        assert not re.search(r"(^|/)package\.json$", f".github/{name}")
        assert not LOCK_FILES.search(f".github/{name}")
        assert name not in {"package.json", "package-lock.json"}
    if kind not in NODE:
        return
    # The Biome of the blueprint's Node stack, with which the blueprint checks the
    # files before its release, each package of it with its hash.
    stack = json.loads((ROOT / "stacks/node/package.json").read_text(encoding="utf-8"))
    wanted = {"@biomejs/biome": stack["devDependencies"]["@biomejs/biome"]}
    manifest = json.loads((github / "biome-package.json").read_text(encoding="utf-8"))
    assert manifest["devDependencies"] == wanted
    assert manifest["private"] is True
    locked = json.loads(
        (ROOT / "stacks/node/package-lock.json").read_text(encoding="utf-8")
    )
    lock = json.loads((github / "biome-package-lock.json").read_text(encoding="utf-8"))
    assert lock["name"] == manifest["name"] == "blueprint-biome"
    assert lock["lockfileVersion"] == locked["lockfileVersion"] == 3
    packages = lock["packages"]
    assert packages.pop("") == {"name": "blueprint-biome", "devDependencies": wanted}
    assert packages == {
        key: entry
        for key, entry in locked["packages"].items()
        if key.startswith("node_modules/@biomejs/")
    }
    biome = packages["node_modules/@biomejs/biome"]
    assert {f"node_modules/{name}" for name in biome["optionalDependencies"]} == (
        set(packages) - {"node_modules/@biomejs/biome"}
    )
    assert all(entry["integrity"].startswith("sha512-") for entry in packages.values())
    # The rules of biome.jsonc, and the indentation of .editorconfig, which Biome finds
    # only beside its settings, for the files that Biome reads; Markdown and YAML stay
    # out, as in biome.jsonc.
    project_settings = biome_settings(project / "biome.jsonc")
    settings = biome_settings(github / "biome-blueprint.jsonc")
    assert settings["linter"] == project_settings["linter"]
    assert settings["assist"] == project_settings["assist"]
    assert settings["vcs"] == {"enabled": False}
    assert settings["files"] == {
        "ignoreUnknown": True,
        "includes": ["**", "!**/*.md", "!**/*.yml", "!**/*.yaml"],
    }
    assert set(settings["files"]["includes"][1:]) < set(
        project_settings["files"]["includes"]
    )
    assert project_settings["formatter"] == {"useEditorconfig": True}
    editorconfig = configparser.ConfigParser()
    editorconfig.read_string(
        "[top]\n" + (project / ".editorconfig").read_text(encoding="utf-8")
    )
    [scripts] = [
        editorconfig[name] for name in editorconfig if name.startswith("*.{json,")
    ]
    assert settings["formatter"] == {
        "indentStyle": editorconfig["*"]["indent_style"],
        "indentWidth": int(scripts["indent_size"]),
        "lineEnding": editorconfig["*"]["end_of_line"],
    }
    # The Biome of the project reads biome.jsonc only for its settings, and leaves out
    # every other file of the blueprint, such as its scripts and tsconfig.json.
    assert project_settings["overrides"][0] == {
        "includes": ["biome.jsonc"],
        "formatter": {"enabled": False},
        "linter": {"enabled": False},
        "assist": {"enabled": False},
    }
    left = left_to_the_blueprint(project)
    assert {"tsconfig.json", ".devcontainer/devcontainer.json"} < set(left)
    assert "scripts/check.sh" in left
    assert ("vitest.config.ts" in left) == (kind == "cloudflare-worker")
    assert ("scripts/check-manifest.mjs" in left) == (kind == "chrome-extension")
    assert ("scripts/e2e-app.mjs" in left) == (kind == "electron-app")
    assert all((project / path).is_file() for path in outside_github(project))


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(NPM is None, reason="the Biome of the blueprint installs with npm")
@pytest.mark.parametrize("kind", NODE)
def test_the_biome_of_the_blueprint_passes_its_files(
    projects: dict[str, Path], tmp_path: Path, blueprint_biome: Path, kind: str
) -> None:
    # As the step Lint the code of the blueprint runs it, on every file of the blueprint
    # outside .github/: what a release brings passes the Biome that checks it.
    project = shutil.copytree(projects[kind], tmp_path / kind)
    lint = [
        str(blueprint_biome),
        "ci",
        "--error-on-warnings",
        "--verbose",
        "--colors=off",
        "--config-path=.github/biome-blueprint.jsonc",
        *outside_github(project),
    ]

    done = subprocess.run(
        lint, cwd=project, capture_output=True, encoding="utf-8", check=False
    )

    log = (done.stdout + done.stderr).replace("\\", "/")
    assert done.returncode == 0, log
    # Each one that Biome reads, the scripts, the settings and the JSON of the
    # blueprint, biome.jsonc as well, and no other.
    files = set(re.findall(r"^  - (\S+)$", log, re.M))
    readable = {path for path in outside_github(project) if path.endswith(BIOME_FILES)}
    assert files == readable
    assert "biome.jsonc" in files
    # And it fails on what the Biome of the project now passes.
    planted = plant_blank_lines(project)
    done = subprocess.run(
        lint, cwd=project, capture_output=True, encoding="utf-8", check=False
    )
    log = (done.stdout + done.stderr).replace("\\", "/")
    assert done.returncode == 1
    for path in planted:
        assert f"{path} format" in log, path


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.skipif(NPM is None, reason="the Biome of the blueprint installs with npm")
@pytest.mark.parametrize("finding", [False, True])
def test_the_lint_checks_the_files_of_the_blueprint_with_its_biome(
    projects: dict[str, Path], tmp_path: Path, blueprint_biome: Path, finding: bool
) -> None:
    # An Electron app, which has scripts of the blueprint as well, and the Python code
    # of the blueprint, which Ruff checks first.
    workspace = shutil.copytree(projects["electron-app"], tmp_path / "workspace")
    if finding:
        with (workspace / "scripts/e2e-app.mjs").open("a", encoding="utf-8") as file:
            file.write("\nlet planted = 1;\n")
    calls = tmp_path / "calls"
    calls.touch()
    # npm installs the Biome of this run into the folder of the prefix.
    stub = f"""echo "npm $*" >> "{calls.as_posix()}"
mkdir -p "$3/node_modules/.bin"
printf '#!/usr/bin/env bash\\nexec "%s" "$@"\\n' "{blueprint_biome.as_posix()}" > "$3/node_modules/.bin/biome"
chmod +x "$3/node_modules/.bin/biome"
"""

    done = workflow_steps.run_step(
        tmp_path,
        "lint.yml",
        "lint",
        BLUEPRINT_CODE,
        stubs={"npm": stub, "uv": ruff_of_this_run(calls)},
        workspace=workspace,
    )

    runner = tmp_path / "runner"
    assert calls.read_text(encoding="utf-8").splitlines() == [
        f"uv venv --quiet {runner.as_posix()}/ruff",
        f"uv pip install --quiet --python {runner.as_posix()}/ruff --require-hashes"
        " -r .github/ruff-requirements.txt",
        f"npm ci --prefix {runner.as_posix()}/biome --ignore-scripts --no-audit"
        " --no-fund",
    ]
    # Ruff passes the Python code of the blueprint in either case.
    count = len(python_of_the_blueprint(workspace))
    assert (
        f", with which the blueprint checks its code, finds nothing in its {count}"
        " Python files.\n"
    ) in done.stdout
    for source, target in {
        "biome-package.json": "package.json",
        "biome-package-lock.json": "package-lock.json",
    }.items():
        assert (runner / "biome" / target).read_bytes() == (
            workspace / ".github" / source
        ).read_bytes()
    log = (done.stdout + done.stderr).replace("\\", "/")
    if finding:
        assert done.returncode == 1
        assert "scripts/e2e-app.mjs" in log
        assert "finds nothing in them" not in log
        return
    assert done.returncode == 0, log
    locked = json.loads(
        (ROOT / "stacks/node/package-lock.json").read_text(encoding="utf-8")
    )
    version = locked["packages"]["node_modules/@biomejs/biome"]["version"]
    assert done.stdout.endswith(
        f"Biome {version}, with which the blueprint checks its files, finds nothing"
        " in them.\n"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("docker", "ci", "code", "calls", "said"),
    [
        (
            "",
            False,
            0,
            [
                "info",
                "buildx version",
                "info",
                "build --tag demo-project:check .",
                "run --rm demo-project:check --self-test",
            ],
            "\n== Self-test of the image\n",
        ),
        (
            '[[ "$1" != build ]] || exit 1',
            False,
            1,
            ["info", "buildx version", "info", "build"],
            "== Image\n",
        ),
        ('[[ "$1" != run ]] || exit 3', True, 3, ["info", "build", "run"], ""),
        # The Docker of Ubuntu without its builder, which knows no COPY --chmod.
        (
            '[[ "$1" != buildx ]] || exit 1',
            False,
            0,
            ["info", "buildx version"],
            "have as the package docker-buildx; the CI builds the image and runs its"
            " self-test.\n",
        ),
        # No engine that runs, such as a Docker Desktop that nobody has started.
        (
            "exit 1",
            False,
            0,
            ["info", "info"],
            "Docker is not installed or doesn't run here; the CI builds the image and"
            " runs its self-test.\n",
        ),
        (
            "exit 1",
            True,
            1,
            ["info"],
            "Building the image needs Docker, which doesn't run on this runner.\n",
        ),
    ],
    ids=[
        "passes",
        "no build",
        "self-test fails",
        "no builder",
        "no Docker",
        "no Docker in the CI",
    ],
)
def test_a_container_builds_its_image_and_runs_its_self_test(
    projects: dict[str, Path],
    tmp_path: Path,
    docker: str,
    ci: bool,
    code: int,
    calls: list[str],
    said: str,
) -> None:
    check = (projects["container"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Image"')
    end = check.index("\n# The tests of the accessibility check", start)
    script = set_up_of(check) + check[start:end]
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    log = tmp_path / "calls"
    (stubs / "docker").write_text(
        f"#!/usr/bin/env bash\necho \"$*\" >> '{log.as_posix()}'\n{docker}\n",
        encoding="utf-8",
        newline="\n",
    )
    (stubs / "docker").chmod(0o755)

    done = run_the_steps(
        repository, script, path=f"{stubs}{os.pathsep}{os.environ['PATH']}", ci=ci
    )

    assert done.returncode == code, done.stdout + done.stderr
    ran = log.read_text(encoding="utf-8").splitlines()
    assert len(ran) == len(calls), ran
    for call, start_of_it in zip(ran, calls, strict=True):
        assert call.startswith(start_of_it), ran
    assert said in done.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("npm", "code", "said"),
    [
        ("echo 'up to date'", 0, ""),
        ("echo 'npm error Missing: x@1.0.0 from lock file' >&2\nexit 1", 1, None),
        # npm passes an optional package over whose download failed, without a word.
        (
            "echo 'add @typescript/typescript-linux-x64 7.0.2'",
            1,
            "add @typescript/typescript-linux-x64 7.0.2\nnode_modules lacks these"
            " packages of package-lock.json: npm ci --ignore-scripts installs them.\n",
        ),
        # A pull moved the lock file since the last install: only a word, as the CI
        # installs what the lock file has.
        (
            "echo 'change left-pad 1.0.0 => 1.1.0'",
            0,
            "change left-pad 1.0.0 => 1.1.0\nnode_modules has other versions of these"
            " packages than package-lock.json, with which the CI runs: npm ci"
            " --ignore-scripts installs them.\n",
        ),
    ],
    ids=["locked", "not locked", "a package missing", "another version"],
)
def test_the_lock_file_of_a_node_package_locks_what_its_package_json_asks_for(
    projects: dict[str, Path], tmp_path: Path, npm: str, code: int, said: str | None
) -> None:
    # The first step of a node package, before its tools run: npm ci stops at a lock
    # file that package.json no longer agrees with, and its dry run changes nothing.
    check = (projects["node-package"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Package lock"')
    end = check.index('step "Lint and format"', start)
    assert check.index('step "Git hooks"') < start
    assert re.findall(r'^step "(.+)"$', check[start:end], re.M) == ["Package lock"]
    script = set_up_of(check) + check[start:end]
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    calls = tmp_path / "calls"
    (stubs / "npm").write_text(
        f"#!/usr/bin/env bash\necho \"$*\" >> '{calls.as_posix()}'\n{npm}\n",
        encoding="utf-8",
        newline="\n",
    )
    (stubs / "npm").chmod(0o755)

    result = run_the_steps(
        repository, script, path=f"{stubs}{os.pathsep}{os.environ['PATH']}", ci=True
    )

    assert calls.read_text(encoding="utf-8") == (
        "ci --dry-run --ignore-scripts --no-audit --no-fund\n"
    )
    assert result.returncode == code, result.stdout + result.stderr
    if said is None:
        assert "Missing: x@1.0.0 from lock file" in result.stderr
        assert "locks what" not in result.stdout
    else:
        assert result.stdout == (
            "\n== Package lock\npackage-lock.json locks what package.json asks for.\n"
            + said
        )


# The kinds whose checks need tools of their own, with a stub for each: the kind, the
# stubs of a machine that has them, what the project holds, and what the step says.
SETS_OF_TOOLS = {
    "python-package": ("ruff mypy coverage", "", "Ruff, mypy and coverage are here."),
    "github-action": ("ruff mypy coverage", "", "Ruff, mypy and coverage are here."),
    "home-assistant": ("ruff mypy coverage", "", "Ruff, mypy and coverage are here."),
    "nextcloud-app": (
        "php composer",
        "vendor/autoload.php",
        "PHP 8.3.16, Composer and the packages of composer.lock are here.",
    ),
    **{
        kind: (
            "node",
            "node_modules/x.js",
            "Node 24.1.0 and the packages of package-lock.json are here.",
        )
        for kind in (
            "node-package",
            "chrome-extension",
            "electron-app",
            "cloudflare-worker",
        )
    },
}
SAYS = {"php": "echo -n 8.3.16", "node": 'echo "${NODE:-24.1.0}"', "uname": "echo $OS"}


def step_tools(
    project: Path,
    tmp_path: Path,
    programs: str,
    holds: str = "",
    where: str = "",
    system: str = "Linux",
    **variables: str,
) -> subprocess.CompletedProcess[str]:
    """The step Tools of a project on a machine with only these programs, as stubs on
    the PATH, or in the folder where of the project, such as .venv/bin."""
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Tools"')
    script = set_up_of(check) + check[start : check.index('step "Text files"', start)]
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    for name in (".nvmrc", "composer.json"):
        if (project / name).is_file():
            shutil.copy(project / name, repository)
    if holds:
        (repository / holds).parent.mkdir(parents=True, exist_ok=True)
        (repository / holds).write_text("", encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ["uname", *programs.split()]:
        folder = repository / where if where and name != "uname" else stubs
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(
            f"#!/bin/sh\n{SAYS.get(name, 'exit 0')}\n", encoding="utf-8", newline="\n"
        )
        (folder / name).chmod(0o755)
    # The programs of the machine that runs the tests stay out of sight.
    absent = ["ruff", "mypy", "coverage", "php", "composer", "node", "uname"]
    path = path_without(
        tmp_path / "path", *[name for name in absent if name != "uname"]
    )
    assert BASH
    (repository / "scripts").mkdir()
    (repository / "scripts/steps.sh").write_text(
        # The stubs in front of the folders that the bash of Git for Windows puts first.
        f'PATH="$(cd "$STUBS" && pwd):$PATH"\n{script}',
        encoding="utf-8",
        newline="\n",
    )
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("CI", "VIRTUAL_ENV") and not name.startswith("GITHUB_")
    } | {"PATH": path, "STUBS": str(stubs), "OS": system, **variables}
    return subprocess.run(
        [BASH, "scripts/steps.sh"],
        cwd=repository,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("kind", sorted(SETS_OF_TOOLS))
def test_the_checks_begin_once_the_tools_of_the_kind_are_there(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    programs, holds, said = SETS_OF_TOOLS[kind]
    done = step_tools(projects[kind], tmp_path, programs, holds)
    assert (done.returncode, done.stdout) == (0, f"\n== Tools\n{said}\n"), done.stderr


def test_a_kind_without_tools_of_its_own_asks_for_none(
    projects: dict[str, Path],
) -> None:
    for kind in KINDS:
        check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
        steps = re.findall(r'^step "(.+)"$', check, re.M)
        assert (steps[0] == "Tools") == (kind in SETS_OF_TOOLS), kind
        assert steps[0] in ("Tools", "Text files")


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("kind", "programs", "system", "said"),
    [
        (
            "python-package",
            "ruff",
            "Linux",
            "Not installed here: mypy, coverage.\nSet the tools up once, in .venv, where"
            " these checks find them by themselves:\n  python3 -m venv .venv\n"
            "  .venv/bin/pip install --require-hashes -r requirements-dev.txt\n",
        ),
        (
            "github-action",
            "",
            "MINGW64_NT-10.0-26300",
            "  py -3 -m venv .venv\n"
            "  .venv/Scripts/pip install --require-hashes -r requirements-dev.txt\n",
        ),
        (
            "home-assistant",
            "",
            "Darwin",
            "  uv pip install --python .venv --require-hashes -r requirements-test.txt\n",
        ),
        (
            "home-assistant",
            "",
            "MINGW64_NT-10.0-26300",
            "Home Assistant doesn't run on Windows, and neither do mypy and the tests of",
        ),
        (
            "nextcloud-app",
            "",
            "Linux",
            "Not installed here: php, composer.\nInstall PHP 8.3.16 or newer and"
            " Composer, https://getcomposer.org, or run the checks in\nthe dev container",
        ),
        ("nextcloud-app", "php composer", "Linux", ":\n  composer install\n"),
        (
            "node-package",
            "",
            "Linux",
            "The checks need Node 24 or newer, https://nodejs.org; here is none.\n",
        ),
        ("cloudflare-worker", "node", "Linux", ":\n  npm ci --ignore-scripts\n"),
    ],
)
def test_the_checks_say_how_to_set_up_what_a_machine_lacks(
    projects: dict[str, Path],
    tmp_path: Path,
    kind: str,
    programs: str,
    system: str,
    said: str,
) -> None:
    # Before the first check, and not at the step of the tool, whose explanation is
    # about the code: a new contributor has done nothing wrong yet.
    done = step_tools(projects[kind], tmp_path, programs, system=system)
    assert done.returncode == 1, done.stdout + done.stderr
    assert said in done.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_name_a_node_that_is_too_old(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    done = step_tools(
        projects["node-package"], tmp_path, "node", "node_modules/x.js", NODE="22.4.1"
    )
    assert done.returncode == 1
    assert "The checks need Node 24 or newer" in done.stdout
    assert "here is 22.4.1.\n" in done.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("where", [".venv/bin", ".venv/Scripts"])
@pytest.mark.parametrize("active", [False, True])
def test_the_checks_find_the_tools_of_an_environment_that_nobody_activated(
    projects: dict[str, Path], tmp_path: Path, where: str, active: bool
) -> None:
    # Such as in the hook before a push that an IDE starts. An environment that is
    # active, somewhere else, comes first, as whoever activated it wants.
    variables = {"VIRTUAL_ENV": str(tmp_path / "another")} if active else {}
    done = step_tools(
        projects["python-package"],
        tmp_path,
        "ruff mypy coverage",
        where=where,
        **variables,
    )
    assert done.returncode == active, done.stdout + done.stderr


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("listed", [True, False])
def test_the_lint_of_a_node_package_waits_for_biome_in_its_package_json(
    projects: dict[str, Path], tmp_path: Path, listed: bool
) -> None:
    # package.json belongs to the project: one from before the blueprint brought Biome
    # lacks it, and the step says how to add it instead of failing the update.
    check = (projects["node-package"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Lint and format"')
    script = set_up_of(check) + check[start : check.index('step "Types"', start)]
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    manifest = json.loads(
        (projects["node-package"] / "package.json").read_text(encoding="utf-8")
    )
    if not listed:
        del manifest["devDependencies"]["@biomejs/biome"]
    (repository / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    calls = tmp_path / "calls"
    (stubs / "npx").write_text(
        f"#!/usr/bin/env bash\necho \"$*\" >> '{calls.as_posix()}'\n",
        encoding="utf-8",
        newline="\n",
    )
    (stubs / "npx").chmod(0o755)

    result = run_the_steps(
        repository, script, path=f"{stubs}{os.pathsep}{os.environ['PATH']}", ci=True
    )

    assert result.returncode == 0, result.stdout + result.stderr
    if listed:
        assert result.stdout == "\n== Lint and format\n"
        assert calls.read_text(encoding="utf-8") == (
            "--no -- biome ci --error-on-warnings .\n"
        )
    else:
        assert result.stdout == (
            "\n== Lint and format\npackage.json lacks @biomejs/biome, which lints and "
            "formats the code; add it: npm install --save-dev --ignore-scripts "
            "@biomejs/biome\n"
        )
        assert not calls.exists()


def renders_a_script(path: Path) -> bool:
    """Whether the file of the blueprint is, or renders as, a script with a shebang:
    a file of the template that only includes another renders as that one."""
    text = path.read_bytes()
    include = re.fullmatch(rb'\[% include "([^"]+)" -%\]\n?', text)
    if include:
        text = (ROOT / include.group(1).decode()).read_bytes()
    return text.startswith(b"#!")


# It asks Git for the modes of the files, which the copy of the mutation tests has none
# of.
@pytest.mark.mutation_unsafe
def test_every_script_of_the_blueprint_is_executable_in_git() -> None:
    # Copier gives a file of a new repository the mode that Git has for it in the
    # template, on Windows too, and the blueprint bot brings a new mode to an existing
    # repository. Git runs a hook only when it is executable: the pre-push hook was a
    # plain file, which Git on Linux, macOS, in the dev container and in Codespaces
    # skipped, so that a push went through with failing checks.
    listing = subprocess.run(
        ["git", "ls-files", "--stage", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        env=git_environment(ROOT),
    ).stdout.decode()
    modes = {}
    for entry in listing.split("\0")[:-1]:
        meta, path = entry.split("\t", 1)
        mode = meta.split(" ", 1)[0]
        # Files, not links or submodules.
        if mode in ("100644", "100755"):
            modes[path] = mode
    scripts = {path for path in modes if renders_a_script(ROOT / path)}
    executable = {path for path, mode in modes.items() if mode == "100755"}

    assert executable == scripts
    assert {
        ".githooks/pre-push",
        "template/.githooks/pre-push.jinja",
        "template/.github/sign-tag.sh.jinja",
        "template/.devcontainer/setup.sh.jinja",
        "template/scripts/check.sh.jinja",
    } <= scripts


# Copier asks Git for the modes of the files of the template, which the copy of the
# mutation tests has no Git for.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(os.name == "nt", reason="Windows has no executable files")
@pytest.mark.parametrize("kind", KINDS)
def test_every_script_of_a_new_repository_is_executable(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    modes = {
        path.relative_to(project).as_posix(): path.stat().st_mode & 0o111
        for path in text_files(project)
    }
    scripts = {
        name for name in modes if (project / name).read_bytes().startswith(b"#!")
    }

    assert {name for name, mode in modes.items() if mode} == scripts
    assert all(modes[name] == 0o111 for name in scripts)
    assert {".githooks/pre-push", ".devcontainer/setup.sh", "scripts/check.sh"} <= (
        scripts
    )


@pytest.mark.parametrize("kind", KINDS)
def test_create_commits_every_script_of_a_new_repository_as_executable(
    projects: dict[str, Path], kind: str
) -> None:
    # Copier can't give a script its executable bit on Windows, so create records it
    # before the first commit, for each of the list that the copy of its kind has.
    project = projects[kind]
    scripts = {
        path.relative_to(project).as_posix()
        for path in text_files(project)
        if path.read_bytes().startswith(b"#!")
    }

    assert {
        name for name in bootstrap.EXECUTABLES if (project / name).is_file()
    } == scripts


# It needs the modes that Copier takes from Git, which the copy of the mutation tests
# has no Git for.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the hook runs bash, Git Bash on Windows")
def test_the_hook_stops_a_push_whose_checks_fail(
    projects: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert BASH
    project = tmp_path / "project"
    remote = tmp_path / "remote.git"
    shutil.copytree(projects["generic"], project)
    # No configuration of this computer, such as signed commits, gets in the way, and
    # the hook finds the bash of the tests, Git Bash on Windows.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PATH", f"{Path(BASH).parent}{os.pathsep}{os.environ['PATH']}")

    def git(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *IDENTITY, *arguments],
            cwd=project,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    assert git("init", "--quiet", "--bare", str(remote)).returncode == 0
    # A new repository as the README starts it, with the hook turned on as
    # CONTRIBUTING.md and the dev container turn it on.
    assert git("init", "--quiet").returncode == 0
    assert git("add", "--all").returncode == 0
    assert git("commit", "--quiet", "--message", "chore: start").returncode == 0
    assert git("config", "core.hooksPath", ".githooks").returncode == 0
    # Checks that say that they ran, and fail when FAIL is set.
    (project / "scripts/check.sh").write_text(
        'echo "The checks ran."\nexit "${FAIL:-0}"\n', encoding="utf-8", newline="\n"
    )

    monkeypatch.setenv("FAIL", "1")
    failed = git("push", str(remote), "HEAD:refs/heads/main")
    monkeypatch.delenv("FAIL")
    passed = git("push", str(remote), "HEAD:refs/heads/main")

    assert failed.returncode != 0, failed.stderr
    assert "The checks ran." in failed.stdout + failed.stderr
    assert "ignored" not in failed.stderr
    assert passed.returncode == 0, passed.stderr
    assert "The checks ran." in passed.stdout + passed.stderr


# It needs the modes that Copier takes from Git, which the copy of the mutation tests
# has no Git for.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the hook runs bash, Git Bash on Windows")
def test_the_checks_of_the_hook_find_the_repository_from_its_folder(
    projects: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # In a worktree, Git hands the hook GIT_DIR, which every git of the checks would
    # follow: also git init and the commits of a test in a throwaway repository, which
    # landed in the repository that ran the checks. Only where the variables alone find
    # the repository, as for a worktree in a container, the checks keep them.
    assert BASH
    project = tmp_path / "project"
    worktree = tmp_path / "worktree"
    remote = tmp_path / "remote.git"
    shutil.copytree(projects["generic"], project)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv("PATH", f"{Path(BASH).parent}{os.pathsep}{os.environ['PATH']}")
    # Checks that say what GIT_DIR named for them.
    (project / "scripts/check.sh").write_text(
        'echo "GIT_DIR=${GIT_DIR-}."\n', encoding="utf-8", newline="\n"
    )

    def git(folder: Path, *arguments: str) -> str:
        return subprocess.run(
            ["git", *IDENTITY, *arguments],
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout.strip()

    git(project, "init", "--quiet", "--bare", str(remote))
    git(project, "init", "--quiet")
    git(project, "add", "--all")
    git(project, "commit", "--quiet", "--message", "chore: start")
    git(project, "config", "core.hooksPath", ".githooks")
    git(project, "worktree", "add", "--quiet", "-b", "change", str(worktree))
    gitdir = git(worktree, "rev-parse", "--absolute-git-dir")
    pushed = subprocess.run(
        ["git", "push", str(remote), "HEAD:refs/heads/change"],
        cwd=worktree,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    # A worktree in a container: its .git names the folder of another computer, so
    # only GIT_DIR and GIT_WORK_TREE find the repository. Git on Windows hides the file,
    # which Windows then lets no one overwrite, only delete.
    (worktree / ".git").unlink()
    (worktree / ".git").write_text(
        "gitdir: /elsewhere/.git/worktrees/worktree\n", encoding="utf-8"
    )
    contained = subprocess.run(
        [BASH, ".githooks/pre-push", str(remote), str(remote)],
        cwd=worktree,
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "GIT_DIR": gitdir, "GIT_WORK_TREE": str(worktree)},
        check=False,
    )

    assert pushed.returncode == 0, pushed.stderr
    assert "GIT_DIR=." in pushed.stdout + pushed.stderr
    assert contained.returncode == 0, contained.stderr
    assert contained.stdout == f"GIT_DIR={gitdir}.\n"
