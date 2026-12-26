"""What the tests of the template share: how they render a project, and the helpers
and constants that more than one of their files uses."""

from __future__ import annotations

import contextlib
import datetime
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import warnings
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import CodeType, SimpleNamespace
from typing import Any, NamedTuple
from unittest import mock

import pathspec
import pytest
import workflow_steps
from copier import _main as copier_main
from copier import run_copy, run_update
from jinja2 import nodes
from jinja2.sandbox import SandboxedEnvironment
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from shared import (
    blueprint_environment,
    git_environment,
    load_yaml,
    npm_ci,
    once,
    run_folder,
)
from shell import BASH, in_bash
from workflow_steps import (
    Answer,
    condition_of,
    parse,
)

import downstream
from blueprint import (
    ownership,
)
from blueprint.bot_health import (
    CRON,
    Cron,
)
from blueprint.coach import PREFIX as COACH_PREFIX

ROOT = Path(__file__).parents[2]


KINDS = [
    "home-assistant",
    "nextcloud-app",
    "github-action",
    "python-package",
    "node-package",
    "chrome-extension",
    "electron-app",
    "cloudflare-worker",
    "container",
    "generic",
]


# The kinds of the stack of Node: a package of npm, a Chrome extension, an Electron app
# and a Cloudflare Worker, which the same tools lint and check.
NODE = ("node-package", "chrome-extension", "electron-app", "cloudflare-worker")


NPM = shutil.which("npm")


# The languages that CodeQL analyzes in each kind of project by default, besides the
# workflows: a Nextcloud app has its PHP, which CodeQL doesn't know, and the
# JavaScript of its pages.
CODEQL = {
    "home-assistant": "python, actions",
    "nextcloud-app": "javascript-typescript, actions",
    "github-action": "python, actions",
    "python-package": "python, actions",
    "node-package": "javascript-typescript, actions",
    "chrome-extension": "javascript-typescript, actions",
    "electron-app": "javascript-typescript, actions",
    "cloudflare-worker": "javascript-typescript, actions",
    "container": "actions",
    "generic": "actions",
}


# The delimiters of the template; no rendered file may hold them.
LEFTOVER = re.compile(r"\{=|=\}|\[%|%\]")


GUARD = "    # Not in the blueprint itself; generated repositories don't have this line.\n    if: github.repository != 'Dennis-Otto/repo-blueprint'\n"


# The namespace of the elements of psalm.xml.
PSALM = {"psalm": "https://getpsalm.org/schema/config"}


# The settings tool, which every repository gets in .github/: the script that starts
# it and every file of its package. The mutation tests run in a copy of the repository,
# where mutmut keeps what it knows of each module next to it, as cli.py.meta and
# cli.py.spans; those are no part of the tool.
TOOL = sorted(
    [
        "blueprint.py",
        *(
            f"blueprint/{path.name}"
            for path in (ROOT / "blueprint").iterdir()
            if path.is_file() and path.suffix not in (".meta", ".spans")
        ),
    ]
)


class Template:
    """The blueprint as Copier renders it in the tests: the repository itself until the
    fixture template has made a copy of its files, which renders faster."""

    folder = ROOT


# The owner of the projects of the tests, unless a test names another: the owner of the
# blueprint, as in every repository of the Rollout. The question has no default.
OWNER = "Dennis-Otto"


# The code that Jinja compiled from each template in this process, by the settings of
# its environment and the source; see compile_once().
COMPILED: dict[tuple[object, ...], CodeType] = {}


compile_anew = SandboxedEnvironment.compile


def settings_of(environment: SandboxedEnvironment) -> tuple[object, ...]:
    """What the code that Jinja compiles from a source depends on: the syntax of the
    environment, as Jinja's own cache of lexers names it, its extensions, the filters
    and tests whose names the compiler checks, and the options of the code that it
    writes."""
    return (
        type(environment),
        environment.block_start_string,
        environment.block_end_string,
        environment.variable_start_string,
        environment.variable_end_string,
        environment.comment_start_string,
        environment.comment_end_string,
        environment.line_statement_prefix,
        environment.line_comment_prefix,
        environment.trim_blocks,
        environment.lstrip_blocks,
        environment.newline_sequence,
        environment.keep_trailing_newline,
        tuple(sorted(environment.extensions)),
        tuple(sorted(environment.filters)),
        tuple(sorted(environment.tests)),
        environment.optimized,
        environment.is_async,
        environment.autoescape,
        environment.finalize,
    )


def compile_once(
    environment: SandboxedEnvironment,
    source: str | nodes.Template,
    name: str | None = None,
    filename: str | None = None,
    raw: bool = False,
    defer_init: bool = False,
) -> str | CodeType:
    """Jinja's compile, which compiles each template once for the whole process.
    Copier makes a new environment for each project that it renders, which compiles
    every template anew, the names of the files among them: 1400 of them, two thirds
    of the time of a render. The same source compiles to the same code in an
    environment with the same settings, and the code runs in each environment apart,
    with its own values. The preprocess hooks of the environment and its extensions
    run for each source still, as Copier's yield tag resets its state in one."""
    if raw:
        return compile_anew(environment, source, name, filename, True, defer_init)
    if not isinstance(source, str):
        return compile_anew(environment, source, name, filename, False, defer_init)
    key = (settings_of(environment), source, name, filename, defer_init)
    if key in COMPILED:
        environment.preprocess(source, name, filename)
    else:
        COMPILED[key] = compile_anew(
            environment, source, name, filename, False, defer_init
        )
    return COMPILED[key]


def render(
    destination: Path,
    *,
    overwrite: bool = False,
    only: Sequence[str] = (),
    **data: str | bool,
) -> Path:
    """The project of the answers in data at destination: every file, or only the
    files at its root that only names, which takes a fraction of the time."""
    data = {"owner": OWNER, **data}
    exclude = ["*", *(f"!/{name}" for name in only)] if only else []
    with warnings.catch_warnings(), contextlib.ExitStack() as stack:
        # Uncommitted changes of a repository render too, with a warning.
        warnings.simplefilter("ignore")
        # Copier asks Git for each file that it renders whether the index of the
        # destination needs its executable bit: a process for each file, which takes
        # seconds for a project on Windows. The destination of a test is no
        # repository, where Git never needs it.
        if hasattr(copier_main, "is_git_available"):
            stack.enter_context(
                mock.patch.object(copier_main, "is_git_available", return_value=False)
            )
        # The templates that an earlier render of this process compiled already.
        stack.enter_context(
            mock.patch.object(SandboxedEnvironment, "compile", compile_once)
        )
        run_copy(
            str(Template.folder),
            destination,
            data=data,
            defaults=True,
            overwrite=overwrite,
            exclude=exclude,
            vcs_ref="HEAD",
            quiet=True,
        )
    return destination


def text_files(project: Path) -> list[Path]:
    files = []
    for path in sorted(project.rglob("*")):
        if path.is_file() and ".git" not in path.parts and path.suffix != ".png":
            files.append(path)
    return files


def workflows(project: Path) -> dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in (project / ".github/workflows").glob("*.yml")
    }


def accepted_dangerous_triggers() -> set[str]:
    """The workflows whose start on pull_request_target or workflow_run zizmor
    accepts, with the reason in its configuration."""
    zizmor = load_yaml((ROOT / ".github/zizmor.yml").read_text(encoding="utf-8"))
    return set(zizmor["rules"]["dangerous-triggers"]["ignore"])


def check_names(workflow: str) -> set[str]:
    """The checks that the jobs of a workflow report: the name of each job, or its id
    where it has none."""
    return {
        str(found.get("name", job_id))
        for job_id, found in parse(workflow)["jobs"].items()
    }


def triggers(workflow: str) -> dict[str, list[str]]:
    """The events that start a workflow, each with the lines of its settings, without
    their comments."""
    events: dict[str, list[str]] = {}
    settings: list[str] = []
    for line in workflow.split("\non:\n", 1)[1].splitlines():
        if line and not line.startswith(" "):
            break
        if re.match(r"  [\w-]+:", line):
            settings = events.setdefault(line.strip().split(":")[0], [])
        elif line.strip() and not line.lstrip().startswith("#"):
            settings.append(line)
    return events


