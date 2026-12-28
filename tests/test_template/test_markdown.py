"""Tests of the template: markdown."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import preflight
import pytest
import workflow_steps
from shared import (
    load_yaml,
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
    screenshots,
)
from blueprint.bot_health import (
    ONE_TRY,
    preview_report,
)
from blueprint.checklist import (
    social_preview,
)
from blueprint.github import Api
from blueprint.social_preview import DEFAULT_PANEL
from blueprint.social_preview import HOST as PREVIEW_HOST
from test_template.rendering import (
    BY_THE_SETTINGS,
    ENDPOINT,
    KINDS,
    MAKE_SURE,
    RENDERS_ONE_AT_A_TIME,
    ROOT,
    accepted_dangerous_triggers,
    app_permissions,
    in_slot,
    job_expression,
    path_without,
    project_slot,
    render,
    renovate_rules,
    run_the_steps,
    run_workflow_step,
    scripts_of,
    step_named,
    steps_using,
    stub,
    values_of,
    watched_after_the_checks,
    watched_by_bot_health,
    workflows,
)

MARKDOWNLINT_IMAGE = re.compile(
    r'^image="(davidanson/markdownlint-cli2):v([^@"]+)@(sha256:[0-9a-f]{64})"$', re.M
)


def markdown_step(check: str) -> str:
    start = check.index('\nstep "Markdown"\n')
    return check[start : check.index('\nstep "Files of the project"\n', start) + 1]


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_lints_its_markdown_as_the_check_lint(
    projects: dict[str, Path], kind: str
) -> None:
    # A pull request that passes scripts/check.sh and the hook before a push passes
    # the Markdown of the check lint too: the step runs the script of the blueprint.
    project = projects[kind]
    script = (project / "scripts/markdownlint.sh").read_text(encoding="utf-8")
    assert script == (ROOT / "scripts/markdownlint.sh").read_text(encoding="utf-8")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    assert markdown_step(check) == markdown_step(
        (ROOT / "scripts/check.sh").read_text(encoding="utf-8")
    )
    assert "\nbash scripts/markdownlint.sh\n" in markdown_step(check)
    assert (
        check.index('\nstep "Pages in one column"\n')
        < check.index('\nstep "Markdown"\n')
        < check.index('\nstep "Files of the project"\n')
    )
    # The same files and the same command as the check lint, which runs the image of
    # the script by its tag and digest, as the user of the runner, for the Markdown
    # and for its fix, and no action of markdownlint (#1111).
    lint = parse(workflows(project)["lint.yml"])
    image = MARKDOWNLINT_IMAGE.search(script)
    assert image
    assert lint["jobs"]["lint"]["env"]["MARKDOWNLINT"] == (
        f"{image[1]}:v{image[2]}@{image[3]}"
    )
    run = (
        'docker run --rm --network none --user "$(id -u):$(id -g)" '
        '--volume "$PWD:/workdir" "$MARKDOWNLINT"'
    )
    for name, arguments in (
        ("markdown", '"**/*.md" || status=$?'),
        ("Fix what markdownlint can fix", '--fix "**/*.md"'),
    ):
        step = step_named(lint, name)
        assert "uses" not in step
        assert f"{run} {arguments}" in " ".join(
            step["run"].replace("\\\n", " ").split()
        )
    for text in workflows(project).values():
        assert "markdownlint-cli2-action" not in text
    assert script.count('"**/*.md"\n') == 2
    # The step explains itself, and fixes what markdownlint can fix in the Markdown.
    catalog = tomllib.loads(
        (project / ".github/checks.toml").read_text(encoding="utf-8")
    )
    step = catalog["step"]["Markdown"]
    assert step["autofix"] == ["bash scripts/markdownlint.sh --fix"]
    assert step["writes"] == ["**/*.md"]
    assert catalog["check"]["markdown"]["autofix"] == step["autofix"]


def test_the_markdown_lints_with_one_version_everywhere() -> None:
    # One image of markdownlint-cli2, which Renovate keeps current, in the script and
    # in the Variants workflow, and npx takes the version of its tag: the comment in
    # the Lint workflow names no version of its own that could stay behind.
    script = (ROOT / "scripts/markdownlint.sh").read_text(encoding="utf-8")
    image = MARKDOWNLINT_IMAGE.search(script)
    assert image
    name, version, digest = image.groups()
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    assert re.findall(r"davidanson/markdownlint-cli2:\S+", variants) == [
        f"{name}:v{version}@{digest}"
    ]
    lint = (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    assert "npx markdownlint-cli2" not in lint
    assert "Locally: bash scripts/markdownlint.sh" in lint
    rules = renovate_rules(
        (ROOT / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    # The custom manager of the images finds the one image in each of the three, so
    # that Renovate moves it in all of them in one pull request (#1111).
    places = (
        "scripts/markdownlint.sh",
        ".github/workflows/lint.yml",
        ".github/workflows/variants.yml",
    )
    for path in places:
        text = (ROOT / path).read_text(encoding="utf-8")
        found = []
        for manager in rules["customManagers"]:
            files = [
                re.compile(name.strip("/")) for name in manager["managerFilePatterns"]
            ]
            if not any(pattern.search(path) for pattern in files):
                continue
            for pattern in manager["matchStrings"]:
                for match in re.finditer(pattern.replace("(?<", "(?P<"), text):
                    found.append(
                        (
                            match["depName"],
                            match["currentValue"],
                            match["currentDigest"],
                        )
                    )
        assert [image for image in found if image[0] == name] == [
            (name, f"v{version}", digest)
        ], path


# What markdownlint-cli2 0.24.0, a version of the image, wrote for a document that
# breaks MD018 and MD009 (the second as a warning by its rules) and for one that breaks
# MD012, which names no column: the findings on stderr, the rest on stdout.
MARKDOWNLINT_OUTPUT = """\
markdownlint-cli2 v0.24.0 (markdownlint v0.42.0)
Finding: **/*.md
Linting: 2 files
Summary: 3 issues in 2 files
docs/broken.md:3:1 error MD018/no-missing-space-atx No space after hash on atx style heading [Context: "#Broken heading"]
docs/broken.md:5:20 warning MD009/no-trailing-spaces Trailing spaces [Expected: 0 or 2; Actual: 3]
nocol.md:3 error MD012/no-multiple-blanks Multiple consecutive blank lines [Expected: 1; Actual: 2]
"""


def test_each_finding_of_markdownlint_shows_at_its_line() -> None:
    # The problem matcher of the step markdown turns each finding into an annotation
    # at its line, in the files of the pull request too, as the action did, and only
    # while the step runs: the fix after it repeats what is left (#1111).
    step = step_named(
        (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8"), "markdown"
    )
    script = step["run"]
    written = re.search(r"<<'EOF'\n(.*)\nEOF\n", script, re.S)
    assert written
    (matcher,) = json.loads(written[1])["problemMatcher"]
    assert matcher["owner"] == "markdownlint"
    (pattern,) = matcher["pattern"]
    assert {key: pattern[key] for key in pattern if key != "regexp"} == {
        "file": 1,
        "line": 2,
        "column": 3,
        "severity": 4,
        "code": 5,
        "message": 6,
    }
    found = [
        match.groups()
        for line in MARKDOWNLINT_OUTPUT.splitlines()
        if (match := re.fullmatch(pattern["regexp"], line))
    ]
    assert found == [
        (
            "docs/broken.md",
            "3",
            "1",
            "error",
            "MD018/no-missing-space-atx",
            'No space after hash on atx style heading [Context: "#Broken heading"]',
        ),
        (
            "docs/broken.md",
            "5",
            "20",
            "warning",
            "MD009/no-trailing-spaces",
            "Trailing spaces [Expected: 0 or 2; Actual: 3]",
        ),
        (
            "nocol.md",
            "3",
            None,
            "error",
            "MD012/no-multiple-blanks",
            "Multiple consecutive blank lines [Expected: 1; Actual: 2]",
        ),
    ]
    # Added before the lint and removed after it, also when it fails.
    lines = script.splitlines()
    assert lines.index('echo "::add-matcher::$RUNNER_TEMP/markdownlint.json"') < next(
        index for index, line in enumerate(lines) if line.startswith("docker run")
    )
    assert lines[-2:] == [
        'echo "::remove-matcher owner=markdownlint::"',
        'exit "$status"',
    ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("status", [0, 1])
def test_the_step_markdown_fails_with_markdownlint_and_removes_its_matcher(
    tmp_path: Path, status: int
) -> None:
    # The step runs as GitHub runs it, with bash -e, and a stub of docker that writes
    # what markdownlint-cli2 wrote: it fails as the lint does, after it removed the
    # matcher, so that no later step's output turns into its annotations.
    lint = (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    script = step_named(lint, "markdown")["run"]
    stubs, calls = tmp_path / "stubs", tmp_path / "calls"
    stubs.mkdir()
    (tmp_path / "output").write_text(MARKDOWNLINT_OUTPUT, encoding="utf-8")
    stub(stubs, "docker", calls, f"cat '{(tmp_path / 'output').as_posix()}' >&2")
    image = parse(lint)["jobs"]["lint"]["env"]["MARKDOWNLINT"]
    (tmp_path / "step.sh").write_text(script, encoding="utf-8", newline="\n")
    assert BASH
    result = subprocess.run(
        [BASH, "--noprofile", "--norc", "-eo", "pipefail", "step.sh"],
        cwd=tmp_path,
        env=os.environ
        | {
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": tmp_path.as_posix(),
            "MARKDOWNLINT": image,
            "STATUS": str(status),
        },
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == status
    assert result.stdout.splitlines() == [
        f"::add-matcher::{tmp_path.as_posix()}/markdownlint.json",
        "::remove-matcher owner=markdownlint::",
    ]
    assert result.stderr == MARKDOWNLINT_OUTPUT
    json.loads((tmp_path / "markdownlint.json").read_text(encoding="utf-8"))
    arguments = calls.read_text(encoding="utf-8").splitlines()
    assert arguments[:5] == ["docker", "run", "--rm", "--network", "none"]
    assert arguments[-2:] == [image, "**/*.md"]


def markdownlint_in(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A repository with the script, a folder for the stubs of node, npx and docker,
    and the file in which each stub writes its arguments, one per line, after its name."""
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/markdownlint.sh", repository / "scripts")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    return repository, stubs, tmp_path / "calls"


def lint_markdown(
    repository: Path,
    path: str,
    *arguments: str,
    variables: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = {
        name: value
        for name, value in os.environ.items()
        if name != "CI" and not name.startswith("GITHUB_")
    }
    environment |= {"PATH": path, **(variables or {})}
    assert BASH
    return subprocess.run(
        [BASH, "scripts/markdownlint.sh", *arguments],
        cwd=repository,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def markdownlint_version() -> str:
    image = MARKDOWNLINT_IMAGE.search(
        (ROOT / "scripts/markdownlint.sh").read_text(encoding="utf-8")
    )
    assert image
    return image[2]


@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("arguments", [(), ("--fix",)])
def test_the_markdown_lints_with_node_through_npx(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    repository, stubs, calls = markdownlint_in(tmp_path)
    without = path_without(tmp_path / "bin", "node", "npx", "docker")
    stub(stubs, "node", calls, 'if [[ "$1" == -p ]]; then echo 22; exit; fi')
    stub(stubs, "npx", calls)
    stub(stubs, "docker", calls)
    path = f"{stubs}{os.pathsep}{without}"

    result = lint_markdown(repository, path, *arguments)
    failing = lint_markdown(repository, path, *arguments, variables={"STATUS": "1"})

    assert (result.returncode, result.stderr) == (0, "")
    # From the cache of npx once it has the version, without the network.
    call = [
        "npx",
        "--yes",
        "--prefer-offline",
        f"markdownlint-cli2@{markdownlint_version()}",
        *arguments,
        "**/*.md",
    ]
    assert calls.read_text(encoding="utf-8").splitlines() == call * 2
    # A finding fails the script, and so the step of scripts/check.sh.
    assert failing.returncode == 1


@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("node", ["", 'if [[ "$1" == -p ]]; then echo 20; exit; fi'])
@pytest.mark.parametrize("arguments", [(), ("--fix",)])
def test_the_markdown_lints_with_docker_without_node_22(
    tmp_path: Path, node: str, arguments: tuple[str, ...]
) -> None:
    repository, stubs, calls = markdownlint_in(tmp_path)
    without = path_without(tmp_path / "bin", "node", "npx", "docker")
    if node:
        # An older Node, which this version of markdownlint-cli2 doesn't run on.
        stub(stubs, "node", calls, node)
        stub(stubs, "npx", calls)
    stub(stubs, "docker", calls, 'if [[ "$1" == info ]]; then exit; fi')

    result = lint_markdown(repository, f"{stubs}{os.pathsep}{without}", *arguments)

    assert (result.returncode, result.stderr) == (0, "")
    image = MARKDOWNLINT_IMAGE.search(
        (ROOT / "scripts/markdownlint.sh").read_text(encoding="utf-8")
    )
    assert image
    called = calls.read_text(encoding="utf-8").splitlines()
    run = called[called.index("docker") + 1 :]
    # Git Bash on Windows names the folder as Windows does, and Docker Desktop needs
    # no user; elsewhere the fixes keep the owner of each file.
    user: list[str] = []
    if sys.platform != "win32":
        user = ["--user", f"{os.getuid()}:{os.getgid()}"]
    folder = run[run.index("--volume") + 1]
    assert run == [
        "run",
        "--rm",
        "--network",
        "none",
        *user,
        "--volume",
        folder,
        image[0].removeprefix('image="').removesuffix('"'),
        *arguments,
        "**/*.md",
    ]
    assert folder.endswith("/repository:/workdir")
    assert "npx" not in called


@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
def test_the_markdown_waits_for_the_ci_without_node_or_docker(tmp_path: Path) -> None:
    repository, stubs, calls = markdownlint_in(tmp_path)
    without = path_without(tmp_path / "bin", "node", "npx", "docker")
    # A Docker whose daemon doesn't run.
    stub(stubs, "docker", calls, 'if [[ "$1" == info ]]; then exit 1; fi')

    alone = lint_markdown(repository, without)
    stopped = lint_markdown(repository, f"{stubs}{os.pathsep}{without}", "--fix")

    for result in (alone, stopped):
        assert (result.returncode, result.stdout, result.stderr) == (
            0,
            "Neither Node 22 or newer nor Docker is here; "
            "the check lint lints the Markdown in the CI.\n",
            "",
        )
    # Docker was asked only whether its daemon runs.
    assert not calls.exists()


@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
def test_the_markdown_is_left_to_the_check_lint_in_the_ci(tmp_path: Path) -> None:
    # The check lint lints the same files with the same version in the same pull
    # request, and its fix bot fixes them: no second download in every check job.
    repository, stubs, calls = markdownlint_in(tmp_path)
    for name in ("node", "npx", "docker"):
        stub(stubs, name, calls)
    path = f"{stubs}{os.pathsep}{os.environ['PATH']}"

    results = [
        lint_markdown(
            repository, path, *arguments, variables={"GITHUB_ACTIONS": "true"}
        )
        for arguments in [(), ("--fix",)]
    ]

    for result in results:
        assert (result.returncode, result.stdout, result.stderr) == (
            0,
            "The check lint lints the Markdown in the CI, and its fix bot fixes it.\n",
            "",
        )
    assert not calls.exists()


@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("arguments", [("--check",), ("--fix", "README.md")])
def test_the_markdown_script_names_its_usage(
    tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    repository, _, calls = markdownlint_in(tmp_path)

    result = lint_markdown(repository, os.environ["PATH"], *arguments)

    assert (result.returncode, result.stdout, result.stderr) == (
        2,
        "",
        "Usage: bash scripts/markdownlint.sh [--fix]\n",
    )
    assert not calls.exists()


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_markdown_step_fails_on_a_finding(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    script = set_up_of(check) + markdown_step(check)
    repository, stubs, calls = markdownlint_in(tmp_path)
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    without = path_without(tmp_path / "bin", "node", "npx", "docker")
    stub(stubs, "node", calls, 'if [[ "$1" == -p ]]; then echo 24; exit; fi')
    stub(stubs, "npx", calls, "echo 'README.md:1 error MD018/no-missing-space-atx'")

    result = run_the_steps(
        repository,
        script,
        path=f"{stubs}{os.pathsep}{without}",
        variables={"STATUS": "1"},
    )

    assert (result.returncode, result.stdout) == (
        1,
        "\n== Markdown\nREADME.md:1 error MD018/no-missing-space-atx\n",
    )


# What the default panel of the social preview shows for each kind of project, made
# from the answers of Projects: the first text belongs to that kind alone, and the
# style that only its panel needs.
PANELS = {
    "home-assistant": (
        "sensor.demo_project_status",
        "switch.demo_project_enabled",
        "Settings → Devices &amp; services → Demo Project",
        ".entity {",
    ),
    "nextcloud-app": (
        "/apps/demo_project/",
        "<h2>Demo Project</h2>",
        '<span class="app current"><span class="monogram mini">DP</span></span>',
        ".header {",
    ),
    "github-action": (
        "<b>Dennis-Otto/demo-project@v1</b>",
        '<span class="mono">.github/workflows/ci.yml</span>',
        "ran Demo Project in 4s",
        ".term .hl {",
    ),
    "python-package": (
        "<b>pip install demo-project</b>",
        "<b>import demo_project</b>",
        "Successfully installed</span> demo-project-1.0.0",
        ".term {",
    ),
    "node-package": (
        "<b>npm install demo-project</b>",
        '<b>await import("demo-project")</b>',
        "[Module: null prototype] { … }",
        ".term {",
    ),
    "chrome-extension": (
        '<div class="row">On for this site<span class="switch"></span></div>',
        '<div class="monogram mini">DP</div>Demo Project</div>',
        '<div class="url">example.com</div>',
        ".popup {",
    ),
    "electron-app": (
        "<b>demo-project-win-x64.exe</b>",
        "<b>demo-project-mac-arm64.dmg</b>",
        "attested, and the installed app updates itself",
        ".term {",
    ),
    "cloudflare-worker": (
        "host: demo-project.dennis-otto.workers.dev",
        "answered at Cloudflare's edge",
        "server: cloudflare",
        ".http {",
    ),
    "container": (
        "<b>    ghcr.io/dennis-otto/demo-project</b>",
        "latest: Pulling from dennis-otto/demo-project",
        "Status: Downloaded newer image",
        ".term {",
    ),
    "generic": (
        "gh repo clone Dennis-Otto/demo-project",
        '<span class="mono">README.md</span>',
        "<h2>Demo Project</h2>",
        ".readme h2 {",
    ),
}


class Tags(HTMLParser):
    """The elements of a page that are still open, which fails on one that closes
    another: a template that renders a panel shows no broken page."""

    VOID = frozenset({"meta", "link", "img", "br"})

    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag, tag


@pytest.mark.parametrize("kind", KINDS)
def test_the_social_preview_shows_a_drawing_of_the_project(
    projects: Mapping[str, Path], kind: str
) -> None:
    # Not the blueprint's checks, the same in every repository, but what a project of
    # its kind shows, made from its answers: the template knows no more of it. The
    # panel says that it's the default, and the checklist asks for the project itself
    # until the panel is replaced.
    project = projects[kind]
    preview = (project / ".github/social-preview.html").read_text(encoding="utf-8")

    for text in PANELS[kind]:
        assert text in preview, text
    for other, texts in PANELS.items():
        assert (texts[0] in preview) == (other == kind), other
    for old in ("CodeQL", "<b>Checks</b> on every change", "Issue assistant"):
        assert old not in preview, old
    assert preview.startswith("<!doctype html>\n")
    assert '<div class="monogram">DP</div>' in preview
    assert (
        f'<p class="text">A {kind} of the tests, with &#34;quotes&#34; and Ümlauts.</p>'
        in preview
    )
    assert f'<div class="panel" {DEFAULT_PANEL}>' in preview
    assert "Replace it\n     with the project itself" in preview
    assert "such as one that\n     scripts/screenshots.sh takes" in preview
    assert "bash scripts/social-preview.sh" in preview
    tags = Tags()
    tags.feed(preview)
    tags.close()
    assert tags.open == []
    step = social_preview(project)
    assert step.text == "Social preview shows the project"
    assert step.done is False


@pytest.mark.parametrize("kind", KINDS)
def test_the_nightly_look_of_every_repository_compares_its_social_preview(
    projects: Mapping[str, Path], kind: str
) -> None:
    # GitHub serves the uploaded social preview from its host of uploads, which the
    # nightly look of the bot-health bot reaches and waits for, besides GitHub's API;
    # the job at the end of a run compares nothing and reaches GitHub alone.
    project = projects[kind]
    jobs = load_yaml(workflows(project)["bot-health.yml"])["jobs"]
    hosts = ["api.github.com:443", "github.com:443"]
    for job, reached in (("sweep", [*hosts, f"{PREVIEW_HOST}:443"]), ("run", hosts)):
        block, check, wait = jobs[job]["steps"][:3]
        assert check["name"] == MAKE_SURE, job
        assert block["with"]["allowed-endpoints"].split() == reached, job
        assert wait["env"]["HOSTS"].split() == reached, job
    assert "compare the social preview" in jobs["sweep"]["steps"][4]["name"]
    # Its code comes with every copy, and a new repository, whose page shows the
    # default panel of its kind and which holds no picture yet, asks for no upload.
    assert (project / ".github/blueprint/social_preview.py").read_bytes() == (
        ROOT / "blueprint/social_preview.py"
    ).read_bytes()

    def nothing(arguments: Sequence[str], body: str | None) -> Any:
        raise AssertionError(f"unexpected request {arguments}")

    assert preview_report(Api(nothing), "Dennis-Otto/demo", project, "main", None) == ""


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("kind", KINDS)
def test_the_screenshot_bot_is_in_every_repository_and_waits_for_its_script(
    projects: Mapping[str, Path], kind: str
) -> None:
    # Every repository has the screenshot bot of the blueprint, which renders nothing
    # until the project has scripts/screenshots.sh. A new repository starts with one
    # that renders the social preview, and with the list of the files it shows; both
    # belong to the project from then on.
    project = projects[kind]
    found = workflows(project)
    bot = found["screenshot-bot.yml"]
    own = (ROOT / ".github/workflows/screenshot-bot.yml").read_text(encoding="utf-8")
    assert bot == in_slot(own, project_slot(project))
    # Under a name of its own: a project's own screenshots.yml, as
    # homedarts-for-autodarts has, stays the project's, and the picture bot of the
    # blueprint's documentation stays in the blueprint.
    assert "screenshots.yml" not in found
    assert "docs-pictures.yml" not in found
    assert (project / ".github/blueprint/screenshots.py").read_text(
        encoding="utf-8"
    ) == (ROOT / "blueprint/screenshots.py").read_text(encoding="utf-8")
    assert (project / ".github/screenshots-requirements.txt").read_text(
        encoding="utf-8"
    ) == (ROOT / "stacks/screenshots/requirements.txt").read_text(encoding="utf-8")
    script = (project / "scripts/screenshots.sh").read_text(encoding="utf-8")
    assert script.startswith("#!/usr/bin/env bash\n")
    assert "\nbash scripts/social-preview.sh\n" in script
    paths = (project / ".github/screenshots-paths.txt").read_text(encoding="utf-8")
    assert "\n.github/social-preview.html\n" in paths
    copier = (ROOT / "copier.yml").read_text(encoding="utf-8")
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    for owned in ("/scripts/screenshots.sh", ".github/screenshots-paths.txt"):
        assert f"\n  - {owned}\n" in copier, owned
        assert f"`{owned}`" in agents, owned
    # The tool of the project knows the bot: with the script, it renders. Without it, the
    # tool names the script as well, so the whole answer counts.
    decided = subprocess.run(
        [sys.executable, ".github/blueprint.py", "screenshots", "due"],
        cwd=project,
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
    )
    assert decided.returncode == 0, decided.stderr
    assert "The bot renders the pictures with `scripts/screenshots.sh`." in (
        decided.stdout
    )


# What the starter script of each kind photographs besides the website, by the server
# that it starts in Docker, and the files of the project that the pictures show.
STARTER_PICTURES: dict[str, tuple[str, str, str]] = {
    "home-assistant": (
        "home-assistant",
        "ghcr.io/home-assistant/home-assistant:",
        "custom_components/**",
    ),
    "nextcloud-app": ("nextcloud", "docker.io/library/nextcloud:", "appinfo/**"),
}


def starter_python(script: str) -> str:
    """The Python that the starter script runs in the browser's container."""
    return script.split("<<'PYTHON'\n", 1)[1].split("\nPYTHON\n", 1)[0]


@pytest.mark.parametrize("kind", KINDS)
def test_a_new_repository_photographs_its_website_and_what_its_kind_shows(
    projects: Mapping[str, Path], kind: str
) -> None:
    # The starter script photographs the website of every kind, and by its kind the
    # integration in a Home Assistant or the app in a Nextcloud, each in Docker and
    # in both themes, with the Playwright that the blueprint pins and keeps current.
    project = projects[kind]
    script = (project / "scripts/screenshots.sh").read_text(encoding="utf-8")
    assert "\npictures=docs/images/screenshots\n" in script
    assert '"website", "http://127.0.0.1:8000/"' in script
    assert '(("light", ""), ("dark", ".dark"))' in script
    assert "page.clock.set_fixed_time(CLOCK)" in script
    assert "-r /tmp/screenshots-browser-requirements.txt" in script
    assert 'docker network create --internal "$run"' in script
    # With pipefail, a pipe into grep -q can fail although grep finds the text: grep ends
    # at once, and what still writes to it fails (SC2337 of ShellCheck).
    assert not re.search(r"\| *grep -\w*q", script)
    assert (project / ".github/screenshots-browser-requirements.txt").read_text(
        encoding="utf-8"
    ) == (ROOT / "stacks/screenshots/requirements-browser.txt").read_text(
        encoding="utf-8"
    )
    paths = (project / ".github/screenshots-paths.txt").read_text(encoding="utf-8")
    for pattern in ("docs/**", "!docs/images/screenshots/**", "mkdocs.yml"):
        assert f"\n{pattern}\n" in paths, pattern
    assert "\n.github/screenshots-browser-requirements.txt\n" in paths
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "\n- `scripts/screenshots.sh` renders the social preview" in contributing
    # Both name the settings of the bot, which the project adds when it needs them.
    assert "\n- `.github/screenshots.toml`, which this project adds" in contributing
    assert "\n# .github/screenshots.toml, which can name shards," in paths
    for other, (name, image, sources) in STARTER_PICTURES.items():
        assert (f'"{name}",' in script) == (other == kind), name
        assert (image in script) == (other == kind), image
        assert (f"\n{sources}\n" in paths) == (other == kind), sources
    if kind == "home-assistant":
        assert '"/api/config/config_entries/flow", {"handler": DOMAIN}' in script
        assert 'while call("/api/config", token=token)["state"] != "RUNNING":' in script
        assert 'DOMAIN = "demo_project"' in script
        assert '"$root/custom_components:/config/custom_components:ro"' in script
    if kind == "nextcloud-app":
        assert "occ app:enable demo_project >/dev/null" in script
        assert '"$root:/var/www/html/custom_apps/demo_project:ro"' in script
        # Only for this run, never in the repository.
        assert 'password="$(od -An -N16 -tx1 /dev/urandom' in script
    # The script passes ShellCheck, and its Python compiles and has nothing unused,
    # in every kind.
    # ShellCheck of shellcheck-py, beside the Python of the tests.
    tools = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])
    checked = subprocess.run(
        [
            shutil.which("shellcheck", path=tools) or "shellcheck",
            str(project / "scripts/screenshots.sh"),
        ],
        capture_output=True,
        check=False,
    )
    assert checked.returncode == 0, checked.stdout.decode(errors="replace")
    python = starter_python(script)
    compile(python, "screenshots.sh", "exec")
    linted = subprocess.run(
        [
            *(sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache"),
            *("--select", "F,E9,B", "--stdin-filename", "shoot.py", "-"),
        ],
        input=python.encode(),
        capture_output=True,
        check=False,
    )
    assert linted.returncode == 0, linted.stdout.decode(errors="replace")


def images_that_renovate_finds(
    config: str, path: str, text: str
) -> list[tuple[str, str, str]]:
    """The images that the custom managers of a configuration of Renovate find in
    the file at path, by name, tag and digest."""
    found = []
    for manager in renovate_rules(config)["customManagers"]:
        files = [re.compile(name.strip("/")) for name in manager["managerFilePatterns"]]
        if not any(name.search(path) for name in files):
            continue
        for pattern in manager["matchStrings"]:
            for match in re.finditer(pattern.replace("(?<", "(?P<"), text):
                found.append(
                    (match["depName"], match["currentValue"], match["currentDigest"])
                )
    return found


def test_renovate_keeps_the_servers_of_the_starter_pictures_current(
    projects: Mapping[str, Path],
) -> None:
    # Renovate finds the image of Home Assistant and of Nextcloud by tag and digest,
    # in the template of the starter script for the blueprint, and in the script of
    # a new repository for that repository.
    name = "template/scripts/[% if sample_code %]screenshots.sh[% endif %].jinja"
    template = (ROOT / name).read_text(encoding="utf-8")
    images = re.findall(
        r'^\w+="([^:"]+):([^@"]+)@(sha256:[0-9a-f]{64})"$', template, re.M
    )
    assert [name for name, _, _ in images] == [
        "ghcr.io/home-assistant/home-assistant",
        "docker.io/library/nextcloud",
    ]
    own = (ROOT / ".github/renovate.json5").read_text(encoding="utf-8")
    assert images_that_renovate_finds(own, name, template) == images
    shared = (ROOT / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    for kind, image in zip(STARTER_PICTURES, images, strict=True):
        script = (projects[kind] / "scripts/screenshots.sh").read_text(encoding="utf-8")
        found = images_that_renovate_finds(shared, "scripts/screenshots.sh", script)
        assert found == [image], kind
    # A version of Nextcloud that the app allows.
    info = (
        ROOT / "template/[% if stack == 'php' %]appinfo[% endif %]/info.xml.jinja"
    ).read_text(encoding="utf-8")
    allowed = re.search(r'<nextcloud min-version="(\d+)" max-version="(\d+)"/>', info)
    assert allowed
    major = int(images[1][1].split(".")[0])
    assert int(allowed[1]) <= major <= int(allowed[2])
    # Neither Renovate moves it to a major version beyond that max-version.
    nextcloud = (
        projects["nextcloud-app"] / ".github/renovate-blueprint.json5"
    ).read_text(encoding="utf-8")
    held = {
        "matchDepNames": ["docker.io/library/nextcloud"],
        "matchUpdateTypes": ["major"],
        "enabled": False,
    }
    for rules, files in (
        (own, ["template/scripts/**"]),
        (nextcloud, ["scripts/screenshots.sh"]),
    ):
        found = renovate_rules(rules)["packageRules"]
        assert {"matchFileNames": files, **held} in found


def test_the_browser_of_the_pictures_and_its_playwright_move_together() -> None:
    # The image of the social preview holds the browsers of one version of
    # Playwright, which only the package of the same version starts; Renovate moves
    # both in one pull request.
    dockerfile = (ROOT / ".github/social-preview/Dockerfile").read_text(
        encoding="utf-8"
    )
    image = re.search(
        r"^FROM mcr\.microsoft\.com/playwright/python:v([\d.]+)-", dockerfile, re.M
    )
    assert image
    lock = (ROOT / "stacks/screenshots/requirements-browser.txt").read_text(
        encoding="utf-8"
    )
    assert f"\nplaywright=={image[1]} \\\n" in lock
    assert "--hash=sha256:" in lock
    rules = renovate_rules(
        (ROOT / ".github/renovate.json5").read_text(encoding="utf-8")
    )
    grouped = [
        rule for rule in rules["packageRules"] if rule.get("groupName") == "Playwright"
    ]
    assert grouped == [
        {
            "matchDepNames": ["mcr.microsoft.com/playwright/python", "playwright"],
            "groupName": "Playwright",
        }
    ]
    # And it comes last, so that no rule for the images or the Python tools takes
    # either of them into a group of its own.
    assert rules["packageRules"][-1] == grouped[0]


def assert_main_has_the_rendered_commit(
    opener: dict[str, Any], job: str = "render"
) -> None:
    """The job with the release app runs code only of a commit of main: the commit
    that job names, before the scripts of the project ran with it, is checked with
    the token of the job before the checkout."""
    names = [step.get("name") for step in opener["steps"]]
    check = names.index(f"Check that main has the commit that the job {job} names")
    (checkout,) = steps_using(opener, "actions/checkout")
    assert check < opener["steps"].index(checkout)
    step = opener["steps"][check]
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert step["env"]["SHA"] == f"${{{{ needs.{job}.outputs.sha }}}}"
    assert '[[ "$SHA" =~ ^[0-9a-f]{40}$ ]]' in step["run"]
    assert 'compare/$SHA...main" --jq .behind_by)" == 0 ]]' in step["run"]


def test_only_a_run_of_release_that_published_a_release_starts_its_followers() -> None:
    # Issue lifecycle and Screenshots followed the end of every run of Release, though
    # only a run that publishes a release gives them work: 263 of 288 runs in a week
    # published nothing (#1000). The verification of a release that Release published
    # starts them itself, by hand, in a last job, the way After the checks starts
    # Update branches only when it has work.
    verify = (ROOT / ".github/workflows/verify-release.yml").read_text(encoding="utf-8")
    followers = job_in(verify, "followers")
    assert followers["name"] == "start the bots after the release"
    # Once the verification passed, and only of a release that Release published: that
    # of the week and that of a release of somebody else start none.
    assert followers["needs"] == "verify"
    assert condition_of(followers) == (
        "github.event_name == 'repository_dispatch' || inputs.released != ''"
    )
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    outputs = job_in(release, "release-please")["outputs"]
    assert "steps.resume.outputs.tag != ''" in outputs["created"]
    assert outputs["beta"] == "${{ steps.beta.outputs.tag != '' }}"
    # The token of the job starts a workflow by hand, as no other event of it does;
    # no secret, no environment, and only GitHub's API.
    assert followers["permissions"] == {"actions": "write", "contents": "read"}
    assert "secrets." not in values_of(followers)
    assert "environment" not in followers
    blocking = followers["steps"][0]["with"]
    assert blocking["egress-policy"] == "block"
    assert blocking["allowed-endpoints"].split() == ["api.github.com:443"]
    started = workflow_steps.step_in(followers, "Start the bots that follow a release")
    script = started["run"]
    assert 'actions/workflows/$workflow/dispatches" -f ref=main' in script
    assert "start issue-lifecycle.yml " in script
    assert "-f 'inputs[dry_run]=false'" in script
    assert "start screenshot-bot.yml " in script
    assert "contents/scripts/screenshots.sh?ref=main" in script
    # A bot that GitHub doesn't start warns: its safety net catches up, and the
    # release stays green, so no bot runs it again for that.
    assert "::warning title=$name didn't start::" in script
    assert "exit 1" not in script
    # The bots that follow: Screenshots by hand alone, its plan for main and its
    # week, and Issue lifecycle by hand, its morning sweep, merges and releases that
    # a person publishes. The key of the issue assistant's config.toml leaves out its
    # start after every run of Release, so install writes, and the check of Lint
    # expects, the workflow without it, and a release sweeps once (decision 0182).
    flows = workflows(ROOT)
    assert "workflow_run" not in parse(flows["screenshot-bot.yml"])["on"]
    lifecycle = parse(flows["issue-lifecycle.yml"])["on"]
    assert set(lifecycle) == {
        "schedule",
        "pull_request_target",
        "release",
        "workflow_dispatch",
    }
    assert lifecycle["workflow_dispatch"]["inputs"]["dry_run"]["type"] == "boolean"
    assert lifecycle["schedule"] == [{"cron": "41 6 * * *"}]
    assert lifecycle["release"] == {"types": ["published"]}
    assert "sweep_after_release_workflow = false" in flows["issue-lifecycle.yml"]
    config = tomllib.loads(
        (ROOT / ".github/issue-assistant/config.toml").read_text(encoding="utf-8")
    )
    assert config["releases"] == {
        "close_with_release": True,
        "sweep_after_release_workflow": False,
        # Nothing on an issue that only maintainers and bots take part in.
        "comment_on_own_issues": False,
    }
    # The sweep that the job starts is the one that closes the fixed issues: not a
    # dry run, and only after a final release, as the issue assistant closes none
    # with a prerelease.
    assert '[[ "$TAG" == *-* ]]' in script
    assert script.index('[[ "$TAG" == *-* ]]') < script.index(
        "start issue-lifecycle.yml "
    )
    assert "Issue lifecycle" in watched_after_the_checks(flows["bot-health.yml"])
    # After the checks still follows Release, to run a failed release once more,
    # and the bot-health bot still watches it and gives it its second try.
    for watcher in ("after-checks.yml", "bot-health.yml"):
        assert "Release" in watched_after_the_checks(flows[watcher]), watcher
    assert "Screenshots" in watched_after_the_checks(flows["bot-health.yml"])


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_starts_the_followers_of_a_release_alike(
    projects: Mapping[str, Path], kind: str
) -> None:
    # The sweep of the issues and the screenshots of every kind follow only a run of
    # Release that published a release, as in the blueprint.
    project = projects[kind]
    rendered = workflows(project)
    own = workflows(ROOT)["verify-release.yml"]
    assert job_in(rendered["verify-release.yml"], "followers") == job_in(
        own, "followers"
    )
    assert "workflow_run" not in parse(rendered["screenshot-bot.yml"])["on"]
    assert (project / "scripts/screenshots.sh").is_file()
    # Its Issue lifecycle is the blueprint's, without the start after every run of
    # Release, and its config.toml has the key that makes install write it so and
    # the check of its Lint expect it.
    lifecycle = rendered["issue-lifecycle.yml"]
    assert lifecycle == workflows(ROOT)["issue-lifecycle.yml"]
    assert "workflow_run" not in parse(lifecycle)["on"]
    config = tomllib.loads(
        (project / ".github/issue-assistant/config.toml").read_text("utf-8")
    )
    assert config["releases"]["sweep_after_release_workflow"] is False


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_closes_an_issue_whose_fix_makes_no_release(
    projects: Mapping[str, Path], kind: str
) -> None:
    # Right after each run of Issue lifecycle, which labels the fixed issues, a
    # workflow of its own closes those whose every fix makes no release: Issue
    # lifecycle stays the issue assistant's template, which its check keeps as it is
    # (decision 1234).
    project = projects[kind]
    rendered = workflows(project)
    unreleased = rendered["unreleased-fixes.yml"]
    assert unreleased == workflows(ROOT)["unreleased-fixes.yml"]
    events = parse(unreleased)["on"]
    lifecycle = parse(rendered["issue-lifecycle.yml"])
    assert events["workflow_run"] == {
        "workflows": [lifecycle["name"]],
        "types": ["completed"],
    }
    assert set(lifecycle["jobs"]) == {"lifecycle"}
    assert events["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True
    close = job_in(unreleased, "close")
    assert close["permissions"] == {
        "contents": "read",
        "issues": "write",
        "pull-requests": "read",
    }
    # Not after a failed run, nor after one by hand, which may be a dry run, nor after
    # the merge of a pull request that can't fix an issue without a release: 120 of
    # 145 on a busy day.
    condition = condition_of(close)
    by_hand = "github.event_name == 'workflow_dispatch'"
    assert condition.startswith(f"!github.event.repository.fork && ({by_hand} || ")
    runs = job_expression(condition.replace(by_hand, "False"))
    merged = {
        "conclusion": "success",
        "event": "pull_request_target",
        "display_title": "docs: say how the cards count",
        "head_branch": "docs/cards",
    }
    assert runs(merged)
    assert runs(merged | {"event": "schedule", "display_title": "Issue lifecycle"})
    for other in (
        {"conclusion": "failure"},
        {"event": "workflow_dispatch"},
        {"display_title": "feat(cards): count the darts"},
        {"display_title": "fix!: count the darts"},
        {"display_title": "perf: count faster"},
        {"head_branch": "renovate/python-3.x"},
        {"head_branch": "release-please--branches--main--components--demo"},
        {"head_branch": "blueprint/update"},
        {"head_branch": "bot/screenshots"},
    ):
        assert not runs(merged | other), other
    step = step_named(close, "Close the issues whose every fix makes no release")
    assert step["env"]["DRY_RUN"] == "${{ inputs.dry_run || false }}"
    assert "unreleased-fixes" in step["run"]
    assert "--dry-run" in step["run"]
    # The step keeps the status of the command through its tee, and the runs go one
    # after the other, so that no issue gets two closing lines.
    assert step["run"].startswith("# The status of the command, not that of tee")
    assert "\nset -o pipefail\n" in step["run"]
    assert parse(unreleased)["concurrency"] == {
        "group": "${{ github.workflow }}",
        "cancel-in-progress": False,
    }
    assert (project / ".github/blueprint/unreleased.py").is_file()
    # The documents say when a fixed issue closes.
    for name in ("SUPPORT.md", "AGENTS.md", "CONTRIBUTING.md"):
        assert "closes it at once" in (project / name).read_text("utf-8"), name
    assert "or at once when the type of the title makes no release" in (
        project / ".github/pull_request_template.md"
    ).read_text("utf-8")
    config = (project / ".github/issue-assistant/config.toml").read_text("utf-8")
    assert "workflow Unreleased fixes, except in a template" in config


# The jobs of After the checks that dismiss the accepted alerts of a pull request after
# each of its scans, in place of a run of Findings and one of Bot health for each
# (decision 1043): the dismissal, its second try and the comment when both failed.
DISMISSAL = ("findings", "findings-again", "findings-failed")


# The scans of a pull request after which they run.
PULL_REQUEST_SCANS = ["CodeQL", "OSV-Scanner", "Workflow security"]


def test_after_the_checks_dismisses_the_accepted_alerts_of_a_pull_request() -> None:
    flows = workflows(ROOT)
    after = parse(flows["after-checks.yml"])
    findings = parse(flows["findings.yml"])
    first = job_in(after, "findings")
    # After each scan of a pull request from a branch of this repository whose commit
    # is still its head, whatever the scan found, as Findings ran before; never after
    # the scan of a fork, which keeps its threads for a person, nor after one of main;
    # and not once the coach found no open alert (decision 1466).
    assert condition_of(first) == (
        "always() && needs.coach.outputs.alerts != 'false' && "
        "!github.event.repository.fork && "
        f"contains(fromJSON('{json.dumps(PULL_REQUEST_SCANS)}'), "
        "github.event.workflow_run.name) && "
        "github.event.workflow_run.event == 'pull_request' && "
        "github.event.workflow_run.head_repository.full_name == github.repository && "
        "contains(github.event.workflow_run.pull_requests.*.head.sha, "
        "github.event.workflow_run.head_sha)"
    )
    # The scans are those of Findings but OpenSSF Scorecard, which scans main alone,
    # and After the checks follows the end of each.
    scans = findings["on"]["workflow_run"]["workflows"]
    assert sorted(set(scans) - {"OpenSSF Scorecard"}) == PULL_REQUEST_SCANS
    assert set(PULL_REQUEST_SCANS) <= watched_after_the_checks(
        flows["after-checks.yml"]
    )
    scorecard = parse(flows["scorecard.yml"])["on"]
    assert "pull_request" not in scorecard
    assert scorecard["push"]["branches"] == ["main"]
    # Findings runs after the scans of main alone, as install of the issue assistant
    # writes it for the key of config.toml, which its check in Lint expects; still
    # every morning and after a push of findings.toml.
    assert findings["on"]["workflow_run"]["branches"] == ["main"]
    assert set(findings["on"]) == {
        "schedule",
        "push",
        "workflow_run",
        "workflow_dispatch",
    }
    assert findings["on"]["push"] == {
        "branches": ["main"],
        "paths": [".github/findings.toml"],
    }
    config = tomllib.loads(
        (ROOT / ".github/issue-assistant/config.toml").read_text(encoding="utf-8")
    )
    assert config["findings"] == {"pull_requests": False}
    # Both tries call the reusable workflow of Findings at the pin of findings.yml,
    # which the Issue assistant sync moves with it, with its rights and no dry run.
    # They keep its group for the branch of the pull request, in which the newest
    # scan dismisses every accepted alert, and take none of their own, such as the
    # group of the PR coach for each commit.
    own = job_in(findings, "findings")
    assert own["uses"].startswith(
        "Dennis-Otto/issue-assistant/.github/workflows/reusable-findings.yml@"
    )
    for job_id in DISMISSAL[:2]:
        called = job_in(after, job_id)
        assert called["uses"] == own["uses"]
        assert called["permissions"] == own["permissions"]
        assert called["permissions"] == {
            "contents": "read",
            "security-events": "write",
        }
        assert called["with"] == {"dry_run": False}
        assert "concurrency" not in called
    # The second try after any failure of the first, and only then; the comment only
    # after both failed.
    again = job_in(after, "findings-again")
    assert again["needs"] == "findings"
    assert condition_of(again) == "failure() && needs.findings.result == 'failure'"
    failed = job_in(after, "findings-failed")
    assert failed["needs"] == ["findings", "findings-again"]
    assert condition_of(failed) == (
        "always() && needs.findings-again.result == 'failure'"
    )
    # The comment writes to the pull request alone, through GitHub's API alone, once
    # for each commit, and stops when Harden-Runner doesn't block.
    assert failed["permissions"] == {"pull-requests": "write"}
    assert failed["concurrency"] == {
        "group": "${{ github.workflow }}-findings-"
        "${{ github.event.workflow_run.head_sha }}",
        "cancel-in-progress": False,
    }
    blocking = failed["steps"][0]["with"]
    assert blocking["egress-policy"] == "block"
    assert blocking["allowed-endpoints"].split() == ["api.github.com:443"]
    names = [each.get("name") for each in failed["steps"]]
    assert names.index("Make sure that Harden-Runner blocks") < names.index(
        "Say on the pull request that its accepted alerts stay"
    )
    said = step_in(failed, "Say on the pull request that its accepted alerts stay")
    assert said["run"].startswith('eval "$OUTAGE"\n')
    assert 'once gh pr comment "$PULL"' in said["run"]
    # Bot health still watches Findings on main, opens and closes its issue, and
    # gives it its one try.
    assert "Findings" in watched_by_bot_health(ROOT)
    assert "Findings" in ONE_TRY


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_dismisses_the_accepted_alerts_of_a_pull_request_alike(
    projects: Mapping[str, Path], kind: str
) -> None:
    project = projects[kind]
    rendered = workflows(project)
    own = workflows(ROOT)
    for job_id in DISMISSAL:
        assert job_in(rendered["after-checks.yml"], job_id) == job_in(
            own["after-checks.yml"], job_id
        ), job_id
    # Its Findings is the blueprint's, for the scans of main alone, and its
    # config.toml has the key that makes install write it so and the check of its
    # Lint expect it.
    assert rendered["findings.yml"] == own["findings.yml"]
    config = tomllib.loads(
        (project / ".github/issue-assistant/config.toml").read_text("utf-8")
    )
    assert config["findings"]["pull_requests"] is False
    # Each scan of a pull request is a workflow of the project, whose end After the
    # checks follows.
    names = {parse(text)["name"] for text in rendered.values()}
    assert set(PULL_REQUEST_SCANS) <= names
    assert set(PULL_REQUEST_SCANS) <= watched_after_the_checks(
        rendered["after-checks.yml"]
    )


def test_the_screenshot_bot_runs_no_code_with_a_token_that_writes() -> None:
    workflow = (ROOT / ".github/workflows/screenshot-bot.yml").read_text(
        encoding="utf-8"
    )
    parsed = parse(workflow)
    # After a change of main and every week; never for a pull request. After a
    # release, the release bot starts a run by hand, so that no run of Release that
    # published nothing starts one (#1000).
    assert parsed["on"]["push"] == {"branches": ["main"]}
    assert set(parsed["on"]) == {"push", "schedule", "workflow_dispatch"}
    assert "workflow_run" not in workflow
    assert "pull_request" not in workflow
    assert parsed["permissions"] == {}
    assert parsed["env"]["BRANCH"] == "bot/screenshots"
    assert parsed["env"]["HEADLINE"] == "docs: update the screenshots"
    plan = job_in(parsed, "plan")
    assert " screenshots due --since " in scripts_of(plan)
    # A due plan starts a run by hand, which renders; a push that is not due never
    # replaces a waiting render of one that is, since only the runs by hand wait in
    # one group, and the newest of those that wait replaces an older one.
    assert condition_of(plan) == (
        "!github.event.repository.fork && github.event_name != 'workflow_dispatch'"
    )
    assert (
        'gh api --header "$API_VERSION_HEADER" --method POST '
        '"repos/$GH_REPO/actions/workflows/screenshot-bot.yml/dispatches" -f ref=main'
    ) in scripts_of(plan)
    assert plan["permissions"] == {"actions": "write", "contents": "read"}
    assert "secrets." not in values_of(plan)
    assert parsed["concurrency"] == RENDERS_ONE_AT_A_TIME
    for job in parsed["jobs"].values():
        assert "concurrency" not in job or job is parsed["jobs"]["pull-request"]
    # The job start names the newest commit of the branch, after any wait, and the
    # shards of the settings; it runs only blueprint.py, with a token that reads.
    start = job_in(parsed, "start")
    assert condition_of(start) == (
        "!github.event.repository.fork && github.event_name == 'workflow_dispatch'"
    )
    assert start["permissions"] == {"contents": "read"}
    assert " screenshots due " in f"{scripts_of(start)} "
    assert " screenshots plan " in f"{scripts_of(start)} "
    assert "bash scripts/screenshots.sh" not in values_of(start)
    # The script of the project runs without secrets and with a token that reads, in
    # one job for each shard of the settings, each with its name.
    render = job_in(parsed, "render")
    assert render["needs"] == "start"
    assert render["strategy"] == {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(needs.start.outputs.shards) }}"},
    }
    (rendering,) = [
        step
        for step in render["steps"]
        if step.get("run") == "exec bash scripts/screenshots.sh"
    ]
    assert rendering["env"] == {"SCREENSHOTS_SHARD": "${{ matrix.shard }}"}
    # Within the time limit of the settings, or else that of the job, which the
    # settings name for the script without a limit of its own.
    assert rendering["timeout-minutes"] == (
        "${{ fromJSON(needs.start.outputs.timeout_minutes) }}"
    )
    assert render["timeout-minutes"] == screenshots.JOB_MINUTES
    assert screenshots.MOST_MINUTES <= screenshots.JOB_MINUTES - 15
    assert render["permissions"] == {"contents": "read"}
    assert "secrets." not in values_of(render)
    assert "environment" not in render
    assert all(
        step.get("with", {}).get("persist-credentials") is False
        for step in steps_using(render, "actions/checkout")
    )
    assert " screenshots keep " in scripts_of(render)
    assert "\nuv venv --quiet .venv-docs\n" in scripts_of(render)
    shard, failed = steps_using(render, "actions/upload-artifact")
    assert shard["with"]["name"] == "screenshots-${{ matrix.id }}"
    # A failed shard keeps the folder that the settings name, for a person, under a
    # name that the job collect doesn't take, by its shard and attempt.
    assert render["steps"][-1] == failed
    assert condition_of(failed) == (
        "failure() && needs.start.outputs.failure_folder != ''"
        " && steps.blocks.outcome != 'failure'"
    )
    assert failed["with"] == {
        "name": "failed-render-${{ matrix.id }}-attempt-${{ github.run_attempt }}",
        "path": "${{ needs.start.outputs.failure_folder }}",
        "if-no-files-found": "warn",
        "retention-days": 7,
    }
    assert not fnmatch.fnmatchcase(failed["with"]["name"], "screenshots-*")
    for output in ("skip_wait", "timeout_minutes", "failure_folder"):
        assert start["outputs"][output] == f"${{{{ steps.start.outputs.{output} }}}}"
    # Harden-Runner blocks every host but those of the steps and of the settings once
    # the settings name hosts, and only records the traffic without them.
    hardening = render["steps"][0]
    assert hardening["uses"].startswith("step-security/harden-runner@")
    assert hardening["with"]["egress-policy"] == BY_THE_SETTINGS
    allowed = hardening["with"]["allowed-endpoints"]
    assert allowed.endswith(" ${{ needs.start.outputs.hosts }}")
    endpoints = allowed.removesuffix(" ${{ needs.start.outputs.hosts }}").split()
    for endpoint in endpoints:
        assert ENDPOINT.fullmatch(endpoint), endpoint
    # uv from the mirror of Astral or GitHub's releases, by the list of its versions.
    assert {
        "releases.astral.sh:443",
        "raw.githubusercontent.com:443",
        "release-assets.githubusercontent.com:443",
        "pypi.org:443",
        "files.pythonhosted.org:443",
    } <= set(endpoints)
    # The job collect puts the shards together once every one rendered, and checks
    # each with blueprint.py of that commit; it runs nothing of the script.
    collector = job_in(parsed, "collect")
    assert collector["needs"] == ["start", "render"]
    assert condition_of(collector) == "needs.render.result == 'success'"
    assert collector["permissions"] == {"contents": "read"}
    assert "secrets." not in values_of(collector)
    assert not any(
        "\nbash scripts/" in f"\n{step.get('run', '')}" for step in collector["steps"]
    )
    (fetched,) = steps_using(collector, "actions/download-artifact")
    assert fetched["with"]["pattern"] == "screenshots-*"
    assert " screenshots collect " in scripts_of(collector)
    (collected,) = steps_using(collector, "actions/upload-artifact")
    assert collected["with"]["name"] == "screenshots"
    # Only the job that runs nothing of the script has the release app, and takes
    # the pictures as data, checked by blueprint.py of main.
    opener = job_in(parsed, "pull-request")
    assert opener["needs"] == ["start", "collect"]
    assert opener["environment"]["name"] == "release"
    assert "bash scripts/screenshots.sh" not in values_of(opener)
    # Its tool, the settings of main, which name the files besides pictures that it
    # takes, and the Markdown of the pages, whose named sizes it corrects from the
    # numbers of those pictures; no picture of main.
    assert (
        "/.github/blueprint.py\n/.github/blueprint/\n/.github/screenshots.toml\n"
        "/blueprint.py\n/blueprint/\n/*.md\n/docs/**/*.md\n"
    ) in [
        step.get("with", {}).get("sparse-checkout")
        for step in steps_using(opener, "actions/checkout")
    ]
    assert " screenshots commit " in scripts_of(opener)
    assert opener["concurrency"] == {
        "group": "${{ github.workflow }}-pull-request",
        "cancel-in-progress": False,
    }
    assert app_permissions(opener)["workflows"] == "write"
    # Auto-merge goes on by the tool alone, which leaves it off after a person turned it
    # off, and a new render starts the branch bot (decision 1476).
    assert 'python3 "$tool" --repo "$GH_REPO" auto-merge "$open"' in scripts_of(opener)
    assert "gh pr merge" not in scripts_of(opener)
    assert "/actions/workflows/update-branches.yml/dispatches" in scripts_of(opener)
    assert 'author.login == \\"app/$APP_SLUG\\"' in scripts_of(opener)
    # A render that waited renders main as it is now, every shard the same commit,
    # and the commits start from it (paperless-unified-search#316).
    (newest,) = steps_using(start, "actions/checkout")
    assert newest["with"]["ref"] == "${{ github.ref }}"
    assert start["outputs"]["sha"] == "${{ steps.start.outputs.sha }}"
    # The jobs without the environment release check out the branch of the run, and
    # git the named commit of its history, so that no input of actions/checkout takes
    # a commit from another job: CodeQL takes such a one for code of a pull request
    # (actions/cache-poisoning/poisonable-step, actions/untrusted-checkout/medium).
    for job in (render, collector):
        (checkout,) = steps_using(job, "actions/checkout")
        assert checkout["with"]["ref"] == "${{ github.ref }}"
        assert checkout["with"]["fetch-depth"] == 0
        pinned = step_named(job, "Check out the commit that the job start names")
        assert job["steps"].index(pinned) == job["steps"].index(checkout) + 1
        assert pinned["env"] == {"COMMIT": "${{ needs.start.outputs.sha }}"}
        assert pinned["run"] == (
            '[[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]]\n'
            'git merge-base --is-ancestor "$COMMIT" HEAD\n'
            'git checkout --quiet --detach "$COMMIT"\n'
        )
    (checkout,) = steps_using(opener, "actions/checkout")
    assert checkout["with"]["ref"] == "${{ needs.start.outputs.sha }}"
    assert_main_has_the_rendered_commit(opener, "start")
    assert "SHA: ${{ needs.start.outputs.sha }}" in workflow
    assert "STALE: ${{ needs.collect.outputs.stale }}" in workflow
    assert "needs.render.outputs" not in workflow
    assert "github.sha" not in workflow
    # When main changed a file of the pull request meanwhile, the token of the job
    # starts the workflow anew, and the release app needs no right for it.
    assert opener["permissions"] == {"actions": "write", "contents": "read"}
    assert "actions" not in app_permissions(opener)
    assert " screenshots overtaken " in scripts_of(opener)
    assert (
        'GH_TOKEN="$ACTIONS_TOKEN" gh api --header "$API_VERSION_HEADER" '
        "--method POST \\\n    "
        '"repos/$GH_REPO/actions/workflows/screenshot-bot.yml/dispatches" -f ref=main'
    ) in scripts_of(opener)
    for job in (plan, start, render, collector, opener):
        assert "${{" not in scripts_of(job)
    # The bot-health bot keeps an issue open while the bot fails.
    health = (ROOT / ".github/workflows/bot-health.yml").read_text(encoding="utf-8")
    assert ", Screenshots, " in health


# The events that start a workflow with the rights of main for the work of anybody,
# which the audit dangerous-triggers of zizmor names.
DANGEROUS_EVENTS = {"issue_comment", "pull_request_target", "workflow_run"}


def test_zizmor_accepts_no_workflow_that_starts_on_no_dangerous_event() -> None:
    # An acceptance that a workflow no longer needs would hide the finding of the day
    # on which it starts on such an event again, without a word of why it may. The
    # screenshot bot kept one after its start by the end of Release was gone (#1000).
    flows = workflows(ROOT)
    accepted = accepted_dangerous_triggers()
    assert accepted
    needless = {
        name
        for name in accepted
        if name not in flows or not DANGEROUS_EVENTS & set(parse(flows[name])["on"])
    }
    assert not needless
    assert "screenshot-bot.yml" not in accepted


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("artifacts", "shards", "stale"),
    [
        # No shard kept anything: no artifact, and no folder.
        ((), [], False),
        # One artifact alone comes into the folder itself.
        (("",), [""], True),
        # Several, each into a folder of its own.
        (
            ("screenshots-en", "screenshots-de"),
            ["/screenshots-de/", "/screenshots-en/"],
            True,
        ),
    ],
)
def test_the_job_collect_takes_the_folder_of_every_shard(
    tmp_path: Path, artifacts: tuple[str, ...], shards: list[str], stale: bool
) -> None:
    script = step_named(
        job_in(workflows(ROOT)["screenshot-bot.yml"], "collect"),
        "Put the shards together",
    )["run"]
    temp = tmp_path / "temp"
    temp.mkdir()
    for artifact in artifacts:
        folder = temp / "shards" / artifact
        (folder / "files/docs").mkdir(parents=True)
        (folder / "report.json").write_text("{}", encoding="utf-8")
    output, summary = tmp_path / "output", tmp_path / "summary"
    result, calls = run_workflow_step(
        tmp_path,
        script,
        tmp_path,
        # The tool keeps a folder for the pull request when it got a shard.
        {"python3": 'if (($# > 4)); then mkdir -p "$4"; touch "$4/report.json"; fi\n'},
        RUNNER_TEMP=temp.as_posix(),
        GITHUB_OUTPUT=output.as_posix(),
        GITHUB_STEP_SUMMARY=summary.as_posix(),
        APP="",
    )

    assert result.returncode == 0, result.stderr
    folders = [f"{(temp / 'shards').as_posix()}{shard}" for shard in shards]
    collected = (temp / "screenshots").as_posix()
    assert calls == [
        " ".join(["python3 blueprint.py screenshots collect", collected, *folders])
    ]
    written = output.read_text(encoding="utf-8") if output.exists() else ""
    assert ("stale=true" in written) == stale
    # Without the release app, the run says where the pictures are.
    assert ("the artifact screenshots of this run" in result.stdout) == stale