def paths_of(workflow: str, event: str) -> list[str]:
    """The path filters of an event that starts a workflow, in their order."""
    settings = triggers(workflow)[event]
    patterns = []
    for line in settings[settings.index("    paths:") + 1 :]:
        if not line.startswith("      - "):
            break
        patterns.append(line.removeprefix("      - ").strip('"'))
    return patterns


def runs_for(patterns: list[str], changed: list[str]) -> bool:
    """Whether a change of these files starts a workflow with these path filters, as
    GitHub matches them: in their order, where a later ! takes a path out again."""

    def expression(pattern: str) -> str:
        parts = re.split(r"(\*\*/|\*\*|\*)", pattern)
        wildcards = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
        return "".join(wildcards.get(part, re.escape(part)) for part in parts)

    def included(path: str) -> bool:
        result = False
        for pattern in patterns:
            negated = pattern.startswith("!")
            if re.fullmatch(expression(pattern.removeprefix("!")), path):
                result = not negated
        return result

    return any(included(path) for path in changed)


def files_of(root: Path) -> list[str]:
    """The files of a repository, by their paths from its root: of the blueprint those
    that its Git has, of a rendered project every file on disk."""
    if root == ROOT:
        return files_of_the_blueprint()
    return files_on_disk(root)


def files_on_disk(root: Path) -> list[str]:
    """Every file in a folder, by its path from there, but those of a folder .git."""
    return [
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(root).parts
    ]