def test_the_pictures_of_the_blueprint_renew_themselves_after_a_release() -> None:
    # The recording and the dashboard of the README come from
    # scripts/docs-pictures.sh, which the picture bot of the blueprint runs after a
    # release that changed what they show, and on demand.
    workflow = (ROOT / ".github/workflows/docs-pictures.yml").read_text(
        encoding="utf-8"
    )
    parsed = parse(workflow)
    assert parsed["on"]["workflow_run"]["workflows"] == ["Release"]
    assert "workflow_dispatch" in parsed["on"]
    assert "pull_request" not in workflow
    assert parsed["env"]["BRANCH"] == "bot/pictures"
    assert parsed["env"]["HEADLINE"] == "docs: renew the pictures"
    assert parsed["env"]["SCRIPT"] == "scripts/docs-pictures.sh"
    plan = job_in(parsed, "plan")
    # By hand, or once the merge of a release pull request into main has released.
    assert condition_of(plan) == (
        "github.repository == 'Dennis-Otto/repo-blueprint' && ( "
        "github.event_name == 'workflow_dispatch' || ( "
        "github.event.workflow_run.conclusion == 'success' && "
        "github.event.workflow_run.event == 'push' && "
        "startsWith(github.event.workflow_run.head_commit.message, 'chore: release ')"
        " ) )"
    )
    assert '--script "$SCRIPT" --paths "$PATHS"' in scripts_of(plan)
    # zizmor accepts its start after a release, with the reason in its configuration.
    assert "docs-pictures.yml" in accepted_dangerous_triggers()
    render = job_in(parsed, "render")
    assert 'bash "$SCRIPT"' in [step.get("run") for step in render["steps"]]
    assert "secrets." not in values_of(render)
    assert "environment" not in render
    opener = job_in(parsed, "pull-request")
    assert opener["environment"]["name"] == "release"
    assert 'blueprint.py --repo "$GH_REPO" auto-merge "$open"' in scripts_of(opener)
    assert "gh pr merge" not in scripts_of(opener)
    # As the screenshot bot: main as it is now, and a new run when main changed a
    # file of the pull request while the pictures rendered.
    (rendering,) = steps_using(render, "actions/checkout")
    assert rendering["with"]["ref"] == "${{ github.ref }}"
    assert "SHA: ${{ needs.render.outputs.sha }}" in workflow
    assert opener["permissions"] == {"actions": "write", "contents": "read"}
    assert " screenshots overtaken " in scripts_of(opener)
    assert "actions/workflows/docs-pictures.yml/dispatches" in scripts_of(opener)
    assert_main_has_the_rendered_commit(opener)
    for job in (plan, render, opener):
        assert "${{" not in scripts_of(job)
    # The files whose change in a release can change the pictures.
    listed = (ROOT / ".github/docs-pictures/paths.txt").read_text(encoding="utf-8")
    for pattern in ("copier.yml", "template/**", ".github/workflows/**"):
        assert f"\n{pattern}\n" in listed, pattern
    script = (ROOT / "scripts/docs-pictures.sh").read_text(encoding="utf-8")
    # The video that the website plays in place of the GIF, the picture that shows
    # until it plays, and the smaller social preview of the home page.
    assert '\n  tar -xf "$recording" -C docs/images\n' in script
    for picture in ("copier-copy.mp4", "copier-copy.webp", "social-preview.webp"):
        assert f" {picture}" in script, picture
    for picture in ("copier-copy.gif", "dashboard.png"):
        assert f"docs/images/{picture}" in script, picture
    # Public pages of GitHub, in both themes, by the Playwright of the starter
    # scripts, from pages that no longer change and with a clock that stands still.
    assert "python3 /work/.github/docs-pictures/github_pages.py /tmp/github" in script
    assert "-r /work/stacks/screenshots/requirements-browser.txt" in script
    for pattern in (
        ".github/social-preview/Dockerfile",
        "stacks/screenshots/requirements-browser.txt",
    ):
        assert f"\n{pattern}\n" in listed, pattern
    pages = (ROOT / ".github/docs-pictures/github_pages.py").read_text(encoding="utf-8")
    assert "page.clock.set_fixed_time(CLOCK)" in pages
    names = re.findall(r'^        "(github-[a-z-]+)",$', pages, re.M)
    assert names == [
        "github-update-pull-request",
        "github-release",
        "github-pr-coach",
    ]
    # The pages of docs/features/ show them, in English and in German.
    for suffix in (".md", ".de.md"):
        text = "".join(
            page.read_text(encoding="utf-8")
            for page in sorted((ROOT / "docs/features").glob(f"*{suffix}"))
            if page.name.endswith(".de.md") == (suffix == ".de.md")
        )
        for name in names:
            assert f'srcset="../images/{name}.dark.png"' in text, (suffix, name)
            assert f'<img src="../images/{name}.png"' in text, (suffix, name)
    for name in names:
        for suffix in ("", ".dark"):
            taken = ROOT / f"docs/images/{name}{suffix}.png"
            assert taken.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), taken