def files_of_the_blueprint(root: Path = ROOT) -> list[str]:
    """The files of the blueprint: those that its Git has, or, in a copy of it that is
    no checkout of its own, those on disk that its .gitignore leaves in. The mutation
    tests run in such a copy, mutants/, inside the checkout, where Git would answer for
    the checkout and list none of the files of the copy."""
    prefix = subprocess.run(
        ["git", "rev-parse", "--show-prefix"],
        cwd=root,
        capture_output=True,
        text=True,
        env=git_environment(root),
    )
    if prefix.returncode == 0 and not prefix.stdout.strip():
        listed = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
            env=git_environment(root),
        ).stdout
        return [name for name in listed.split("\0") if name]
    ignored = pathspec.PathSpec.from_lines(
        "gitignore", (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    )
    return [name for name in files_on_disk(root) if not ignored.match_file(name)]


def step_named(found: str | Mapping[str, Any], name: str) -> dict[str, Any]:
    """The one step of this name or id in a workflow, its text or parsed, or in a
    parsed job."""
    parsed = parse(found) if isinstance(found, str) else found
    jobs = parsed["jobs"].values() if "jobs" in parsed else [parsed]
    steps = [
        dict(step)
        for job in jobs
        for step in job.get("steps") or []
        if name in (step.get("name"), step.get("id"))
    ]
    assert len(steps) == 1, f"{len(steps)} steps are named {name!r}"
    return steps[0]


def job_with(found: str | Mapping[str, Any], name: str) -> dict[str, Any]:
    """The one job of a workflow, its text or parsed, that has a step of this name or
    id."""
    parsed = parse(found) if isinstance(found, str) else found
    jobs = [
        dict(job)
        for job in parsed["jobs"].values()
        if any(
            name in (step.get("name"), step.get("id"))
            for step in job.get("steps") or []
        )
    ]
    assert len(jobs) == 1, f"{len(jobs)} jobs have a step {name!r}"
    return jobs[0]


def names_of(settings: Mapping[str, Any]) -> list[str]:
    """The names of the steps of a parsed job, in their order: the id of one without
    a name, and the action that it uses without either."""
    return [
        step.get("name") or step.get("id") or step["uses"]
        for step in settings.get("steps") or []
    ]


def names_of_jobs(found: str | Mapping[str, Any]) -> list[str]:
    """The names of the jobs of a workflow, its text or parsed, in their order: the
    id of a job without a name."""
    parsed = parse(found) if isinstance(found, str) else found
    return [job.get("name", key) for key, job in parsed["jobs"].items()]


def app_permissions(settings: Mapping[str, Any]) -> dict[str, str]:
    """The permissions that the steps of a parsed job ask a token of an app for, by
    the inputs permission-* of actions/create-github-app-token, and by the variables
    INPUT_PERMISSION-* of their environment, which the action reads alike, for a
    permission that it has no input for."""
    found = {}
    for step in steps_using(settings, "actions/create-github-app-token"):
        for key, value in step.get("with", {}).items():
            if key.startswith("permission-"):
                found[key.removeprefix("permission-")] = value
        for key, value in (step.get("env") or {}).items():
            if key.startswith("INPUT_PERMISSION-"):
                found[key.removeprefix("INPUT_PERMISSION-").lower()] = value
    return found


def scripts_of(settings: Mapping[str, Any]) -> str:
    """The scripts of the steps of a parsed job, each on lines of its own, as bash
    gets them."""
    return "".join(
        f"\n{step['run']}" for step in settings.get("steps") or [] if "run" in step
    )


def values_of(settings: object) -> str:
    """The keys and values of a parsed workflow, job or step, each on lines of its
    own, without the comments: to look for a name or a value anywhere in it."""
    if isinstance(settings, Mapping):
        return "\n".join(
            f"{key}\n{values_of(value)}" for key, value in settings.items()
        )
    if isinstance(settings, list):
        return "\n".join(values_of(value) for value in settings)
    return str(settings)


def steps_using(settings: Mapping[str, Any], action: str) -> list[dict[str, Any]]:
    """The steps of a parsed job that use an action, such as actions/checkout."""
    return [
        dict(step)
        for step in settings.get("steps") or []
        if str(step.get("uses", "")).startswith(f"{action}@")
    ]


def script_of(found: str | Mapping[str, Any], step: str) -> str:
    """The script of the one step of this name in a workflow, its text or parsed, or
    in a parsed job, as the runner hands it to bash."""
    script: str = step_named(found, step)["run"]
    return script


# The runner of the jobs, named with its version, and the one that the Next runner
# workflow tries every week before the jobs move to it. A move changes both here.
RUNNER = "ubuntu-24.04"


NEXT_RUNNER = "ubuntu-26.04"


# The issue assistant's templates, which its check keeps equal to the action's: the
# issue assistant names their runners in its own repository.
ISSUE_ASSISTANT_WORKFLOWS = {
    "issue-assistant.yml",
    "issue-lifecycle.yml",
    "labels.yml",
    "findings.yml",
}


# Where PUBLISH_TO delivers a release, as copier.yml derives it from the kind.
PUBLISH_TARGETS = (
    "hacs",
    "nextcloud-appstore",
    "github-action",
    "pypi",
    "npm",
    "ghcr",
    "none",
)


# A host that a blocking job may reach, and the hosts for one PUBLISH_TO.
ENDPOINT = re.compile(r"(\*\.)?[a-z0-9-]+(\.[a-z0-9-]+)+:443")


PER_TARGET = re.compile(
    r"\$\{\{ vars\.PUBLISH_TO == '([a-z-]+)' && '([^']+)' \|\| '' \}\}"
)


def privileged(job: Mapping[str, Any], top: Any) -> bool:
    """Whether a job holds a secret, an OIDC token or a token that may write."""
    permissions = job.get("permissions", top)
    if permissions == "write-all" or (
        isinstance(permissions, dict) and "write" in permissions.values()
    ):
        return True
    secrets = set(re.findall(r"secrets\.(\w+)", json.dumps(job))) - {"GITHUB_TOKEN"}
    return "environment" in job or bool(secrets)


def allowed_hosts(endpoints: str, target: str) -> set[str]:
    """The hosts that harden-runner allows for a PUBLISH_TO, without their port."""
    chosen = PER_TARGET.sub(
        lambda found: found[2] if found[1] == target else "", endpoints
    )
    return {endpoint.removesuffix(":443") for endpoint in chosen.split()}


def reaches(hosts: set[str], host: str) -> bool:
    return host in hosts or any(
        allowed.startswith("*.") and host.endswith(allowed[1:]) for allowed in hosts
    )


def answers_of(project: Path) -> Mapping[str, Any]:
    """The answers of a rendered project."""
    return downstream.read(project / ".copier-answers.yml")


WAIT_FOR_DOCKER = "Wait until Harden-Runner has removed Docker"


WARM_UP = "Wait until Harden-Runner lets the hosts through"


# The step that stops a job that blocks when Harden-Runner has no agent that blocks.
MAKE_SURE = "Make sure that Harden-Runner blocks"


# The policy of the jobs that render the screenshots, which blocks once the settings
# of the project name its hosts.
BY_THE_SETTINGS = "${{ needs.start.outputs.policy }}"


def keep_the_issue_of_a_bot(
    tmp_path: Path, name: str, step: str, open_issue: str, **variables: str
) -> str:
    """Runs the step of the job report that keeps the issue of a bot, with a gh whose
    list of issues finds open_issue, and returns the calls that open, change or close
    an issue, one on each line."""
    done = workflow_steps.run_step(
        tmp_path,
        name,
        "report",
        step,
        answers=[
            Answer(
                r"api --paginate repos/o/r/issues\?state=open&per_page=100 --jq .*",
                f"{open_issue}\n",
            ),
            Answer(r"issue (create|edit|close) .*"),
        ],
        env=variables,
    )
    assert done.returncode == 0, done.stderr
    return "\n".join(done.called("issue (create|edit|close)"))


def only_the_report_writes_issues(name: str) -> None:
    """Only the job report of the workflow may write issues, which runs no code of the
    project, and it needs no other right."""
    assert "issues" not in workflow_steps.workflow(name).get("permissions", {})
    jobs = workflow_steps.workflow(name)["jobs"]
    writers = [
        job_id
        for job_id, settings in jobs.items()
        if "issues" in (settings.get("permissions") or {})
    ]
    assert writers == ["report"]
    assert jobs["report"]["permissions"] == {"issues": "write"}


# The workflow and the job that send the analysis of each tool of code scanning.
CODE_SCANNING_JOBS = {
    "CodeQL": ("codeql.yml", "codeql"),
    "zizmor": ("zizmor.yml", "zizmor"),
}


def fields_of(form: Path) -> dict[str, dict[str, Any]]:
    """The fields of an issue form, by their labels, in their order."""
    body = load_yaml(form.read_text(encoding="utf-8"))["body"]
    # GitHub refuses a form in which two fields have one id.
    ids = [field["id"] for field in body if "id" in field]
    assert len(ids) == len(set(ids))
    return {
        field["attributes"]["label"]: field
        for field in body
        if field["type"] != "markdown"
    }


# The answers of somebody who wants little and types what comes to mind: a name that
# ends with a punctuation mark, a description that Markdown would read as its own, no
# website, no discussions.
PLAIN_NAME = "Ahoy *Team* & Co!"


PLAIN_DESCRIPTION = (
    "Converts <xml> files, finds *.log and *.tmp, reads __init__ and [a](b), with"
    " `rm *.old`"
)


# The PHP extensions that a new Nextcloud app requires: those that the admin manual of
# Nextcloud 33 to 35 requires of every server, which Psalm 7.17.0 asks composer.json
# to declare before the code calls them (MissingExtensionRequirement). Four are left
# out: gd and zip, which neither the dev container nor php:8.3-cli has, so that
# composer install would stop there; posix, which PHP on Windows lacks; and json,
# which is built into PHP 8.
NEXTCLOUD_PHP_EXTENSIONS = (
    "ctype",
    "curl",
    "dom",
    "fileinfo",
    "filter",
    "libxml",
    "mbstring",
    "openssl",
    "pdo",
    "session",
    "simplexml",
    "xml",
    "xmlreader",
    "xmlwriter",
    "zlib",
)


def without_bytecode_prefix(environment: Mapping[str, str]) -> dict[str, str]:
    """The environment in which Python writes __pycache__ next to the code: without
    PYTHONPYCACHEPREFIX, which the run sets for every test, and without
    PYTHONDONTWRITEBYTECODE, which a machine may set. Either would keep __pycache__ out
    of the repository whatever the tool does."""
    return {
        name: value
        for name, value in environment.items()
        if name not in {"PYTHONPYCACHEPREFIX", "PYTHONDONTWRITEBYTECODE"}
    }


HADOLINT = re.compile(r"ghcr\.io/hadolint/hadolint:v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}")


def biome_of(
    manifest: Path, lock: Path, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """The program of the Biome that a package-lock.json pins, installed with its hash
    by npm ci, without scripts and without the other packages of the project, once for
    each version in the whole run: an Electron app locks some 300 packages, which took
    minutes to install for the one that its test runs."""
    assert NPM
    npm = NPM
    wanted = json.loads(manifest.read_text(encoding="utf-8"))["devDependencies"]
    only = {"@biomejs/biome": wanted["@biomejs/biome"]}
    locked = json.loads(lock.read_text(encoding="utf-8"))
    locked["packages"] = {
        "": {"name": locked["name"], "devDependencies": only},
        **{
            key: entry
            for key, entry in locked["packages"].items()
            if key.startswith("node_modules/@biomejs/")
        },
    }

    def install(folder: Path) -> None:
        folder.mkdir(parents=True)
        for name, data in {
            "package.json": {"name": locked["name"], "devDependencies": only},
            "package-lock.json": locked,
        }.items():
            (folder / name).write_text(json.dumps(data), encoding="utf-8")
        npm_ci(npm, folder)

    version = locked["packages"]["node_modules/@biomejs/biome"]["version"]
    folder = once(run_folder(tmp_path_factory) / f"biome-{version}", install)
    (program,) = (
        path
        for path in folder.glob("node_modules/@biomejs/cli-*/biome*")
        if path.suffix in {"", ".exe"}
    )
    return program


# The author of the commits of the tests, whatever this computer has set up.
IDENTITY = ("-c", "user.name=Dev", "-c", "user.email=dev@example.com")


def path_without(folder: Path, *commands: str) -> str:
    """A PATH without these commands, for a step that must do without them: on Linux
    and macOS a folder with a link to every other command of the PATH, and on Windows,
    which makes no links without privileges, the folders of bash and git alone, where
    the test runs only when they lack the commands."""
    if os.name == "nt":
        git = shutil.which("git")
        assert BASH
        assert git
        folders = os.pathsep.join([str(Path(BASH).parent), str(Path(git).parent)])
        if any(shutil.which(command, path=folders) for command in commands):
            pytest.skip(f"the folders of bash and git have {', '.join(commands)}")
        return folders
    folder.mkdir()
    for entry in os.environ["PATH"].split(os.pathsep):
        if not Path(entry).is_dir():
            continue
        for program in Path(entry).iterdir():
            link = folder / program.name
            if (
                program.name not in commands
                and not link.is_symlink()
                and program.is_file()
                and os.access(program, os.X_OK)
            ):
                link.symlink_to(program)
    return str(folder)


def run_the_steps(
    repository: Path,
    script: str,
    *,
    path: str | None = None,
    ci: bool = False,
    variables: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """The set-up of scripts/check.sh and steps after it, as script, in the repository:
    from a file that git leaves out, without the variables of a run of the CI or with
    those of GitHub Actions, and these variables, and with this PATH."""
    (repository / "scripts").mkdir(exist_ok=True)
    (repository / "scripts/steps.sh").write_text(script, encoding="utf-8", newline="\n")
    (repository / ".git/info").mkdir(exist_ok=True)
    (repository / ".git/info/exclude").write_text(
        "/scripts/steps.sh\n", encoding="utf-8"
    )
    environment = {
        name: value
        for name, value in os.environ.items()
        if name != "CI" and not name.startswith("GITHUB_")
    }
    if ci:
        environment |= {"CI": "true", "GITHUB_ACTIONS": "true"}
    environment |= variables or {}
    if path is not None:
        environment["PATH"] = path
    assert BASH
    return subprocess.run(
        [BASH, "scripts/steps.sh"],
        cwd=repository,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


# The kinds of projects that ship catalogs of translations.
TRANSLATED = ["home-assistant", "nextcloud-app", "chrome-extension"]


class PullRequest(NamedTuple):
    """A repository as the checkout of a pull request leaves it."""

    repository: Path
    # The squash commit that main got after the base that the event names.
    squash: str
    # The commits of the pull request, the oldest first; the last one is its head.
    commits: list[str]


def a_pull_request_on_a_newer_main(
    tmp_path: Path,
    changes: dict[str, str | None],
    *signed_off: bool,
    author: str = "Dev <dev@example.com>",
) -> PullRequest:
    """A pull request whose branch starts on a newer main than the base that its event
    names, as the branch of the release bot does when the bot builds it again. Main got
    a squash commit since that base, which deletes docs/old.md and adds docs/main.md and
    whose sign-off names another address than GitHub gives its author. The first commit
    of the pull request makes the changes; each one, by the author, has a sign-off or
    not. A change of None deletes the file, one that starts with -> moves it.
    origin/main is the base branch, HEAD the merge commit that the checkout of a pull
    request leaves."""
    repository = tmp_path / "repository"
    repository.mkdir()

    def git(*arguments: str) -> str:
        identity = ["-c", "user.name=Dev", "-c", "user.email=dev@example.com"]
        return subprocess.run(
            ["git", *identity, "-c", "commit.gpgsign=false", *arguments],
            cwd=repository,
            capture_output=True,
            check=True,
            encoding="utf-8",
        ).stdout.strip()

    def commit(message: str, *options: str) -> str:
        git("add", "--all")
        git("commit", "--quiet", "--allow-empty", "-m", message, *options)
        return git("rev-parse", "HEAD")

    git("init", "--quiet", "--initial-branch=main")
    for name in (
        "README.md",
        "docs/guide.md",
        "docs/old.md",
        "CHANGELOG.md",
        "changelog.d/old.md",
        "lychee.toml",
    ):
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        (repository / name).write_text(f"{name}\n", encoding="utf-8", newline="\n")
    commit("The base", "--signoff")
    (repository / "docs/old.md").unlink()
    (repository / "docs/main.md").write_text("main\n", encoding="utf-8", newline="\n")
    # GitHub authors a squash commit with the noreply address of the account, while
    # the sign-off of its pull request names the address of the commits there.
    squash = commit(
        "fix: a change of main (#1)\n\nSigned-off-by: Dev <dev@example.com>",
        "--author=Dev <1+dev@users.noreply.github.com>",
    )
    git("switch", "--quiet", "--create", "feature")
    for name, content in changes.items():
        path = repository / name
        if content is None:
            path.unlink()
        elif content.startswith("->"):
            git("mv", name, content.removeprefix("->"))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
    commits = [
        commit(
            f"Commit {number} of the pull request",
            f"--author={author}",
            *(["--signoff"] if signed else []),
        )
        for number, signed in enumerate(signed_off, start=1)
    ]
    git("update-ref", "refs/remotes/origin/main", "main")
    git("switch", "--quiet", "--detach", "main")
    git("merge", "--quiet", "--no-ff", "-m", "Merge the pull request", commits[-1])
    return PullRequest(repository, squash, commits)


# Each curl of a script or of a step, with the lines it continues on; not one that a
# comment names.
CURL = re.compile(r"^[^#\n]*?\bcurl ((?:.*\\\n)*.*)$", re.MULTILINE)


def run_workflow_step(
    tmp_path: Path,
    script: str,
    cwd: Path,
    tools: dict[str, str],
    without: tuple[str, ...] = (),
    **variables: str,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Runs the script of a step as GitHub does, with bash -e and stand-ins for its
    tools, which write what they are called with to $CALLS, and without the variables
    named; the result, and the calls. The stand-ins come first on the PATH even in the
    bash of Git for Windows, which puts its own curl in front of it (in_bash)."""
    step = tmp_path / "step.sh"
    step.write_text(script, encoding="utf-8", newline="\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool, body in tools.items():
        (bin_dir / tool).write_text(
            f'#!/usr/bin/env bash\necho "{tool} $*" >> "$CALLS"\n{body}',
            encoding="utf-8",
            newline="\n",
        )
        (bin_dir / tool).chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    environment = {
        **{key: value for key, value in os.environ.items() if key not in without},
        "STUBS": bin_dir.as_posix(),
        "CALLS": calls.as_posix(),
        **variables,
    }
    result = subprocess.run(
        in_bash("-e", step.as_posix()),
        cwd=cwd,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return result, calls.read_text(encoding="utf-8").splitlines()


def footer_of(project: Path) -> list[str]:
    """The addresses of the links in the footer that the hooks of the website of
    project give every page, with the addresses of its mkdocs.yml."""
    spec = importlib.util.spec_from_file_location(
        f"hooks_of_{re.sub(r'\W', '_', project.name)}",
        project / ".github/mkdocs_blueprint.py",
    )
    assert spec is not None
    assert spec.loader is not None
    hooks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hooks)
    text = (project / "mkdocs.yml").read_text(encoding="utf-8")
    addresses = dict(re.findall(r"^(site_url|repo_url): (\S+)$", text, re.M))
    config = SimpleNamespace(
        config_file_path=str(project / "mkdocs.yml"),
        docs_dir=str(project / "docs"),
        site_url=addresses["site_url"],
        repo_url=addresses["repo_url"],
        edit_uri=None,
        theme={"language": "en"},
        plugins={},
        extra={},
        extra_css=[],
        extra_javascript=[],
        nav=None,
    )
    hooks.on_config(config)
    return [link["link"] for link in config.extra.get("social", [])]


def scheduled_runs_a_week(root: Path) -> dict[str, int]:
    """The runs that the schedules of each workflow of a repository start in a week."""
    week = [
        datetime.date(2026, 10, 12) + datetime.timedelta(days=day) for day in range(7)
    ]
    runs: dict[str, int] = {}
    for name, text in workflows(root).items():
        for line in CRON.findall(text):
            cron = Cron.parse(line)
            assert cron, (name, line)
            times = len(cron.hours) * len(cron.minutes)
            runs[name] = runs.get(name, 0) + times * sum(map(cron.runs_on, week))
    return runs


# The group of what the workflows of every repository run, in the blueprint.
WORKFLOW_TOOLS = "the tools of the workflows"


def renovate_rules(text: str) -> dict[str, Any]:
    """The rules of a .json5 file of Renovate: JSON with comments, names without
    quotes and commas before a closing bracket."""
    out, position = [], 0
    token = re.compile(
        r'(?P<string>"(?:[^"\\]|\\.)*")|(?P<comment>//[^\n]*)'
        r"|(?P<name>[A-Za-z_$][\w$]*)(?=\s*:)|(?P<comma>,(?=\s*[}\]]))"
    )
    for found in token.finditer(text):
        out.append(text[position : found.start()])
        if found["string"]:
            out.append(found["string"])
        elif found["name"]:
            out.append(json.dumps(found["name"]))
        position = found.end()
    out.append(text[position:])
    rules = json.loads("".join(out))
    assert isinstance(rules, dict)
    return rules


RENOVATE_LIST = "List the repositories that have rules for Renovate"


RENOVATE_LISTING = r"api --paginate installation/repositories --jq .*"


# An app with its name and two numbers, as a foreign owner answers them.
OCTO_APP: dict[str, Any] = {
    "release_app": "octo-org-release-automation",
    "release_app_client_id": "Iv23liOcto",
    "release_app_id": "12345",
}


def answered(folder: Path, typed: Mapping[str, str], **data: str) -> dict[str, Any]:
    """The answers of a person at the console: Copier asks each question that data
    doesn't answer and gets the keys typed for it and Enter, which alone takes the
    default. It writes no file."""
    ask = copier_main.unsafe_prompt  # type: ignore[attr-defined]

    def prompt(questions: list[dict[str, Any]], answers: Mapping[str, Any]) -> Any:
        with (
            create_pipe_input() as keys,
            create_app_session(input=keys, output=DummyOutput()),
        ):
            keys.send_text(typed.get(questions[0]["name"], "") + "\r")
            return ask(questions, answers=answers)

    with (
        warnings.catch_warnings(),
        mock.patch.object(copier_main, "unsafe_prompt", prompt),
    ):
        warnings.simplefilter("ignore")
        worker = run_copy(
            str(Template.folder),
            folder,
            data={"description": "A demo.", **data},
            vcs_ref="HEAD",
            pretend=True,
            quiet=True,
        )
    return dict(worker.answers.combined)


# A name and a description with what each kind of file quotes in its own way: the
# quotes of JSON, TOML, Python and the Dockerfile, the markup of XML and HTML, the
# variables of Docker and the shell, and a quote at the end of a docstring.
HOSTILE_NAME = 'Demo "Quoted" & <Tagged> $USER Project of Paperless Documents'


def moved(cron: str, slot: int) -> str:
    """A cron of the blueprint in a slot of schedules: one of days of the week as many
    days later, and every one 8 minutes later for each, within its hour and never on the full one."""
    minute, hour, day, month, weekday = cron.split(" ")
    minute = str((int(minute) - 1 + 8 * slot) % 59 + 1)
    if weekday != "*":
        days = sorted((int(each) + slot) % 7 for each in weekday.split(","))
        weekday = ",".join(map(str, days))
    return " ".join([minute, hour, day, month, weekday])


def slot_of(owner: str, name: str) -> int:
    """The slot of the schedules of the repository owner/name, as copier.yml computes
    it."""
    questions = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    template = blueprint_environment().from_string(
        questions["schedule_slot"]["default"]
    )
    blueprint_owner = questions["blueprint_owner"]["default"]
    text = template.render(
        owner=owner, project_slug=name, blueprint_owner=blueprint_owner
    )
    return int(text)


def project_slot(project: Path) -> int:
    """The slot of the schedules of a rendered project, from its answers."""
    answers = downstream.read(project / ".copier-answers.yml")
    return slot_of(str(answers["owner"]), str(answers["project_slug"]))


def in_slot(workflow: str, slot: int) -> str:
    """A workflow of the blueprint as the template renders it in a slot of schedules."""
    return re.sub(
        r'^( +- cron: ")([^"]+)(")$',
        lambda found: found[1] + moved(found[2], slot) + found[3],
        workflow,
        flags=re.M,
    )


def section_of(text: str, heading: str) -> str:
    """A section of a page, from its heading up to the next one."""
    start = text.index(f"\n{heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


# The workflows of the required checks besides the tests, the same in every repository.
OTHER_CHECKS = {
    "CodeQL",
    "Docs",
    "Lint",
    "Pull request title",
    "Quick checks",
}


# The workflows of the scanners of the pull requests that change what they read, and of
# zizmor, whose analysis the rules of main wait for; the PR coach reports them too.
SCANNER_WORKFLOWS = {"Fuzzing", "Links", "OSV-Scanner", "Workflow security"}


def watched_after_the_checks(workflow: str) -> set[str]:
    watched = re.search(r"^    workflows: \[(.+)\]$", workflow, re.MULTILINE)
    assert watched
    return set(watched[1].split(", "))


def after_the_checks_job(name: str) -> dict[str, Any]:
    """A job of the bots after the checks, parsed."""
    return workflow_steps.job("after-checks.yml", name)


def left_alone_by_the_flaky_test_bot(job: Mapping[str, Any]) -> set[str]:
    """The workflows whose runs a parsed job of the flaky-test bot leaves alone."""
    listed = re.search(
        r"!contains\(fromJSON\('(\[.+?\])'\), github\.event\.workflow_run\.name\)",
        condition_of(job),
    )
    assert listed, job
    return set(json.loads(listed[1]))


EXPLAIN_COMMENT = (
    "      # The PR coach: what failed, why it matters and how to fix it, in the summary\n"
    "      # of the check and as its annotation, from .github/checks.toml.\n"
)


# The line of each step of the PR coach that passes without blueprint.py, as after a
# checkout that failed: the flaky-test bot would count its exit as a command of the
# code without a log (#1095).
NO_BLUEPRINT_PY = (
    '[[ -f "$script" ]] || { echo "No blueprint.py: the checkout failed, so the PR'
    ' coach has nothing to explain."; exit 0; }'
)


def explain_step(check: str, python: str = "python3") -> dict[str, Any]:
    """The last step of the job of a check, parsed: the PR coach explains its
    failure."""
    return {
        "name": "Explain the failure",
        "if": "failure()",
        "env": {"CHECK": check},
        "run": "script=.github/blueprint.py\n"
        '[[ -f "$script" ]] || script=blueprint.py\n'
        f"{NO_BLUEPRINT_PY}\n"
        f'{python} "$script" coach explain "$CHECK"\n',
    }


def for_the_job(job: Mapping[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    """The step as a job has it: one that makes sure that Harden-Runner blocks
    explains no failure when that step stopped it, since it would run without the
    block, and the step's own annotation says why (decision 0134)."""
    if any(found.get("id") == "blocks" for found in job["steps"]):
        return {**step, "if": f"{step['if']} && steps.blocks.outcome != 'failure'"}
    return step


def comments_before(workflow: str, step: str) -> list[str]:
    """The comment above each step of this name, in the order of the text of the
    workflow, where alone its comments are."""
    return re.findall(
        rf"((?:^      #.*\n)*)^      - name: {re.escape(step)}\n", workflow, re.M
    )


def explained_under_their_comments(workflow: str) -> None:
    """Each step of the PR coach in a workflow is the last of its job, under the
    comment that says what the coach does: for the checks of the job, or for the
    job itself."""
    explaining = [
        job["steps"][-1]
        for job in parse(workflow)["jobs"].values()
        if job.get("steps") and job["steps"][-1].get("name") == "Explain the failure"
    ]
    assert comments_before(workflow, "Explain the failure") == [
        PARTS_COMMENT if "FAILED" in step["env"] else EXPLAIN_COMMENT
        for step in explaining
    ]


PARTS_COMMENT = (
    "      # The PR coach: what failed, why it matters and how to fix it, in the summary\n"
    "      # of the check and as its annotation, from .github/checks.toml: each check\n"
    "      # of the job that failed, or the job itself when none of them did.\n"
)


def job_expression(condition: str) -> Callable[[dict[str, Any]], bool]:
    """The if of a job as a function of the fields of the run of its event: the few
    operators that the conditions after the checks use, read as GitHub reads them. A list
    of fromJSON and the heads of the open pull requests are lists in Python as well."""
    python = condition.replace("github.event.repository.fork", "False")
    python = re.sub(
        r"contains\(fromJSON\('(\[[^\]]*\])'\), ([\w.]+)\)",
        lambda found: f"({found[2]} in {found[1]})",
        python,
    )
    python = re.sub(
        r"contains\(github\.event\.workflow_run\.pull_requests\.\*\.head\.sha, ([\w.]+)\)",
        lambda found: f"({found[1]} in run['heads'])",
        python,
    )
    python = python.replace("github.event.repository.default_branch", "'main'")
    python = python.replace("github.repository", "'owner/repo'")
    # The head of the default branch, on which the bots after the checks run.
    python = python.replace("github.sha", "run['main']")
    python = re.sub(
        r"github\.event\.workflow_run\.([\w.]+)",
        lambda found: f"run[{found[1]!r}]",
        python,
    )
    python = re.sub(
        r"(starts|ends)With\(([^,()]+), ('[^']*')\)",
        lambda found: f"{found[2]}.{found[1]}with({found[3]})",
        python,
    )
    python = python.replace("&&", " and ").replace("||", " or ")
    python = re.sub(r"!(?!=)", " not ", python)

    def evaluate(run: dict[str, Any]) -> bool:
        return bool(eval(python, {"run": run}))

    return evaluate


def pulls_of(head: str) -> str:
    """The call that asks GitHub for the open pull request of a branch, by its owner and
    name. By the commit, GitHub names none from a fork: commits/SHA/pulls answered []
    for each open pull request from a fork of cli/cli and copier-org/copier."""
    return (
        rf"api --method GET repos/o/r/pulls -f state=open -f head={re.escape(head)}"
        r" -f per_page=100 --jq .+"
    )


RACED = "Canceling since a higher priority waiting request for CodeQL-136 exists"


OUT_OF_TIME = "The job has exceeded the maximum execution time of 5m0s"


def watched_by_bot_health(root: Path) -> set[str]:
    text = (root / ".github/workflows/bot-health.yml").read_text(encoding="utf-8")
    watched = re.search(r"^    workflows: \[(.+)\]$", text, re.MULTILINE)
    assert watched
    return set(watched[1].split(", "))


# jq, which gh runs for its option --jq: the steps that rely on its filters run with
# it, on Linux and wherever else it is installed.
JQ = shutil.which("jq")


WITH_JQ = pytest.mark.skipif(
    BASH is None or JQ is None, reason="the step runs in bash, with the jq of gh"
)


# The open issues of the repository, which a bot looks through for its own.
OPEN_ISSUES = "repos/o/r/issues?state=open&per_page=100"


def gh_answers(answers: Mapping[str, object]) -> list[Answer]:
    """How the fake gh answers the steps of the bots, by the answers of a test: a call
    of the API by its path, such as repos/o/r/pulls/7/files or graphql, any other
    command by its first two words, such as issue view, with JSON through the filter
    of --jq as gh prints it, or with a text as it is. An answer whose key ends in
    .error is the error of gh, which fails. OPEN_ISSUES answers the look of a bot for
    its own issue, with issues that a bot opened unless they name another author. A
    call that starts the failed jobs again, comments or opens an issue needs no
    answer."""
    found = []
    for key, answer in answers.items():
        name = key.removesuffix(".error")
        if name == OPEN_ISSUES and isinstance(answer, list):
            answer = [{"user": {"type": "Bot"}, **issue} for issue in answer]
        pattern = (
            rf"{re.escape(name)}(?: .*)?"
            if " " in name
            else rf"api(?: .*)? {re.escape(name)}(?: .*)?"
        )
        if key.endswith(".error"):
            found.append(Answer(pattern, err=str(answer), code=1))
        elif isinstance(answer, str):
            found.append(Answer(pattern, answer))
        else:
            found.append(Answer(pattern, json=answer))
    return [*found, Answer(r"(?:run rerun|issue comment|issue create) .*")]


def written_by(result: workflow_steps.StepResult) -> dict[str, str]:
    """What gh was given to write, by the first two words of its command, such as
    issue-comment, from --body or --body-file, and what the calls of the API read
    from --input, one after the other, as input."""
    written: dict[str, str] = {}
    for call, read in zip(result.calls, result.read, strict=True):
        if call[0] == "api":
            if "--input" in read:
                written["input"] = written.get("input", "") + read["--input"]
            continue
        key = "-".join(call[:2])
        if "--body-file" in read:
            written[key] = read["--body-file"]
        elif "--body" in call:
            written[key] = call[call.index("--body") + 1]
    return written


TIMED_OUT = "The job has exceeded the maximum execution time of 30m0s"


CANCELLED = "The operation was canceled."


EXITED = "Process completed with exit code 1."


def run_after_the_checks(
    tmp_path: Path,
    job: str,
    step: str,
    answers: Mapping[str, object],
    stubs: Mapping[str, str] | None = None,
    files: Mapping[str, str] | None = None,
    root: Path = workflow_steps.ROOT,
    env: Mapping[str, str] | None = None,
    **variables: str,
) -> workflow_steps.StepResult:
    """Runs a step of a bot after the checks, as GitHub does, with the fake gh, which
    answers as gh_answers() says, these stubs of other commands, and these files of
    the workspace or of $RUNNER_TEMP; the run is run 5 of CI (python), the workflow 3,
    for the commit abc1234def of the branch feature of o/r, which ended on 12 October
    2026, unless the
    variables say otherwise. The workflow is the blueprint's, or that of the project
    at root."""
    return workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        job,
        step,
        answers=gh_answers(answers),
        env={
            "RUN": "5",
            # The report follows a run that passed when it ran again.
            "ATTEMPT": "2" if job == "report" else "1",
            "NAME": "CI (python)",
            "WHEN": "2026-10-12T09:20:00Z",
            "BRANCH": "feature",
            "HEAD_REPO": "o/r",
            "SHA": "abc1234def",
            "WORKFLOW": "3",
            "WORKFLOW_PATH": ".github/workflows/ci.yml",
            **variables,
            **(env or {}),
        },
        stubs=stubs,
        files=files,
        root=root,
    )


def run_a_bot_after_the_checks(
    tmp_path: Path,
    job: str,
    step: str,
    answers: Mapping[str, object],
    stubs: Mapping[str, str] | None = None,
    root: Path = workflow_steps.ROOT,
    **variables: str,
) -> tuple[list[str], str, dict[str, str]]:
    """Runs a step of a bot after the checks, which passes; returns the calls of gh,
    the summary of the step and what gh was given to write."""
    done = run_after_the_checks(
        tmp_path, job, step, answers, stubs, None, root, env=variables
    )
    assert done.returncode == 0, done.stderr
    return done.commands, done.summary, written_by(done)


def job_of_a_run(
    number: int, name: str, conclusion: str, *steps: tuple[str, str]
) -> dict[str, object]:
    """A job as the API of the workflow runs answers it: one that a runner took has a
    step at least, that of its set-up, unless the test names its steps."""
    taken = steps or (("Set up job", "success"),)
    return {
        "id": number,
        "name": name,
        "conclusion": conclusion,
        "html_url": f"https://github.com/o/r/actions/runs/5/job/{number}",
        "steps": [{"name": step, "conclusion": result} for step, result in taken],
    }


def annotations_of_a_job(*messages: str) -> list[dict[str, str]]:
    """The annotations of a job: its failures, and a notice of the runner."""
    return [
        *({"annotation_level": "failure", "message": message} for message in messages),
        {"annotation_level": "notice", "message": "The ubuntu-latest label moves on."},
    ]


# What a job says that the step "Make sure that Harden-Runner blocks" stopped.
STOPPED_BY_THE_CHECK = (
    "Harden-Runner couldn't download its agent, mostly in an outage of GitHub"
    " (https://www.githubstatus.com), so this job would reach every host, and it stops"
    " here instead. That is no problem of the change: run the job again."
)


def variants_of_a_run(
    jobs: str, leg: str, messages: tuple[str, ...], first: int
) -> dict[str, object]:
    """The jobs of a run of Variants that was cancelled, such as run 38396054999, whose
    legs a newer run cancelled: a leg that ended as given, one that was cancelled with
    the messages in its step, and the job that waits for the legs, which failed because
    they did not pass."""
    answers: dict[str, object] = {
        jobs: {
            "jobs": [
                job_of_a_run(first, "variant (generic)", leg),
                job_of_a_run(
                    first + 1,
                    "update (generic)",
                    "cancelled",
                    ("Set up job", "success"),
                    ("Update the project", "cancelled"),
                ),
                job_of_a_run(first + 2, "variants", "failure", ("Check", "failure")),
            ]
        },
        f"repos/o/r/check-runs/{first + 1}/annotations": annotations_of_a_job(
            *messages
        ),
        f"repos/o/r/check-runs/{first + 2}/annotations": annotations_of_a_job(EXITED),
    }
    if leg == "cancelled":
        answers[f"repos/o/r/check-runs/{first}/annotations"] = annotations_of_a_job(
            *messages
        )
    return answers


# The first attempt of a run of the tests, which passed when it ran again: a test that
# failed, a job that ran out of time, one that failed in its build, one without a log,
# and jobs that passed or that the failure of another cancelled.
FIRST_ATTEMPT: dict[str, object] = {
    "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
    "repos/o/r/actions/runs/5/attempts/1/jobs": {
        "jobs": [
            job_of_a_run(
                11,
                "test (3.12)",
                "failure",
                ("Set up Python", "success"),
                ("Run the tests", "failure"),
                ("Post Set up Python", "skipped"),
            ),
            job_of_a_run(12, "test (3.13)", "success", ("Run the tests", "success")),
            job_of_a_run(
                13,
                "e2e (Safari)",
                "cancelled",
                ("Start Home Assistant", "success"),
                ("Run the browser tests", "cancelled"),
            ),
            job_of_a_run(
                14, "e2e (Chrome)", "cancelled", ("Run the browser tests", "cancelled")
            ),
            job_of_a_run(
                15, "build", "failure", ("Pull", "failure"), ("Build", "failure")
            ),
            job_of_a_run(16, "docs", "failure", ("Build the website", "failure")),
        ]
    },
    "repos/o/r/check-runs/11/annotations": annotations_of_a_job(EXITED),
    "repos/o/r/check-runs/13/annotations": annotations_of_a_job(TIMED_OUT, CANCELLED),
    "repos/o/r/check-runs/14/annotations": annotations_of_a_job(CANCELLED),
    "repos/o/r/check-runs/15/annotations": annotations_of_a_job(
        EXITED, "Error: the image   could not\nbe pulled"
    ),
    "repos/o/r/check-runs/16/annotations": annotations_of_a_job(EXITED),
    "repos/o/r/actions/jobs/11/logs": (
        "2026-10-12T09:15:58.0000000Z ===== short test summary info =====\n"
        "2026-10-12T09:15:58.0000001Z \x1b[31mFAILED\x1b[0m"
        " tests/test_cards.py::test_board[dark] - AssertionError: assert 1 == 2\n"
        "2026-10-12T09:15:58.0000002Z FAILED tests/test_cards.py::test_score - TimeoutError\n"
        "2026-10-12T09:15:58.0000003Z ERROR    homeassistant.setup:setup.py:12 no test\n"
    ),
    "repos/o/r/actions/jobs/13/logs": "2026-10-12T09:15:58.0000000Z Open the board\n",
    "repos/o/r/actions/jobs/15/logs": "2026-10-12T09:15:58.0000000Z Pull the image\n",
}


def command(*script: str, printed: Sequence[str] = ()) -> list[str]:
    """The section of a step that runs a command, as the runner writes it: its first
    line after ##[group]Run, the whole command and its shell in the group, then what
    it printed."""
    return [
        f"##[group]Run {script[0]}",
        *script,
        "shell: /usr/bin/bash -e {0}",
        "env:",
        "  GH_TELEMETRY: false",
        "##[endgroup]",
        *printed,
    ]


def action(uses: str, *printed: str) -> list[str]:
    """The section of a step that runs an action, with its inputs in the group."""
    return [
        f"##[group]Run {uses}",
        "with:",
        "  retention-days: 14",
        "##[endgroup]",
        *printed,
    ]


def failed(*text: str) -> list[dict[str, str]]:
    """Annotations of a job of the level failure, without a title, at no file."""
    return [{"annotation_level": "failure", "message": message} for message in text]


# What the error of the variants says, which only sums up the jobs that it needs.
SUMS_UP = "this job only sums up the jobs that it needs"


def explained(*messages: str) -> list[dict[str, str]]:
    """The annotations of a failed job of a check, with the PR coach's explanation of
    the check, as a real one has them."""
    return [
        {
            "annotation_level": "failure",
            "title": f"{COACH_PREFIX}A new repository of one kind",
            "path": ".github",
            "message": "A new repository of one kind failed its checks.",
        },
        *annotations_of_a_job(*messages),
    ]


RENDERS_ONE_AT_A_TIME = {
    "group": "${{ github.workflow }}-${{ github.event_name == 'workflow_dispatch'"
    " && 'render' || github.run_id }}",
    "cancel-in-progress": False,
}


# A newer push of a pull request cancels its older run; every other run, that of a
# push among them, is in a group of its own.
ONE_GROUP_PER_PULL_REQUEST = {
    "group": "${{ github.workflow }}-${{ github.event.pull_request.number"
    " || github.run_id }}",
    "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
}


def a_change(tmp_path: Path, before: Sequence[str], after: Sequence[str]) -> Path:
    """A repository whose HEAD has the files after, on top of a commit with the files
    before, as the checkout of a pull request leaves its merge commit on top of main.
    Every file has the same text, so a file in both is unchanged and one that only
    changes its name is a rename."""
    repository = tmp_path / "repository"
    repository.mkdir()

    def git(*arguments: str, data: bytes = b"") -> str:
        identity = ["-c", "user.name=Dev", "-c", "user.email=dev@example.com"]
        done = subprocess.run(
            ["git", *identity, "-c", "commit.gpgsign=false", *arguments],
            cwd=repository,
            input=data,
            capture_output=True,
            check=True,
        )
        return done.stdout.decode("utf-8").strip()

    def commit(files: Sequence[str], message: str) -> None:
        for path in repository.iterdir():
            if path.is_dir() and path.name != ".git":
                shutil.rmtree(path)
            elif path.is_file():
                path.unlink()
        for name in files:
            (repository / name).parent.mkdir(parents=True, exist_ok=True)
            (repository / name).write_text("x\n", encoding="utf-8", newline="\n")
        # Into the index as they are, also those that a .gitignore names, and without
        # opening a file: git add can't open one whose path is longer than 260
        # characters on Windows, as the longest names of template/ are in a temporary
        # folder there, unless core.longpaths is true, which a configuration of the
        # machine can set to false over that of the repository.
        git("read-tree", "--empty")
        entries = "".join(f"100644 {blob}\t{name}\n" for name in files)
        git("update-index", "--add", "--index-info", data=entries.encode("utf-8"))
        parents = ["-p", "HEAD"] if commits else []
        commits.append(git("commit-tree", git("write-tree"), *parents, "-m", message))
        git("update-ref", "HEAD", commits[-1])

    git("init", "--quiet", "--initial-branch=main")
    blob = git("hash-object", "-w", "--stdin", data=b"x\n")
    commits: list[str] = []
    commit(before, "main")
    commit(after, "The merge of the pull request")
    return repository


def stub(stubs: Path, name: str, calls: Path, body: str = "") -> None:
    (stubs / name).write_text(
        "#!/usr/bin/env bash\n"
        f"{body}\n"
        f"printf '%s\\n' {name} \"$@\" >> '{calls.as_posix()}'\n"
        'exit "${STATUS:-0}"\n',
        encoding="utf-8",
        newline="\n",
    )
    (stubs / name).chmod(0o755)


UV_PIP = re.compile(r"\buv pip install (?:--system|--python \S+) (.+)")


LOCK = re.compile(r"[\w./-]*requirements[\w.-]*\.txt")


def matches_glob(pattern: str, path: str) -> bool:
    """Whether a pattern of @actions/glob, as setup-uv reads its cache-dependency-glob,
    matches a path from the root of the workspace."""
    parts = re.split(r"(\*\*/|\*)", pattern)
    wildcards = {"**/": "(?:.*/)?", "*": "[^/]*"}
    expression = "".join(wildcards.get(part, re.escape(part)) for part in parts)
    return re.fullmatch(expression, path) is not None


# What Docker said in each try of a Variants run whose registry, ghcr.io, didn't
# answer (#1153).
REGISTRY_TIMEOUT = (
    'docker: Error response from daemon: Get "https://ghcr.io/v2/": context deadline'
    " exceeded\n\nRun 'docker run --help' for more information\n"
)


HACS = "Validate the HACS metadata"
HASSFEST = "Validate the integration"
# What the action of HACS printed on 26 December 2026 in
# Dennis-Otto/homedarts-for-autodarts, cut to its errors, when raw.githubusercontent.com
# answered with a 503 (run 52007950888) and when it closed the connection (run
# 51994905666): hacs.json didn't arrive in the first one either.
HACS_503 = """\
::INFO:: <Validation archived> completed
::ERROR:: Download failed - Got status code 503 when trying to download \
https://raw.githubusercontent.com/spdx/license-list-data/31ba1a5/json/licenses.json
custom_components.hacs.exceptions.HacsException: Got status code 503 when trying to \
download https://raw.githubusercontent.com/spdx/license-list-data/31ba1a5/json/licenses.json
::ERROR:: <Validation license> failed:  Could not fetch the SPDX license list (More \
info: https://hacs.xyz/docs/publish/include#check-license )
::ERROR:: <Validation hacsjson> failed:  The repository has an invalid 'hacs.json' \
file (More info: https://hacs.xyz/docs/publish/include#check-hacs-manifest )
::ERROR:: <Integration o/r> 2/10 checks failed
"""
HACS_RESET = """\
::ERROR:: Download failed - Cannot connect to host raw.githubusercontent.com:443 \
ssl:default [Connection reset by peer]
ConnectionResetError: [Errno 104] Connection reset by peer
::ERROR:: <Validation license> failed:  Could not fetch the SPDX license list (More \
info: https://hacs.xyz/docs/publish/include#check-license )
::INFO:: <Validation hacsjson> completed
::ERROR:: <Integration o/r> 1/10 checks failed
"""


def validated(
    tmp_path: Path,
    step: str,
    *tries: tuple[int, str],
    files: Mapping[str, str] | None = None,
) -> workflow_steps.StepResult:
    """Runs the step of HACS or of hassfest of ci-home-assistant.yml, whose container
    ends with the code and the output of each of these tries in turn. A try more fails
    the test, as the stub has no output for it."""
    planned = {
        f"$RUNNER_TEMP/{name}-{number}": text
        for number, (code, output) in enumerate(tries, 1)
        for name, text in (("code", str(code)), ("output", output))
    }
    docker = (
        'number=$(($(cat "$RUNNER_TEMP/tries" 2>/dev/null || echo 0) + 1))\n'
        'echo "$number" > "$RUNNER_TEMP/tries"\n'
        'cat "$RUNNER_TEMP/output-$number" || exit 99\n'
        'exit "$(cat "$RUNNER_TEMP/code-$number")"'
    )
    return workflow_steps.run_step(
        tmp_path,
        "ci-home-assistant.yml",
        "home-assistant",
        step,
        stubs={
            "docker": workflow_steps.recording("docker", docker),
            "sleep": workflow_steps.recording("sleep"),
        },
        env={"GITHUB_EVENT_PATH": "/event.json"},
        files={**planned, **(files or {})},
    )


def logged_by_the_runner(printed: str) -> list[str]:
    """The lines of a log for what a step printed: the runner takes ::error:: and the
    other commands, whatever their case, and none until the token that ends
    ::stop-commands::, where each line stays as it is."""
    lines = []
    token = None
    for line in printed.splitlines():
        if token is not None:
            if line == f"::{token}::":
                token = None
                continue
        elif line.startswith("::stop-commands::"):
            token = line.removeprefix("::stop-commands::")
            continue
        elif found := re.match(
            r"::(error|warning|notice)(?: [^:]*)?::(.*)", line, re.I
        ):
            line = f"##[{found[1].lower()}]{found[2]}"
        lines.append(line)
    assert token is None, "the runner takes no command of the steps after it"
    return lines


# The answers of each canary of .github/fleet.toml, a repository that takes the
# blueprint, by the name of the repository; the Rollout brings it every release.
ANSWERS = {
    path.stem: downstream.read(path)
    for path in sorted((ROOT / "tests/answers").glob("*.yml"))
}


class GuideReleases:
    """The questions and the guide of the blueprint with releases, whose guide a test
    writes, and a repository made from it: Copier in full, as the blueprint bot runs it,
    on the one file that it merges here, as the others take seconds to render."""

    MARKS = f"{ownership.RELEASES_START}\n{ownership.RELEASES_END}\n\n"

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        # What the update step of the bot sets, for Git in the background and Copier.
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "maintenance.auto")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", "false")
        self.blueprint = folder / "blueprint"
        self.project = folder / "project"
        self.project.mkdir()
        self.template = self.blueprint / "template/CONTRIBUTING.md.jinja"
        self.template.parent.mkdir(parents=True)
        (self.blueprint / ".github").mkdir()
        shutil.copy(ROOT / "copier.yml", self.blueprint)
        shutil.copy(ROOT / ".github/fleet.toml", self.blueprint / ".github")
        # Line ends of Git on Windows that merge a whole file into one conflict.
        shutil.copy(ROOT / ".gitattributes", self.blueprint)
        shutil.copy(ROOT / ".gitattributes", self.template.parent)
        shutil.copy(ROOT / "template/CONTRIBUTING.md.jinja", self.template)
        shutil.copy(ROOT / "template/.copier-answers.yml.jinja", self.template.parent)
        self.target = self.project / "CONTRIBUTING.md"
        self.current = self.template.read_text(encoding="utf-8")
        self.git(self.blueprint, "init", "--quiet", "--initial-branch=main")

    def git(self, where: Path, *arguments: str) -> None:
        identity = ["-c", "user.name=Dev", "-c", "user.email=dev@example.com"]
        unsigned = ["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
        subprocess.run(
            ["git", *identity, *unsigned, *arguments],
            cwd=where,
            capture_output=True,
            check=True,
        )

    def commit(self, where: Path) -> None:
        self.git(where, "add", "--all")
        self.git(where, "commit", "--quiet", "--allow-empty", "-m", "next")

    def release(self, tag: str, guide: str) -> None:
        self.template.write_text(guide, encoding="utf-8", newline="\n")
        self.commit(self.blueprint)
        self.git(self.blueprint, "tag", tag)

    def copy(self, tag: str, kind: str, *, sample_code: bool = False) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            run_copy(
                str(self.blueprint),
                self.project,
                data={
                    "owner": OWNER,
                    "project_name": "Demo",
                    "project_slug": "demo",
                    "description": "A demo",
                    "project_type": kind,
                    "sample_code": sample_code,
                },
                defaults=True,
                vcs_ref=tag,
                quiet=True,
            )
        self.git(self.project, "init", "--quiet", "--initial-branch=main")
        self.commit(self.project)

    def write_guide(self, old: str, new: str) -> None:
        """A change of the guide of the repository, committed."""
        guide = self.target.read_text(encoding="utf-8")
        assert guide.count(old) == 1, old
        self.target.write_text(guide.replace(old, new), encoding="utf-8", newline="\n")
        self.commit(self.project)

    def update(self, tag: str) -> str:
        """The guide after the update, which must leave no conflict."""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            run_update(
                self.project,
                vcs_ref=tag,
                defaults=True,
                overwrite=True,
                conflict="inline",
                quiet=True,
            )
        guide = self.target.read_text(encoding="utf-8")
        assert "<<<<<<<" not in guide
        assert not list(self.project.rglob("*.rej"))
        self.commit(self.project)
        return guide


def archive(path: Path, files: dict[str, str] | None) -> None:
    """A zip, a wheel or a gzipped tar of the files, by the name of path; a file that
    is no archive without them."""
    if files is None:
        path.write_bytes(b"a signature\n")
    elif path.suffix in (".zip", ".whl"):
        with zipfile.ZipFile(path, "w") as zipped:
            for name, text in files.items():
                zipped.writestr(name, text)
    else:
        with tarfile.open(path, "w:gz") as tarred:
            for name, text in files.items():
                data = text.encode()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tarred.addfile(info, io.BytesIO(data))


PYTHON3 = f'exec "{Path(sys.executable).as_posix()}" "$@"\n'


# Fragments of the changelog: the check of a pull request and the release bot.
FEATURE_FRAGMENT = "### Features\n\n- **Dark mode:** the settings follow the system.\n"