def test_the_recording_waits_on_its_first_screen_only_for_what_fits_on_it() -> None:
    # Wait+Screen of VHS reads the first lines of the terminal, as many as its screen
    # has, and not the lines it shows once the output has scrolled: a question below
    # them never matches, and the recording times out. What Copier says before its
    # questions, five lines since 1.0.0, pushed the choice of the license below them
    # (#375). The screen of the tape has 22 lines, as the run that failed showed; a
    # change of its size needs that number counted again.
    tape = (ROOT / ".github/docs-pictures/copier-copy.tape").read_text(encoding="utf-8")
    screen = 22
    for setting in (
        "Set FontSize 18",
        "Set LineHeight 1.2",
        "Set Height 720",
        "Set Padding 20",
        "Set Margin 20",
        "Set WindowBar Colorful",
    ):
        assert f"\n{setting}\n" in tape, setting
    columns = 121
    copier = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    # The output in the order of the tape: the command, what Copier says first and an
    # empty line, and for each question its help, then the line of its answer, which
    # holds the help of a choice while the choice waits. Every question that may be
    # asked counts, so that the lines of a question are never fewer than the real ones.
    before = copier["_message_before_copy"]
    output = ["$ copier copy", *before.splitlines(), ""]
    for name, question in copier.items():
        if name.startswith("_") or question.get("when") is False:
            continue
        output.append(f"🎤 {question['help']}")
        if question.get("multiselect"):
            hint = "(Use arrow keys to move, <space> to select, <a> to toggle, "
            output.append(f"   {hint}<i> to invert)")
        elif "choices" in question:
            output.append("   (Use arrow keys)")
        else:
            output.append("")
    # The line of the screen on which each line of the output ends; the emoji of a
    # question takes two columns.
    ends = []
    row = 0
    for line in output:
        row += max(1, -(-(len(line) + line.count("🎤")) // columns))
        ends.append(row)
    waits = re.findall(r"^Wait\+Screen(?:@\S+)? /(.+)/$", tape, flags=re.MULTILINE)
    assert len(waits) >= 5
    found = 0
    for wait in waits:
        found = next(
            (
                index
                for index in range(found, len(output))
                if re.search(wait, output[index])
            ),
            len(output),
        )
        assert found < len(output), f"Copier prints nothing that /{wait}/ matches"
        assert ends[found] <= screen, f"/{wait}/ waits for line {ends[found]}"
    # Each key of a later question waits for the line of the cursor.
    assert "\nWait /Use arrow keys\\)$/\n" in tape
    assert "\nWait /paperless_sync$/\n" in tape
    assert "\nWait /to invert\\)$/\n" in tape
    assert "\nWait /\\(Y.n\\)$/\n" in tape


def test_the_recording_answers_each_question_that_copier_asks(tmp_path: Path) -> None:
    # The tape presses one Enter for each question, in the order of copier.yml. A
    # question without its key keeps Copier waiting while the tape waits for the prompt,
    # and the recording times out on an empty line; only the run after the next release
    # showed that test_marker had none (#507). A key in the wrong place waits for what
    # another question shows. So a new question needs its key in the tape, and Copier
    # itself says which questions the answers of the tape lead to: those it stores.
    tape = (ROOT / ".github/docs-pictures/copier-copy.tape").read_text(encoding="utf-8")
    copier = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    start = tape.index("\nWait+Screen@60s /The name of the project/\n")
    keys = tape[start : tape.index("\nWait@60s /^\\$$/\n")].split("\nEnter\n")
    # What follows the last key waits for the prompt.
    keys.pop()
    typed = re.findall(r'^Type "(.+)"$', "\n".join(keys), flags=re.MULTILINE)
    assert len(typed) == 3
    down = re.search(r"^Down@\S+ (\d+)$", "\n".join(keys), flags=re.MULTILINE)
    assert down
    kind = list(copier["project_type"]["choices"].values())[int(down[1])]
    # The tape says that it copies a Python package, which asks for python_package.
    assert kind == "python-package"
    project = render(
        tmp_path,
        only=[".copier-answers.yml"],
        project_name=typed[0],
        description=typed[1],
        owner=typed[2],
        project_type=kind,
    )
    answers = load_yaml((project / ".copier-answers.yml").read_text("utf-8"))
    asked = [name for name in copier if name in answers]
    assert len(keys) == len(asked), (
        f"The tape has {len(keys)} keys, Copier asks {len(asked)} questions: {asked}"
    )
    # Each key waits only for what its question shows: its help, or the line of the
    # cursor, which holds its default, the help of a choice or (Y/n).
    for name, key in zip(asked, keys, strict=True):
        question = copier[name]
        if question.get("multiselect"):
            cursor = "(Use arrow keys to move, <space> to select, <i> to invert)"
        elif "choices" in question:
            cursor = "(Use arrow keys)"
        elif question["type"] == "bool":
            cursor = "(Y/n)" if answers[name] else "(y/N)"
        else:
            cursor = str(answers[name])
        waits = re.findall(r"^Wait\S* /(.+)/$", key, flags=re.MULTILINE)
        for wait in waits:
            assert re.search(wait, question["help"]) or re.search(wait, cursor), (
                f"The key of {name} waits for /{wait}/"
            )


def test_the_dry_run_of_the_recording_passes_the_preflight(tmp_path: Path) -> None:
    # The recording ends with create --dry-run, which shows its commands only after a
    # preflight that nothing stops. Without a Git identity and a signed-in GitHub CLI,
    # which a recording without secrets lacks, it would end on the marks of the problems
    # and not on the commands that the README describes, so the image brings both (#507).
    tape = (ROOT / ".github/docs-pictures/copier-copy.tape").read_text(encoding="utf-8")
    command = "cd paperless-sync && python3 .github/blueprint.py create --dry-run"
    assert f'\nType "{command}"\n' in tape
    image = (ROOT / ".github/docs-pictures/Dockerfile").read_text(encoding="utf-8")
    assert "\nCOPY --chmod=755 .github/docs-pictures/gh.sh /usr/local/bin/gh\n" in image
    assert 'git config --system user.name "' in image
    assert 'git config --system user.email "' in image
    repo = "Dennis-Otto/paperless-sync"
    gh = (ROOT / ".github/docs-pictures/gh.sh").as_posix()
    bash = BASH
    assert bash

    def run(arguments: Sequence[str], folder: Path) -> subprocess.CompletedProcess[str]:
        if arguments[0] == "gh":
            return subprocess.run(
                [bash, gh, *arguments[1:]],
                cwd=folder,
                capture_output=True,
                text=True,
                check=False,
            )
        return subprocess.CompletedProcess(
            arguments, 0, preflight.answers(repo)[" ".join(arguments)][1], ""
        )

    findings, plan = bootstrap.preflight(tmp_path, repo, run, (3, 13))
    shown = bootstrap.describe(repo, findings)
    assert all(finding.ok is True for finding in findings), shown
    assert f"{repo} is free on GitHub" in shown
    assert "gh is signed in to github.com as Dennis-Otto" in shown
    assert plan.commits
    assert not plan.resume


def test_the_tools_of_the_website_install_on_windows() -> None:
    # The plugin for the dates requires tzdata on Windows alone. pip-compile on Linux
    # left it out of the lock, and with --require-hashes pip refused all of it there.
    wanted = (ROOT / "stacks/docs/requirements-docs.in").read_text(encoding="utf-8")
    assert "\ntzdata\n" in wanted
    lock = (ROOT / "stacks/docs/requirements-docs.txt").read_text(encoding="utf-8")
    assert re.search(
        r"^tzdata==\S+ \\\n(?:    --hash=sha256:[0-9a-f]{64} \\\n)*"
        r"    --hash=sha256:[0-9a-f]{64}\n",
        lock,
        re.MULTILINE,
    )
