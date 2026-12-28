"""Tests of the template: checks."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import textwrap
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
from shared import (
    load_yaml,
    set_up_of,
)
from shell import BASH, in_bash

from blueprint.binaries import UNREVIEWABLE, Binary, binaries
from blueprint.migrate import project_files
from blueprint.pages import CELL_WORDS, layouts, long_blocks, long_cells, shown
from test_template.rendering import (
    FEATURE_FRAGMENT,
    IDENTITY,
    KINDS,
    NODE,
    ROOT,
    TRANSLATED,
    path_without,
    render,
    renovate_rules,
    run_the_steps,
)


def hooks_step(check: str) -> str:
    start = check.index('step "Git hooks"')
    return check[start : check.index('step "Shell scripts"', start)]


@pytest.mark.parametrize("kind", KINDS)
def test_the_checks_look_at_the_modes_of_the_hooks(
    projects: dict[str, Path], kind: str
) -> None:
    check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")

    # In every kind of project the same, right before the shell scripts.
    assert check.index('\nstep "Git hooks"\n') < check.index('\nstep "Shell scripts"\n')
    assert hooks_step(check) == hooks_step(generic)
    contributing = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "`git update-index --chmod=+x .githooks/pre-push`" in contributing


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_fail_while_git_would_skip_a_hook(
    projects: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert BASH
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the step.
    script = set_up_of(check) + hooks_step(check)
    (repository / "scripts/hooks.sh").write_text(script, encoding="utf-8", newline="\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    def git(*arguments: str) -> None:
        subprocess.run(["git", *arguments], cwd=repository, check=True)

    def step() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [BASH, "scripts/hooks.sh"],
            cwd=repository,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    git("init", "--quiet")
    # The modes in Git alone, the same on every system: as on Windows, a new file is
    # a plain one.
    git("config", "core.fileMode", "false")
    without_hooks = step()
    (repository / ".githooks").mkdir()
    for hook in ("pre-commit", "pre-push"):
        (repository / ".githooks" / hook).write_text(
            "#!/bin/sh\n", encoding="utf-8", newline="\n"
        )
    git("add", ".githooks")
    plain = step()
    git("update-index", "--chmod=+x", ".githooks/pre-push")
    one_plain = step()
    git("update-index", "--chmod=+x", ".githooks/pre-commit")
    executable = step()

    # Every plain hook, and the command that makes them executable.
    assert (plain.returncode, plain.stdout) == (
        1,
        "\n== Git hooks\n"
        ".githooks/pre-commit: is not executable, so git skips it\n"
        ".githooks/pre-push: is not executable, so git skips it\n"
        "Make it executable and commit that: git update-index --chmod=+x"
        " .githooks/pre-commit .githooks/pre-push\n",
    )
    assert (one_plain.returncode, one_plain.stdout) == (
        1,
        "\n== Git hooks\n"
        ".githooks/pre-commit: is not executable, so git skips it\n"
        "Make it executable and commit that: git update-index --chmod=+x"
        " .githooks/pre-commit\n",
    )
    for passed in (without_hooks, executable):
        assert (passed.returncode, passed.stdout) == (
            0,
            "\n== Git hooks\nEvery hook in .githooks/ is executable.\n",
        ), passed.stderr


def text_step(check: str) -> str:
    """The step Text files, with the function before it that lists the files of git."""
    before = set_up_of(check)
    function = before[before.index("# The files of git, tracked or new, each once") :]
    start = check.index('step "Text files"')
    return function + check[start : check.index('step "Diagrams"', start)]


def shell_step(check: str) -> str:
    start = check.index('step "Shell scripts"')
    return check[start : check.index("\nfi\n", start) + 4]


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_its_text_files_and_scripts_as_the_blueprint(
    projects: dict[str, Path], kind: str
) -> None:
    check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    assert text_step(check) == text_step(own)
    assert shell_step(check) == shell_step(own)
    assert "--deduplicate" in text_step(check)


def a_repository_with_problems(repository: Path) -> Path:
    """A repository with a text file for each problem, one with all of them, a merge
    that leaves a conflict, and the files that the step leaves alone: binary, empty,
    deleted and ignored ones and the licenses."""

    def git(*arguments: str) -> None:
        subprocess.run(
            ["git", "-c", "core.autocrlf=false", *arguments],
            cwd=repository,
            capture_output=True,
            check=arguments[0] != "merge",
        )

    repository.mkdir()
    git("init", "--quiet", "--initial-branch=main")
    files = {
        "crlf.md": b"one\r\ntwo\r\n",
        "spaces.txt": b"one\ntwo \n",
        "tab.py": b"x = 1\t\n",
        "end.txt": b"one\ntwo",
        "all.txt": b"<<<<<<< HEAD\r\nx \r\nend ",
        "conflict.py": b"a = 1\n<<<<<<< HEAD\nb = 2\n=======\nb = 3\n>>>>>>> side\n",
        # A marker alone, before the CR of its line ending, on every system.
        "bare.txt": b"x\r\n>>>>>>>\r\n",
        # A heading of Markdown, and lines that only look like markers.
        "no conflict.md": b"Title\n=======\n\n<<<<<<<< eight\n> >>>>>>> quoted\nx <<<<<<<\n",
        "binary.bin": b"\0one \r\n<<<<<<< HEAD\nend",
        "LICENSE": b"license \n",
        "LICENSES/MIT.txt": b"text \r\nend",
        "empty.txt": b"",
        "lines.txt": b"\n\n",
        "clean.txt": b"clean\n",
        "gone.txt": b"gone \n",
        "merged.txt": b"start\n",
        ".gitignore": b"ignored.txt\n",
    }
    for name, content in files.items():
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        (repository / name).write_bytes(content)
    git("add", "--all")
    git("commit", "--quiet", "-m", "start")
    git("switch", "--quiet", "--create", "side")
    (repository / "merged.txt").write_bytes(b"side\n")
    git("commit", "--quiet", "--all", "-m", "side")
    git("switch", "--quiet", "main")
    (repository / "merged.txt").write_bytes(b"main\n")
    git("commit", "--quiet", "--all", "-m", "main")
    git("merge", "side")
    (repository / "gone.txt").unlink()
    (repository / "new.txt").write_bytes(b"new \n")
    (repository / "ignored.txt").write_bytes(b"ignored \n")
    return repository


@pytest.mark.usefixtures("isolated_git")
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_find_every_problem_of_a_text_file(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    script = check[: check.index('step "Diagrams"')]
    repository = a_repository_with_problems(tmp_path / "repository")

    local = run_the_steps(repository, script)
    ci = run_the_steps(repository, script, ci=True)

    assert local.returncode == 1, local.stderr
    assert local.stderr == ""
    lines = local.stdout.splitlines()
    assert lines[:2] == ["", "== Text files"]
    # Each problem once, those of the file of the merge too, which git lists for each
    # side of its conflict.
    assert sorted(lines[2:-2]) == [
        "all.txt: has CRLF line endings",
        "all.txt: has conflict markers",
        "all.txt: has trailing whitespace",
        "all.txt: lacks the line break at its end",
        "bare.txt: has CRLF line endings",
        "bare.txt: has conflict markers",
        "conflict.py: has conflict markers",
        "crlf.md: has CRLF line endings",
        "end.txt: lacks the line break at its end",
        "merged.txt: has conflict markers",
        "new.txt: has trailing whitespace",
        "spaces.txt: has trailing whitespace",
        "tab.py: has trailing whitespace",
    ]
    # The problems of a file together, in the order of the checks.
    first = lines.index("all.txt: has CRLF line endings")
    assert lines[first : first + 4] == [
        "all.txt: has CRLF line endings",
        "all.txt: has trailing whitespace",
        "all.txt: lacks the line break at its end",
        "all.txt: has conflict markers",
    ]
    assert lines[-2:] == [
        "Fix the 13 problem(s) above; .editorconfig sets up most editors for it.",
        "A conflict needs a person: keep the lines that belong, and delete the markers.",
    ]
    # In the CI, each problem is an annotation at its line as well.
    assert ci.returncode == 1
    annotations = [line for line in ci.stdout.splitlines() if line.startswith("::")]
    assert len(annotations) == 13
    for annotation in [
        "::error file=conflict.py,line=2,title=Text files::has conflict markers",
        "::error file=bare.txt,line=2,title=Text files::has conflict markers",
        "::error file=merged.txt,line=1,title=Text files::has conflict markers",
        "::error file=all.txt,line=1,title=Text files::has conflict markers",
        "::error file=all.txt,line=3,title=Text files::lacks the line break at its end",
        "::error file=tab.py,line=1,title=Text files::has trailing whitespace",
    ]:
        assert annotation in annotations


@pytest.mark.usefixtures("isolated_git")
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_find_the_same_problems_without_perl(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    script = check[: check.index('step "Diagrams"')]
    repository = a_repository_with_problems(tmp_path / "repository")
    without = path_without(tmp_path / "bin", "perl")

    with_perl = run_the_steps(repository, script)
    with_tail = run_the_steps(repository, script, path=without)

    assert "lacks the line break at its end" in with_perl.stdout
    assert (with_tail.returncode, with_tail.stdout) == (1, with_perl.stdout)


def stub_in_front(folder: Path, name: str, script: str) -> str:
    """A PATH with a bash script as the command name in front of the PATH of the
    tests: the script runs the real command after it drops its own folder."""
    folder.mkdir()
    (folder / name).write_text(
        f'#!/usr/bin/env bash\n{script}\nPATH="${{PATH#*:}}"\nexec {name} "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    (folder / name).chmod(0o755)
    return f"{folder}{os.pathsep}{os.environ['PATH']}"


@pytest.mark.usefixtures("isolated_git")
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_find_the_same_problems_with_the_grep_of_macos(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # The grep of macOS reads -Z as gzip, and ends no name with a NUL for it: the
    # step asks for the NUL with --null, which every grep knows.
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    script = check[: check.index('step "Diagrams"')]
    repository = a_repository_with_problems(tmp_path / "repository")
    bsd = stub_in_front(
        tmp_path / "bsd",
        "grep",
        'for word in "$@"; do\n'
        '  if [[ "$word" == -[!-]*Z* ]]; then echo "-Z is gzip here" >&2; exit 2; fi\n'
        "done",
    )

    gnu = run_the_steps(repository, script)
    macos = run_the_steps(repository, script, path=bsd)

    assert "has conflict markers" in gnu.stdout
    assert (macos.returncode, macos.stdout, macos.stderr) == (1, gnu.stdout, "")


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_stop_on_a_git_older_than_2_31(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    (repository / "spaces.txt").write_bytes(b"spaces \n")
    old = stub_in_front(
        tmp_path / "old",
        "git",
        'for word in "$@"; do\n'
        '  if [[ "$word" == --deduplicate ]]; then exit 129; fi\n'
        "done",
    )

    result = run_the_steps(
        repository, check[: check.index('step "Diagrams"')], path=old
    )

    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        "\n== Text files\n",
        "scripts/check.sh needs Git 2.31 or newer.\n",
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("files", [{}, {"binary.bin": b"\0text \n"}])
def test_the_checks_pass_without_text_files(
    projects: dict[str, Path], tmp_path: Path, files: dict[str, bytes]
) -> None:
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    for name, content in files.items():
        (repository / name).write_bytes(content)

    result = run_the_steps(repository, check[: check.index('step "Diagrams"')])

    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "\n== Text files\nEvery text file is clean.\n",
        "",
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_ci_never_skips_shellcheck(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    script = set_up_of(check) + shell_step(check)
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    (repository / "tool.sh").write_text("echo tool\n", encoding="utf-8", newline="\n")
    without = path_without(tmp_path / "bin", "shellcheck")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    calls = tmp_path / "calls"
    (stubs / "shellcheck").write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" >> '{calls.as_posix()}'\n",
        encoding="utf-8",
        newline="\n",
    )
    (stubs / "shellcheck").chmod(0o755)

    local = run_the_steps(repository, script, path=without)
    ci = run_the_steps(repository, script, path=without, ci=True)
    checked = run_the_steps(repository, script, path=f"{stubs}{os.pathsep}{without}")

    assert (local.returncode, local.stdout) == (
        0,
        "\n== Shell scripts\nshellcheck is not installed here; the CI runs it.\n",
    )
    assert (ci.returncode, ci.stdout) == (
        1,
        "\n== Shell scripts\n"
        "Checking the shell scripts needs ShellCheck, which this runner lacks.\n",
    )
    assert (checked.returncode, checked.stdout) == (
        0,
        "\n== Shell scripts\nshellcheck found nothing in 1 script(s).\n",
    )
    assert calls.read_text(encoding="utf-8") == "tool.sh\n"


def annotate_function(check: str) -> str:
    start = check.index("\nannotate() {\n")
    return check[start : check.index("\n}\n", start) + 3]


PYTHON_ANNOTATIONS = [
    "  mypy --no-pretty --show-error-end 2>&1 | annotate mypy\n",
    '  junit=("--junitxml=$report" -o junit_family=xunit1)\n',
    '    annotate pytest "$report"\n',
]


# What each kind writes as annotations through blueprint.py annotate, besides
# ShellCheck; Ruff, Psalm and Biome write their own, and tsc through the problem
# matcher of actions/setup-node.
TOOL_ANNOTATIONS = {
    "home-assistant": PYTHON_ANNOTATIONS,
    "github-action": PYTHON_ANNOTATIONS,
    "python-package": PYTHON_ANNOTATIONS,
    "nextcloud-app": [
        "  vendor/bin/php-cs-fixer fix --dry-run --diff 2>&1 | annotate php-cs-fixer\n",
        "vendor/bin/phpunit --log-junit build/phpunit.xml \\\n",
        "    annotate phpunit build/phpunit.xml\n",
    ],
    "node-package": ["  npm test 2>&1 | annotate node-test\n"],
    "chrome-extension": ["  npm test 2>&1 | annotate node-test\n"],
    "electron-app": ["  npm test 2>&1 | annotate node-test\n"],
    # Vitest writes the annotations of a Worker itself.
    "cloudflare-worker": [
        "# the CI, Vitest makes each test that fails an annotation at the line where it"
        " failed.\nnpm test\n"
    ],
    # Hadolint and the self-test of the image, and nothing.
    "container": [],
    "generic": [],
}


# The tools whose findings CONTRIBUTING.md names, besides the text files and
# ShellCheck, and the kinds that have them.
TOOLS_IN_CONTRIBUTING = {
    "Ruff, mypy and pytest": ["home-assistant", "github-action", "python-package"],
    "PHP CS Fixer, Psalm and PHPUnit": ["nextcloud-app"],
    "Biome, the TypeScript compiler and the tests of Node": list(NODE),
}


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_shows_the_findings_of_its_tools_at_their_lines(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # The same function in every kind and in the blueprint, before the first step,
    # with the module of the blueprint.
    assert annotate_function(check) == annotate_function(own)
    assert check.index("\nannotate() {\n") < check.index('\nstep "Text files"\n')
    assert (project / ".github/blueprint/annotate.py").read_bytes() == (
        ROOT / "blueprint/annotate.py"
    ).read_bytes()
    shellcheck = (
        '    shellcheck --format=gcc "${scripts[@]}" 2>&1 | annotate shellcheck\n'
    )
    assert shellcheck in shell_step(check)
    for line in TOOL_ANNOTATIONS[kind]:
        assert line in check, (kind, line)
    for line in PYTHON_ANNOTATIONS:
        assert line in own
        assert (line in check) == (TOOL_ANNOTATIONS[kind] == PYTHON_ANNOTATIONS)
    # CONTRIBUTING.md names the tools of this kind alone.
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "the comment lists them: those of the text files and of ShellCheck" in (
        contributing
    )
    for tools, kinds in TOOLS_IN_CONTRIBUTING.items():
        assert (tools in contributing) == (kind in kinds), (kind, tools)
    if kind in NODE:
        # The problem matcher of tsc comes with actions/setup-node.
        ci = (project / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        assert "uses: actions/setup-node@" in ci


def the_ci_steps(project: Path, *steps: Callable[[str], str]) -> str:
    """The set-up of scripts/check.sh of a project, the Python and blueprint.py that
    the step Pages in one column finds, and the steps that each function cuts out."""
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    tool = (project / ".github/blueprint.py").as_posix()
    python = Path(sys.executable).as_posix()
    return "".join(
        [set_up_of(check), f"python={python}\ntool={tool}\n"]
        + [step(check) for step in steps]
    )


# In the copy of the mutation tests, the annotations come from the tool of the project,
# which is the code with the mutants and fails in the process that the step starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_ci_shows_each_finding_of_shellcheck_at_its_line(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    (repository / "tool.sh").write_text("echo $1\n", encoding="utf-8", newline="\n")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    # What ShellCheck writes in the format of gcc, and how it ends.
    (stubs / "shellcheck").write_text(
        "#!/usr/bin/env bash\n"
        '[[ "$1" == --format=gcc ]] || exit 3\n'
        'echo "$2:1:6: note: Double quote to prevent globbing and word splitting.'
        ' [SC2086]"\n'
        "exit 1\n",
        encoding="utf-8",
        newline="\n",
    )
    (stubs / "shellcheck").chmod(0o755)
    script = the_ci_steps(projects["generic"], shell_step)

    ci = run_the_steps(
        repository, script, path=f"{stubs}{os.pathsep}{os.environ['PATH']}", ci=True
    )

    assert ci.returncode == 1, ci.stderr
    assert ci.stdout == (
        "\n== Shell scripts\n"
        "tool.sh:1:6: note: Double quote to prevent globbing and word splitting."
        " [SC2086]\n"
        "::group::Annotations\n"
        "::error file=tool.sh,line=1,col=6,title=ShellCheck SC2086::Double quote to "
        "prevent globbing and word splitting. https://www.shellcheck.net/wiki/SC2086\n"
        "::endgroup::\n"
    )


def python_tests_step(check: str) -> str:
    start = check.index('step "Tests, with every line and branch covered"')
    return check[start : check.index("\ncoverage report\n", start) + 17]


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("ci", [False, True])
def test_the_ci_shows_each_test_of_pytest_that_fails_at_its_line(
    projects: dict[str, Path], tmp_path: Path, ci: bool
) -> None:
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    (repository / "tests").mkdir()
    (repository / "tests/test_a.py").write_text(
        "def test_passes():\n    assert True\n\n\ndef test_fails():\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    (repository / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    script = the_ci_steps(projects["python-package"], python_tests_step)
    # The Python of the tests, with pytest, pytest-cov and pytest-xdist.
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])

    result = run_the_steps(
        repository,
        script,
        path=path,
        ci=ci,
        variables={"PYTEST_XDIST_AUTO_NUM_WORKERS": "2"},
    )

    assert result.returncode == 1, result.stdout + result.stderr
    annotation = (
        "::error file=tests/test_a.py,line=6,title=pytest%3A "
        "tests/test_a.py%3A%3Atest_fails::assert 1 == 2\n"
    )
    assert (annotation in result.stdout) == ci
    assert "1 failed, 1 passed" in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_path_of_the_taint_analysis_fails_the_ci_too(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Psalm taint analysis"')
    step = check[start : check.index('step "Tests, with every line covered"', start)]
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    psalm = repository / "vendor/bin/psalm"
    psalm.parent.mkdir(parents=True)
    # As Psalm 6 ends a taint analysis that writes a report: with 0 in a workflow of
    # GitHub, which it tells by GITHUB_WORKFLOW, whatever it found.
    psalm.write_text(
        "#!/usr/bin/env bash\n"
        'echo "::error file=lib/A.php,line=3,title=TaintedHtml::lib/A.php:3:1"\n'
        '[[ -n "${GITHUB_WORKFLOW+set}" ]] && exit 0\n'
        "exit 2\n",
        encoding="utf-8",
        newline="\n",
    )
    psalm.chmod(0o755)
    script = set_up_of(check) + step
    result = run_the_steps(
        repository, script, ci=True, variables={"GITHUB_WORKFLOW": "CI (PHP)"}
    )

    assert result.returncode == 2, result.stdout + result.stderr
    assert "::error file=lib/A.php,line=3,title=TaintedHtml::" in result.stdout


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_that_each_check_explains_itself(
    projects: dict[str, Path], kind: str
) -> None:
    check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # After the lock files, with their Python and blueprint.py, the same in every kind
    # of project and in the blueprint.
    assert check.index('\nstep "Lock files"\n') < check.index(
        '\nstep "Explanations of the checks"\n'
    )
    assert explanations_step(check) == explanations_step(own)
    assert '  "$python" "$tool" coach verify\n' in explanations_step(check)


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_fail_on_a_step_without_its_explanation(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    script = the_ci_steps(project, explanations_step)
    path = os.environ["PATH"]

    explained = run_the_steps(project, script, path=path)
    with (project / "scripts/check.sh").open(
        "a", encoding="utf-8", newline="\n"
    ) as file:
        file.write('step "Unexplained"\n')
    unexplained = run_the_steps(project, script, path=path, ci=True)

    assert (explained.returncode, explained.stdout) == (
        0,
        "\n== Explanations of the checks\nEvery required check and every step of "
        "scripts/check.sh is explained, every explanation says how it fixes itself "
        "or why it can't, and every step whether it can pass when it runs again.\n",
    )
    assert unexplained.returncode == 1
    assert unexplained.stderr == (
        "blueprint.py: the step Unexplained of scripts/check.sh has no explanation; "
        "add it to .github/checks.project.toml\n"
    )

    # The explanation of a step of the project needs no rerun: it runs again when it
    # fails, so no repository fails its checks after the update that brings the field.
    with (project / ".github/checks.project.toml").open(
        "a", encoding="utf-8", newline="\n"
    ) as file:
        file.write(
            '\n[step.Unexplained]\nproblem = "P."\nwhy = "W."\nfix = "F."\n'
            'autofix = "Only a person mends it."\n'
        )
    assert run_the_steps(project, script, path=path, ci=True).returncode == 0

    # A step of the blueprint's catalog without it fails, so none slips through.
    catalog = project / ".github/checks.toml"
    catalog.write_text(
        catalog.read_text(encoding="utf-8").replace("rerun = false\n", "", 1),
        encoding="utf-8",
        newline="\n",
    )
    unmarked = run_the_steps(project, script, path=path, ci=True)
    assert unmarked.returncode == 1
    assert "doesn't say in rerun whether it can pass when it runs again" in (
        unmarked.stderr
    )


def python_step(check: str) -> str:
    """The step Pages in one column, which finds the Python and blueprint.py for the
    steps after it."""
    start = check.index('step "Pages in one column"')
    return check[start : check.index('step "Markdown"', start)]


def pages_step(check: str) -> str:
    """The step Pages in one column and those after it that look at the files of the
    repository: Markdown, Files of the project and Binary files."""
    start = check.index('step "Pages in one column"')
    return check[start : check.index('step "Changelog fragments"', start)]


def binaries_step(check: str) -> str:
    start = check.index('step "Binary files"')
    return check[start : check.index('step "Changelog fragments"', start)]


def fragments_step(check: str) -> str:
    start = check.index('step "Changelog fragments"')
    return check[start : check.index('step "Records of decisions"', start)]


def decisions_step(check: str) -> str:
    start = check.index('step "Records of decisions"')
    return check[start : check.index('step "Accepted advisories"', start)]


def advisories_step(check: str) -> str:
    start = check.index('step "Accepted advisories"')
    return check[start : check.index('\nstep "', start) + 1]


def locks_step(check: str) -> str:
    start = check.index('step "Lock files"')
    return check[start : check.index('step "Lock files match', start)]


def compile_step(check: str) -> str:
    start = check.index('step "Lock files match their sources"')
    return check[start : check.index('step "Explanations of the checks"', start)]


def explanations_step(check: str) -> str:
    start = check.index('step "Explanations of the checks"')
    return check[start : check.index("\nstep ", start + 1) + 1]


def translations_step(check: str) -> str:
    start = check.index('step "Translations"')
    return check[start : check.index('step "Version"', start)]


def test_the_tests_that_lint_the_markdown_wait_for_their_linter() -> None:
    # The step Markdown comes right after the step of the pages, and outside the CI it
    # runs markdownlint-cli2 with npx: without the fixture, two processes of the tests
    # could install it at once. A test that only needs the Python of the pages takes
    # python_step, which stops before the linter: it took most of the time of four tests.
    functions = {
        found.name: ast.unparse(found)
        for path in sorted(Path(__file__).parent.glob("test_*.py"))
        for found in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(found, ast.FunctionDef)
        and found.name.startswith("test_the_checks_")
    }
    linting = {
        name: code
        for name, code in functions.items()
        if "pages_step(check)" in code and "('CI', 'GITHUB_ACTIONS'" in code
    }
    assert list(linting) == ["test_the_checks_fail_on_a_page_with_columns_side_by_side"]
    for name, code in linting.items():
        assert code.startswith("@pytest.mark.usefixtures('markdownlint')\n") or (
            "\n@pytest.mark.usefixtures('markdownlint')\n" in code
        ), name


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_that_its_pages_have_one_column(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # In every kind of project the same, right after the diagrams, without Docker.
    assert check.index('\nstep "Diagrams"\n') < check.index(
        '\nstep "Pages in one column"\n'
    )
    assert pages_step(check) == pages_step(generic) == pages_step(own)
    assert '"$python" "$tool" pages\n' in pages_step(check)
    assert "docker" not in pages_step(check)
    # The pages that a new repository starts with have one column, no cell of their
    # tables holds a paragraph, and no paragraph or item of a list is a wall of text.
    checked = [
        page
        for page in project.rglob("*.md")
        if ".git" not in page.parts and shown(page.relative_to(project))
    ]
    assert project / "README.md" in checked
    assert project / "CONTRIBUTING.md" in checked
    for page in checked:
        assert layouts(page.read_text(encoding="utf-8")) == [], page
        assert long_cells(page.read_text(encoding="utf-8")) == [], page
        assert long_blocks(page.read_text(encoding="utf-8")) == [], page
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "## Pages in one column" in contributing
    assert "`python3 .github/blueprint.py pages --fix`" in contributing
    assert f"one of more than {CELL_WORDS} words is a paragraph" in contributing
    assert f"warns of a cell of a Markdown table with more than {CELL_WORDS}" in (
        contributing
    )


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.usefixtures("markdownlint")
def test_the_checks_fail_on_a_page_with_columns_side_by_side(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    assert BASH
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the step.
    script = set_up_of(check) + pages_step(check)
    (project / "scripts/pages.sh").write_text(script, encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    # The Python of the tests first, without the variables of a run of the CI.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("CI", "GITHUB_ACTIONS")
    }
    environment["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), environment.get("PATH", "")]
    )

    def step() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [BASH, "scripts/pages.sh"],
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    passed = step()
    readme = project / "README.md"
    text = readme.read_text(encoding="utf-8")
    readme.write_text(
        text
        + '\n<table><tr>\n<td width="50%">The card</td>\n'
        + '<td><img src="docs/images/card.png" alt="The card"></td>\n</tr></table>\n',
        encoding="utf-8",
        newline="\n",
    )
    failed = step()
    fix = subprocess.run(
        [sys.executable, ".github/blueprint.py", "pages", "--fix"],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    fixed = step()

    assert passed.returncode == 0, passed.stdout + passed.stderr
    assert "page(s) that GitHub shows have one column." in passed.stdout
    line = text.count("\n") + 2
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert f"\nREADME.md:{line}: a <table> that sets a picture beside" in failed.stdout
    assert (
        "python3 .github/blueprint.py pages --fix puts 1 of them in one column"
        in failed.stdout
    )
    assert fix.returncode == 0, fix.stdout + fix.stderr
    assert readme.read_text(encoding="utf-8").endswith(
        '\nThe card\n\n<img src="docs/images/card.png" alt="The card">\n'
    )
    assert fixed.returncode == 0, fixed.stdout + fixed.stderr


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_take_no_python_without_its_standard_library(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # The dev container of a Nextcloud app has only python3-minimal of Debian until its
    # setup.sh has run: a Python 3.13 that passes the version, but without shutil and
    # tomllib, on which blueprint.py fails (issue 1109). A shutil.py that fails as the
    # missing module does stands in for it, in front of the standard library of every
    # Python of the PATH.
    project = shutil.copytree(projects["nextcloud-app"], tmp_path / "repository")
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    script = set_up_of(check) + python_step(check)
    minimal = tmp_path / "minimal"
    minimal.mkdir()
    (minimal / "shutil.py").write_text(
        "raise ModuleNotFoundError(\"No module named 'shutil'\", name='shutil')\n",
        encoding="utf-8",
    )
    variables = {"PYTHONPATH": minimal.as_posix()}
    path = os.pathsep.join(
        [str(Path(sys.executable).parent), os.environ.get("PATH", "")]
    )

    complete = run_the_steps(project, script, path=path)
    skipped = run_the_steps(project, script, path=path, variables=variables)
    failed = run_the_steps(project, script, path=path, ci=True, variables=variables)

    assert complete.returncode == 0, complete.stdout + complete.stderr
    assert "page(s) that GitHub shows have one column." in complete.stdout
    # Outside the CI the step skips, as it does where no Python is installed, and the
    # later steps that take its Python skip with it.
    assert skipped.returncode == 0, skipped.stdout + skipped.stderr
    assert (
        "Python 3.12 or newer with its standard library is not installed here; the CI"
        " checks the pages.\n"
    ) in skipped.stdout
    assert "ModuleNotFoundError" not in skipped.stdout + skipped.stderr
    # In the CI it fails, since there every Python has its standard library.
    assert failed.returncode == 1
    assert (
        "Checking the pages needs Python 3.12 or newer with its standard library, which"
        " this runner lacks.\n"
    ) in failed.stdout
    assert "ModuleNotFoundError" not in failed.stdout + failed.stderr
    # Each step that takes the Python of this one says the same when it skips.
    for name in (project / "scripts/check.sh", ROOT / "scripts/check.sh"):
        text = name.read_text(encoding="utf-8")
        assert "Python 3.12 or newer is not installed" not in text
        assert "needs Python 3.12 or newer, which" not in text
        assert text.count("-c 'import shutil, sys, tomllib; sys.exit(") == 1


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_every_fragment_of_its_changelog(
    projects: dict[str, Path], kind: str
) -> None:
    check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # Right after the pages, whose Python and blueprint.py it takes, the same in every
    # kind of project and in the blueprint, over the whole folder, without Docker.
    assert check.index('\nstep "Pages in one column"\n') < check.index(
        '\nstep "Changelog fragments"\n'
    )
    assert fragments_step(check) == fragments_step(generic) == fragments_step(own)
    assert '  "$python" "$tool" fragments\n' in fragments_step(check)
    assert "--folder" not in fragments_step(check)
    assert "docker" not in fragments_step(check)
    contributing = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "`bash scripts/check.sh` checks every fragment" in contributing


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_the_numbers_of_its_records_of_decisions(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # After the fragments, with the Python and blueprint.py of the pages, the same in
    # every kind of project and in the blueprint, which the CI never skips.
    assert (
        check.index('\nstep "Pages in one column"\n')
        < check.index('\nstep "Changelog fragments"\n')
        < check.index('\nstep "Records of decisions"\n')
        < check.index('\nstep "Accepted advisories"\n')
    )
    assert decisions_step(check) == decisions_step(generic) == decisions_step(own)
    assert '  "$python" "$tool" decisions\n' in decisions_step(check)
    assert "which this runner lacks" in decisions_step(check)
    # The fix bot fixes the index, and the PR coach explains the rest.
    explained = tomllib.loads(
        (project / ".github/checks.toml").read_text(encoding="utf-8")
    )
    step = explained["step"]["Records of decisions"]
    assert step["autofix"] == ["{blueprint} decisions --fix"]
    assert step["commands"] == ["python3 .github/blueprint.py decisions --fix"]
    assert step["docs"] == "CONTRIBUTING.md#records-of-decisions"
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "\n### Records of decisions\n" in contributing
    assert "`python3 .github/blueprint.py decisions --fix` fixes" in contributing
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "The step *Records of decisions* of `scripts/check.sh` fails" in agents
    index = (project / "docs/decisions/README.md").read_text(encoding="utf-8")
    assert "The step *Records of decisions* of `scripts/check.sh` fails" in index


@pytest.mark.parametrize("kind", KINDS)
def test_a_project_with_translations_checks_them(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    explained = tomllib.loads(
        (project / ".github/checks.toml").read_text(encoding="utf-8")
    )
    # The explanation is there for every kind, as .github/checks.toml is one file.
    step = explained["step"]["Translations"]
    assert step["autofix"] == ["{blueprint} translations --fix"]
    assert step["commands"] == ["python3 .github/blueprint.py translations --fix"]
    assert step["docs"] == (
        "https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/features/checks.md#checks"
    )
    if kind not in TRANSLATED:
        assert 'step "Translations"' not in check
        assert "\n### Translations\n" not in contributing
        return
    # After the explanations, with the Python and blueprint.py of the pages, which the
    # CI never skips.
    assert (
        check.index('\nstep "Explanations of the checks"\n')
        < check.index('\nstep "Translations"\n')
        < check.index('\nstep "Version"\n')
    )
    assert '  "$python" "$tool" translations\n' in translations_step(check)
    assert "which this runner lacks" in translations_step(check)
    assert "\n### Translations\n\nThe texts of the " in contributing
    assert "`python3 .github/blueprint.py translations --fix` fixes" in contributing
    layout = {
        "home-assistant": "`en.json` as the copy of `strings.json`.",
        "nextcloud-app": "each `l10n/<language>.js` from its `.json`.",
        "chrome-extension": "the order of the texts, the stale ones.",
    }
    assert layout[kind] in contributing


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("kind", TRANSLATED)
def test_the_translations_of_a_new_repository_pass_their_check(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    project = shutil.copytree(projects[kind], tmp_path / kind)
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    # Its set-up, the step of the pages, which finds the Python, and the step.
    script = set_up_of(check) + python_step(check) + translations_step(check)

    result = run_the_steps(project, script, ci=True)

    assert result.returncode == 0, result.stdout + result.stderr
    found = {
        "home-assistant": "Each of the 1 catalog(s) of translations has the texts",
        "nextcloud-app": "No catalogs of translations, so nothing to check.",
        "chrome-extension": "Each of the 1 catalog(s) of translations has the texts",
    }
    assert found[kind] in result.stdout
    # A language that lacks a text fails the step, with an annotation at its file.
    broken = {
        "home-assistant": (
            "custom_components/demo/translations/de.json",
            '{"config": {"abort": {}}}\n',
        ),
        "nextcloud-app": (
            "l10n/de.json",
            '{"translations": {"Files": ""}, "pluralForm": "nplurals=2; '
            'plural=(n != 1);"}\n',
        ),
        "chrome-extension": ("extension/_locales/de/messages.json", "{}\n"),
    }
    name, text = broken[kind]
    # The folder of the integration is named after its domain.
    found_files = list(project.glob(name.replace("/demo/", "/*/")))
    target = found_files[0] if found_files else project / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")

    result = run_the_steps(project, script, ci=True)

    assert result.returncode == 1, result.stdout + result.stderr
    relative = target.relative_to(project).as_posix()
    assert f"::error file={relative}" in result.stdout
    assert "title=Translations::" in result.stdout


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("kind", KINDS)
def test_the_records_of_a_new_repository_pass_their_check(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    # On a copy, which git knows, as the step lists the files of git.
    project = shutil.copytree(projects[kind], tmp_path / kind)
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)

    result = subprocess.run(
        [sys.executable, ".github/blueprint.py", "decisions"],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == (
        "Each of the 1 record(s) of docs/decisions/ has a number of its own, and its "
        "index lists each once, in order.\n"
    )


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_fail_on_two_records_of_one_number(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    assert BASH
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    # Its set-up, the step of the pages, which finds the Python, and the step.
    script = set_up_of(check) + python_step(check) + decisions_step(check)
    (project / "scripts/decisions.sh").write_text(
        script, encoding="utf-8", newline="\n"
    )
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    # The Python of the tests first, without the variables of a run of the CI, such
    # as those of the pull request whose CI runs the tests.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("CI", "GITHUB_ACTIONS", "GITHUB_REF", "GITHUB_SHA")
    }
    environment["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), environment.get("PATH", "")]
    )

    def step() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [BASH, "scripts/decisions.sh"],
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    def tool(action: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, ".github/blueprint.py", "decisions", action],
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    decisions = project / "docs/decisions"
    index = decisions / "README.md"
    passed = step()
    # Pull request #312 adds its record 0312 and leaves the index alone.
    (decisions / "0312-the-oldest-release.md").write_text(
        "# The oldest release\n\n- Status: accepted\n", encoding="utf-8"
    )
    added = step()
    # The release writes its row.
    complete = tool("--complete")
    released = index.read_text(encoding="utf-8")
    # A hand puts the rows out of order, and the command fixes them.
    rows = released.splitlines(keepends=True)
    index.write_text("".join([*rows[:-2], rows[-1], rows[-2]]), encoding="utf-8")
    disordered = step()
    fix = tool("--fix")
    fixed = step()
    # Then main, merged into it, brings a record of the same number.
    (decisions / "0312-a-website.md").write_text("# A website\n", encoding="utf-8")
    clash = step()

    assert passed.returncode == 0, passed.stdout + passed.stderr
    assert added.returncode == 0, added.stdout + added.stderr
    assert complete.returncode == 0, complete.stdout + complete.stderr
    assert released.endswith(
        "| [0312](0312-the-oldest-release.md) | The oldest release | accepted |\n"
    )
    assert disordered.returncode == 1, disordered.stdout + disordered.stderr
    assert (
        "docs/decisions: the index lists 0001-record-decisions.md after "
        "0312-the-oldest-release.md\n"
        "python3 .github/blueprint.py decisions --fix fixes what only the index gets"
    ) in disordered.stdout
    assert fix.returncode == 0, fix.stdout + fix.stderr
    assert index.read_text(encoding="utf-8") == released
    assert fixed.returncode == 0, fixed.stdout + fixed.stderr
    assert clash.returncode == 1, clash.stdout + clash.stderr
    assert (
        "docs/decisions: 0312 is the number of 2 records: 0312-a-website.md, "
        "0312-the-oldest-release.md\n"
    ) in clash.stdout
    assert "a new record takes the number of its pull request" in clash.stdout
    # The PR coach explains the step that stopped it.
    assert "Two records of `docs/decisions/` share a number" in clash.stdout


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_that_git_holds_no_binary_that_nobody_can_review(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # After the files of the project, with the Python and blueprint.py of the pages,
    # the same in every kind of project and in the blueprint, which the CI never skips.
    assert (
        check.index('\nstep "Files of the project"\n')
        < check.index('\nstep "Binary files"\n')
        < check.index('\nstep "Changelog fragments"\n')
    )
    assert binaries_step(check) == binaries_step(generic) == binaries_step(own)
    assert '  "$python" "$tool" binaries\n' in binaries_step(check)
    assert "which this runner lacks" in binaries_step(check)
    # What OSPS-QA-05.01 and 05.02 of .bestpractices.json point to.
    security = (project / "SECURITY.md").read_text(encoding="utf-8")
    assert "The step *Binary files* of `scripts/check.sh` fails" in security
    explained = tomllib.loads(
        (project / ".github/checks.toml").read_text(encoding="utf-8")
    )
    assert "OSPS-QA-05.02" in explained["step"]["Binary files"]["why"]


@pytest.mark.parametrize("kind", KINDS)
def test_the_bytecode_of_the_tools_is_no_binary_file_of_git(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    # Every repository runs the Python of .github/, also one of Node, whose bytecode the
    # step Binary files named in the CI before .gitignore left it out in every kind.
    project = shutil.copytree(projects[kind], tmp_path / kind)
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    for cache in (".github/__pycache__", ".github/blueprint/__pycache__"):
        (project / cache).mkdir(parents=True, exist_ok=True)
        (project / cache / "cli.cpython-314.pyc").write_bytes(b"\xcb\r\r\n\0\0")
    (project / "data.bin").write_bytes(b"data\0more")

    assert binaries(project) == [Binary("data.bin", UNREVIEWABLE)]


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_documents_its_dependencies_secrets_access_and_reviews(
    projects: dict[str, Path], kind: str
) -> None:
    # What OSPS-DO-06.01, OSPS-BR-07.02, OSPS-AC-02.01, OSPS-GV-04.01 and the code
    # review standards and small tasks of the gold level stand on, in every kind.
    project = projects[kind]
    security = (project / "SECURITY.md").read_text(encoding="utf-8")
    governance = (project / "GOVERNANCE.md").read_text(encoding="utf-8")
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for part in ("**Selecting.**", "**Obtaining.**", "**Tracking.**"):
        assert part in security.split("## Dependencies", 1)[1], part
    secrets = security.split("## Secrets and credentials", 1)[1].split("\n## ", 1)[0]
    for part in ("**Storing.**", "**Accessing.**", "**Rotating.**", "never in Git"):
        assert part in secrets, part
    assert "the token of Claude for the issue assistant" in secrets
    access = governance.split("## Maintainers and access", 1)[1].split("\n## ", 1)[0]
    assert "until a maintainer invites them by hand" in access
    assert "Before a person gets escalated permissions" in access
    reviews = governance.split("## Reviews", 1)[1].split("\n## ", 1)[0]
    for part in (
        "How a pull request is reviewed",
        "What the review checks",
        "What is acceptable",
    ):
        assert part in reviews, part
    assert "https://github.com/Dennis-Otto/demo-project/contribute" in contributing


def test_a_project_without_the_ai_names_no_token_of_claude_among_its_secrets(
    tmp_path: Path,
) -> None:
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="A demo.",
        project_type="generic",
        issue_assistant_ai=False,
    )
    security = (project / "SECURITY.md").read_text(encoding="utf-8")

    assert "## Secrets and credentials" in security
    assert "token of Claude" not in security


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_the_rules_of_what_osv_scanner_accepts(
    projects: dict[str, Path], kind: str
) -> None:
    check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # After the fragments, with their Python and blueprint.py, the same in every kind
    # of project and in the blueprint.
    assert check.index('\nstep "Changelog fragments"\n') < check.index(
        '\nstep "Accepted advisories"\n'
    )
    assert advisories_step(check) == advisories_step(generic) == advisories_step(own)
    assert '  "$python" "$tool" advisories\n' in advisories_step(check)
    assert "--fix" not in advisories_step(check).split("\nif ", 1)[1]


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_fail_on_rules_that_osv_scanner_toml_does_not_have(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    assert BASH
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    script = set_up_of(check) + python_step(check) + advisories_step(check)
    (project / "scripts/advisories.sh").write_text(
        script, encoding="utf-8", newline="\n"
    )
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("CI", "GITHUB_ACTIONS")
    }
    environment["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), environment.get("PATH", "")]
    )

    def step() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [BASH, "scripts/advisories.sh"],
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    fine = step()
    # A version accepted with every advisory, without its rule of Renovate.
    (project / "osv-scanner.toml").write_text(
        textwrap.dedent("""\
            [[PackageOverrides]]
            name = "pillow"
            version = "12.3.0"
            ecosystem = "PyPI"
            vulnerability.ignore = true
            effectiveUntil = 2099-12-31
            reason = "Home Assistant pins Pillow 12.3.0 for the tests."
            """),
        encoding="utf-8",
    )
    failed = step()

    assert fine.returncode == 0, fine.stdout + fine.stderr
    assert "\n== Accepted advisories\n" in fine.stdout
    assert "No osv-scanner.toml accepts a version with every advisory" in fine.stdout
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert ".github/renovate-accepted.json5 differs from the versions" in failed.stdout
    # The PR coach explains the step, with its fix.
    assert "python3 .github/blueprint.py advisories --fix" in failed.stdout


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_checks_that_renovate_reads_its_lock_files(
    projects: dict[str, Path], kind: str
) -> None:
    check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")

    # After the accepted advisories, with their Python and blueprint.py, the same in
    # every kind of project and in the blueprint: a repository has lock files of its
    # own, which the tests of the blueprint never see.
    assert check.index('\nstep "Accepted advisories"\n') < check.index(
        '\nstep "Lock files"\n'
    )
    assert locks_step(check) == locks_step(generic) == locks_step(own)
    assert '  "$python" "$tool" locks\n' in locks_step(check)
    assert "--fix" not in locks_step(check).split("\nif ", 1)[1]
    # After them, the compile of each lock file, with uv in the CI of the kind: for a
    # lock file alone where the kind has no other use for it.
    assert compile_step(check) == compile_step(generic) == compile_step(own)
    assert '  "$python" "$tool" locks --compile\n' in compile_step(check)
    assert "--fix" not in compile_step(check).split("\nif ", 1)[1]
    workflow = load_yaml(
        (projects[kind] / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["check"]["steps"]
    uv = next(
        step
        for step in steps
        if str(step.get("uses")).startswith("astral-sh/setup-uv@")
    )
    assert steps.index(uv) < [step.get("run") for step in steps].index(
        "bash scripts/check.sh"
    )
    if not any("--require-hashes" in str(step.get("run")) for step in steps):
        assert uv["if"] == "hashFiles('**/requirements*.txt') != ''"
    assert (projects[kind] / ".github/blueprint/locks.py").read_bytes() == (
        ROOT / "blueprint/locks.py"
    ).read_bytes()


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_fail_on_a_lock_file_that_renovate_skips(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    assert BASH
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    script = set_up_of(check) + python_step(check) + locks_step(check)
    (project / "scripts/locks.sh").write_text(script, encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("CI", "GITHUB_ACTIONS")
    }
    environment["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), environment.get("PATH", "")]
    )

    def step() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [BASH, "scripts/locks.sh"],
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    fine = step()
    # The lock file of the tests of a website, which Renovate skipped in every run
    # with no more than a warning (repo-blueprint#384).
    (project / "requirements-test.in").write_text("pytest\n", encoding="utf-8")
    (project / "requirements-test.txt").write_text(
        "# This file was autogenerated by uv via the following command:\n"
        "#    uv pip compile --generate-hashes --python-version 3.12"
        " --output-file=requirements-test.txt requirements-test.in\n"
        "pytest==9.0.3\n",
        encoding="utf-8",
    )
    failed = step()

    assert fine.returncode == 0, fine.stdout + fine.stderr
    assert "\n== Lock files\n" in fine.stdout
    assert "No file here is a lock file of pip-compile" in fine.stdout
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert (
        "requirements-test.txt: Renovate skips it, for --python-version without = "
        "before its value"
    ) in failed.stdout
    # The PR coach explains the step, with its fix.
    assert "python3 .github/blueprint.py locks --fix" in failed.stdout


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_checks_fail_on_a_fragment_that_the_release_cannot_take_in(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    assert BASH
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    # Its set-up, the step of the pages, which finds the Python, and the step.
    script = set_up_of(check) + python_step(check) + fragments_step(check)
    (project / "scripts/fragments.sh").write_text(
        script, encoding="utf-8", newline="\n"
    )
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    # The Python of the tests first, without the variables of a run of the CI.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("CI", "GITHUB_ACTIONS")
    }
    environment["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), environment.get("PATH", "")]
    )

    def step() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [BASH, "scripts/fragments.sh"],
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    # A new repository has the folder, without a fragment.
    empty = step()
    folder = project / "changelog.d"
    (folder / "dark-mode.md").write_text(FEATURE_FRAGMENT, encoding="utf-8")
    fine = step()
    # A fragment that waits on main for the release, such as one that a pull request
    # wrote before the rules got stricter, fails here, before the release does.
    (folder / "typo.md").write_text("### Fixes\n\n- A fix.\n", encoding="utf-8")
    failed = step()

    assert empty.returncode == 0, empty.stdout + empty.stderr
    assert "\n== Changelog fragments\n" in empty.stdout
    assert "The 0 fragment(s) in changelog.d/ are fine." in empty.stdout
    assert fine.returncode == 0, fine.stdout + fine.stderr
    assert "The 1 fragment(s) in changelog.d/ are fine." in fine.stdout
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert (
        "\nchangelog.d/typo.md: `### Fixes` is no kind of change of the changelog. "
        "Did you mean `### Fixed`?" in failed.stdout
    )


def step_of_the_tests(check: str) -> str:
    start = check.index('step "Tests, with every line and branch covered"')
    return check[start : check.index("\nstep ", start) + 1]


@pytest.mark.parametrize(
    ("actions", "system", "free", "own", "folder"),
    [
        pytest.param("true", "Linux", "8283128", "", "/dev/shm", id="a runner"),
        pytest.param("true", "Linux", "4194304", "", "/dev/shm", id="just enough"),
        pytest.param("true", "Linux", "65536", "", "none", id="a job in a container"),
        pytest.param("true", "Linux", "", "", "none", id="no such folder"),
        pytest.param("true", "MINGW64_NT-10.0", "8283128", "", "none", id="on Windows"),
        pytest.param("", "Linux", "8283128", "", "none", id="a contributor"),
        pytest.param("true", "Linux", "8283128", "big", "big", id="its own folder"),
    ],
)
def test_the_tests_keep_their_temporary_folders_in_memory_on_a_linux_runner(
    projects: dict[str, Path],
    tmp_path: Path,
    actions: str,
    system: str,
    free: str,
    own: str,
    folder: str,
) -> None:
    assert BASH
    project = shutil.copytree(projects["python-package"], tmp_path / "repository")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    (project / "scripts/tests.sh").write_text(
        set_up_of(check) + step_of_the_tests(check),
        encoding="utf-8",
        newline="\n",
    )
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    seen = tmp_path / "seen"
    later = tmp_path / "later"
    for name, script in {
        "python": f'printf %s "${{TMPDIR:-none}}" > "{seen.as_posix()}"',
        "coverage": f'printf %s "${{TMPDIR:-none}}" > "{later.as_posix()}"',
        "uname": f"echo {system}",
        "df": f"echo Avail; echo {free}" if free else "exit 1",
    }.items():
        stub = stubs / name
        stub.write_text(
            f"#!/usr/bin/env bash\n{script}\n", encoding="utf-8", newline="\n"
        )
        stub.chmod(0o755)
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in {"TMPDIR", "GITHUB_ACTIONS"}
    }
    environment.update(STUBS=stubs.as_posix(), GITHUB_ACTIONS=actions)
    if own:
        (tmp_path / own).mkdir()
        environment["TMPDIR"] = (tmp_path / own).as_posix()

    done = subprocess.run(
        in_bash("scripts/tests.sh"),
        cwd=project,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert done.returncode == 0, done.stderr
    # Git Bash writes the path of its own folder in its own way.
    found = seen.read_text(encoding="utf-8")
    assert (Path(found).name if own else found) == folder
    # What runs after the tests stays on the disk, or in the folder of the project.
    after = later.read_text(encoding="utf-8")
    assert (Path(after).name if own else after) == (own or "none")


@pytest.mark.parametrize("plugins", [True, False])
def test_the_tests_of_a_python_project_run_on_every_core(
    projects: dict[str, Path], tmp_path: Path, plugins: bool
) -> None:
    assert BASH
    project = shutil.copytree(projects["python-package"], tmp_path / "repository")
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the step.
    (project / "scripts/tests.sh").write_text(
        set_up_of(check) + step_of_the_tests(check),
        encoding="utf-8",
        newline="\n",
    )
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    if not plugins:
        # The Python of a project made before the blueprint brought pytest-xdist and
        # pytest-cov, whose lock file is its own and lacks them.
        stub = stubs / "python"
        stub.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8", newline="\n")
        stub.chmod(0o755)
    # A computer whose one physical core runs two threads. psutil, which the tools of
    # Home Assistant install, counts the physical core there: -n auto would start one
    # process, as it started two on the four logical cores of a runner of GitHub.
    computer = tmp_path / "computer"
    computer.mkdir()
    (computer / "psutil.py").write_text(
        "def cpu_count(logical=True):\n    return 2 if logical else 1\n",
        encoding="utf-8",
    )
    # From pytest-xdist 3.9 on, -n logical counts the cores that the process may use
    # with os.process_cpu_count of Python 3.13 and later, and asks psutil only where
    # Python lacks it, as pytest-xdist 3.8 always asks it; -n auto asks psutil either
    # way. Python imports sitecustomize from PYTHONPATH as it starts, before pytest.
    (computer / "sitecustomize.py").write_text(
        "import os\n\nos.process_cpu_count = lambda: 2\n", encoding="utf-8"
    )
    # The tools of the tests first, none of the variables of the pytest that runs this
    # test, and no PYTHON_CPU_COUNT, which pytest-xdist 3.9 takes for the cores.
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PYTEST_", "COV_CORE_", "COVERAGE_"))
        and name != "PYTHON_CPU_COUNT"
    }
    environment["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), environment.get("PATH", "")]
    )
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(computer), environment.get("PYTHONPATH")])
    )
    environment["STUBS"] = stubs.as_posix()

    def step() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            in_bash("scripts/tests.sh"),
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    passed = step()
    # A function that no test calls.
    module = project / "src/demo_project/__init__.py"
    with module.open("a", encoding="utf-8", newline="\n") as code:
        code.write("\n\ndef untested() -> int:\n    return 1\n")
    # The number of processes that a maintainer sets.
    environment["PYTEST_XDIST_AUTO_NUM_WORKERS"] = "3"
    failed = step()

    assert passed.returncode == 0, passed.stdout + passed.stderr
    # A process for each logical core.
    assert ("created: 2/2 workers" in passed.stdout) is plugins, passed.stdout
    assert re.search(r"^TOTAL .* 100%$", passed.stdout, re.M), passed.stdout
    # The data that the CI shows in the summary of the check.
    assert (project / ".coverage").is_file()
    # [tool.coverage] of pyproject.toml applies either way: fail_under fails the
    # step, and the report names the line that no test runs.
    assert failed.returncode != 0
    assert ("created: 3/3 workers" in failed.stdout) is plugins, failed.stdout
    assert re.search(
        r"^src[\\/]demo_project[\\/]__init__\.py .* \d+$", failed.stdout, re.M
    ), failed.stdout
    assert "Coverage failure: total of" in failed.stdout + failed.stderr


@pytest.mark.parametrize("kind", ["home-assistant", "github-action", "python-package"])
def test_every_python_project_can_run_its_tests_on_every_core(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    tools = (
        "requirements-test.txt" if kind == "home-assistant" else "requirements-dev.txt"
    )
    lock = (project / tools).read_text(encoding="utf-8")
    settings = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    pytest_settings = settings["tool"]["pytest"]["ini_options"]

    # pytest-xdist runs the tests on every core, pytest-cov measures each process,
    # and pytest-timeout fails a test that hangs.
    for plugin in ("pytest-xdist", "pytest-cov", "pytest-timeout"):
        assert re.search(rf"^{plugin}==\S+ \\$", lock, re.M), (kind, plugin)
    assert pytest_settings["timeout"] == 30
    # -n stays out of the settings, because mutmut runs pytest within its own process.
    assert not any(option.startswith("-n") for option in pytest_settings["addopts"])
    # A process for each logical core, at most eight unless a maintainer sets more.
    assert (
        'python -m pytest -n logical --maxprocesses="${PYTEST_XDIST_AUTO_NUM_WORKERS:-8}"'
        ' \\\n    ${junit[@]+"${junit[@]}"} --cov --cov-report= --cov-fail-under=0'
        " || status=$?\n"
    ) in (project / "scripts/check.sh").read_text(encoding="utf-8")


@pytest.mark.skipif(
    os.name == "nt" or BASH is None, reason="Windows has no executable files"
)
@pytest.mark.parametrize("file_mode", ["false", "true"])
def test_the_dev_container_makes_the_hook_executable_where_git_ignores_modes(
    projects: dict[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    file_mode: str,
) -> None:
    assert BASH
    repository = tmp_path / "repository"
    (repository / ".devcontainer").mkdir(parents=True)
    (repository / ".githooks").mkdir()
    shutil.copy(
        projects["generic"] / ".devcontainer/setup.sh",
        repository / ".devcontainer/setup.sh",
    )
    hook = repository / ".githooks/pre-push"
    hook.write_text("#!/bin/sh\n", encoding="utf-8", newline="\n")
    # On disk, the hook of a repository whose hook Git has as a plain file.
    hook.chmod(0o644)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", *IDENTITY, *arguments],
            cwd=repository,
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout

    git("init", "--quiet")
    git("config", "core.fileMode", file_mode)
    git("add", "--all")
    git("commit", "--quiet", "--message", "chore: start")
    # Without mkdocs.yml, the set-up installs ShellCheck alone.
    setup, _ = set_up_the_dev_container(repository, tmp_path)

    assert setup.returncode == 0, setup.stdout + setup.stderr
    assert git("config", "core.hooksPath") == ".githooks\n"
    # Executable where Git ignores the modes; elsewhere the mode in Git applies, so
    # that the set-up changes nothing that Git would see.
    assert bool(hook.stat().st_mode & 0o111) == (file_mode == "false")
    assert git("status", "--porcelain") == ""


# The stubs of the commands with which the set-up of a dev container installs: each
# writes the command that it got into $CALLS, a line for each. sudo runs nothing, its
# install only finds the file that it would copy, and the venv of python and python3
# has a pip that installs nothing but leaves a command of ShellCheck beside itself.
DEV_CONTAINER_STUBS = {
    "sudo": """\
printf 'sudo %s\\n' "$*" >> "$CALLS"
if [[ "$1" == install ]]; then
  [[ -f "${@: -2:1}" ]]
fi
""",
    "python": """\
printf '%s %s\\n' "${0##*/}" "$*" >> "$CALLS"
if [[ "$1 $2" == "-m venv" ]]; then
  mkdir -p "$3/bin"
  cp "$STUBS/pip-of-a-venv" "$3/bin/pip"
fi
""",
    "pip-of-a-venv": """\
printf 'pip %s\\n' "$*" >> "$CALLS"
touch "${0%/*}/shellcheck"
""",
}


def set_up_the_dev_container(
    repository: Path, tmp_path: Path, others: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Runs .devcontainer/setup.sh in the repository with the stubs of the commands
    that install, or these others in their place, and its temporary folders in
    tmp_path/tmp, which it must leave empty. It gives back the commands that the
    stubs got, with the temporary folder as $TMPDIR/venv."""
    assert BASH
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, script in {
        **DEV_CONTAINER_STUBS,
        "python3": DEV_CONTAINER_STUBS["python"],
        **(others or {}),
    }.items():
        (stubs / name).write_text(
            f"#!/usr/bin/env bash\n{script}", encoding="utf-8", newline="\n"
        )
        (stubs / name).chmod(0o755)
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    calls = tmp_path / "calls.txt"
    calls.touch()
    setup = subprocess.run(
        in_bash(".devcontainer/setup.sh"),
        cwd=repository,
        env={
            **os.environ,
            "STUBS": stubs.as_posix(),
            "CALLS": calls.as_posix(),
            "TMPDIR": temporary.as_posix(),
        },
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert not list(temporary.iterdir())
    # mktemp names a folder tmp.XXXXXXXXXX in $TMPDIR, which Git Bash writes as a
    # path of its own.
    ran = calls.read_text(encoding="utf-8")
    return setup, re.sub(r"\S*/tmp/tmp\.\w+", "$TMPDIR/venv", ran).splitlines()


@pytest.mark.usefixtures("isolated_git")
@pytest.mark.skipif(BASH is None, reason="the set-up runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("kind", ["generic", "python-package"])
def test_the_dev_container_installs_shellcheck_pinned_with_its_hashes(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    # No image of a dev container has ShellCheck, which the step Shell scripts of
    # scripts/check.sh then skips there. The set-up installs it from the lock file of
    # the dev container, in a venv of its own, outside the checkout, whose pins never
    # meet those of the project, and puts only its binary on the PATH.
    project = projects[kind]
    repository = tmp_path / "repository"
    for name in (".devcontainer/setup.sh", ".gitignore", ".githooks/pre-push"):
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(project / name, repository / name)
    for command in (
        ["init", "--quiet"],
        ["add", "--all"],
        ["commit", "--quiet", "--message", "chore: start"],
    ):
        subprocess.run(["git", *IDENTITY, *command], cwd=repository, check=True)

    setup, calls = set_up_the_dev_container(repository, tmp_path)

    assert setup.returncode == 0, setup.stdout + setup.stderr
    project_tools = {
        # The image of a Python project has Python, and the tools of the project go
        # into .venv first.
        "python-package": [
            "python -m venv .venv",
            "pip install --require-hashes -r requirements-dev.txt",
        ],
        # The other images get Python's venv first.
        "generic": [
            "sudo apt-get update",
            "sudo DEBIAN_FRONTEND=noninteractive apt-get install --yes"
            " --no-install-recommends python3-venv",
        ],
    }
    assert calls == [
        *project_tools[kind],
        "python3 -m venv $TMPDIR/venv",
        "pip install --require-hashes -r .devcontainer/shellcheck-requirements.txt",
        "sudo install -m 0755 $TMPDIR/venv/bin/shellcheck /usr/local/bin/shellcheck",
    ]
    # Nothing of it stays in the checkout.
    status = subprocess.run(
        ["git", "status", "--porcelain", "--ignored"],
        cwd=repository,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert status == ("!! .venv/\n" if kind == "python-package" else "")


@pytest.mark.usefixtures("isolated_git")
@pytest.mark.skipif(BASH is None, reason="the set-up runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("fails", [False, True])
def test_the_dev_container_of_a_nextcloud_app_builds_intl_last(
    projects: dict[str, Path], tmp_path: Path, fails: bool
) -> None:
    # The PHP of the CI has the extension intl, which the image of the dev container
    # lacks: without it, Psalm doesn't know classes such as IntlChar and finds there
    # what the CI doesn't. It is built last, so that the hook, ShellCheck and the tools
    # of the website are ready even when it fails to build.
    project = projects["nextcloud-app"]
    repository = tmp_path / "repository"
    for name in (".devcontainer/setup.sh", ".gitignore", ".githooks/pre-push"):
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(project / name, repository / name)
    (repository / "mkdocs.yml").write_text("site_name: Demo\n", encoding="utf-8")
    for command in (
        ["init", "--quiet"],
        ["add", "--all"],
        ["commit", "--quiet", "--message", "chore: start"],
    ):
        subprocess.run(["git", *IDENTITY, *command], cwd=repository, check=True)
    sudo = DEV_CONTAINER_STUBS["sudo"]
    if fails:
        # After the line that records the call, so that the check of the source of
        # sudo install still decides the status of every other call.
        record, rest = sudo.split("\n", 1)
        sudo = f'{record}\n[[ "$1" != docker-php-ext-install ]] || exit 1\n{rest}'

    setup, calls = set_up_the_dev_container(
        repository,
        tmp_path,
        {"composer": 'printf \'composer %s\\n\' "$*" >> "$CALLS"\n', "sudo": sudo},
    )

    assert calls == [
        "composer install",
        "sudo apt-get update",
        "sudo DEBIAN_FRONTEND=noninteractive apt-get install --yes"
        " --no-install-recommends python3-venv",
        "python3 -m venv $TMPDIR/venv",
        "pip install --require-hashes -r .devcontainer/shellcheck-requirements.txt",
        "sudo install -m 0755 $TMPDIR/venv/bin/shellcheck /usr/local/bin/shellcheck",
        "python3 -m venv .venv-docs",
        "pip install --require-hashes -r .github/docs-requirements.txt",
        "sudo DEBIAN_FRONTEND=noninteractive apt-get install --yes"
        " --no-install-recommends libicu-dev",
        "sudo docker-php-ext-install intl",
    ]
    hooks = subprocess.run(
        ["git", "config", "core.hooksPath"],
        cwd=repository,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert hooks == ".githooks\n"
    ready = "Ready: bash scripts/check.sh runs the checks of the CI.\n"
    if fails:
        assert setup.returncode == 1
        assert ready not in setup.stdout
    else:
        assert setup.returncode == 0, setup.stdout + setup.stderr
        assert setup.stdout.endswith(ready)


@pytest.mark.parametrize("kind", KINDS)
def test_only_the_dev_container_of_a_nextcloud_app_builds_a_php_extension(
    projects: dict[str, Path], kind: str
) -> None:
    setup = (projects[kind] / ".devcontainer/setup.sh").read_text(encoding="utf-8")

    php = kind == "nextcloud-app"
    assert ("docker-php-ext-install" in setup) == php
    assert ("libicu-dev" in setup) == php
    if php:
        assert setup.endswith(
            "\nsudo DEBIAN_FRONTEND=noninteractive apt-get install --yes"
            " --no-install-recommends libicu-dev\n"
            "sudo docker-php-ext-install intl\n"
            'echo "Ready: bash scripts/check.sh runs the checks of the CI."\n'
        )
        # After the tools of the website and before Ready, the last of the set-up.
        assert (
            setup.index(".venv-docs/bin/pip install")
            < setup.index("libicu-dev")
            < setup.index("docker-php-ext-install intl")
            < setup.index('echo "Ready')
        )


# A grep behind a pipe that may end before it has read everything: with -q, -m or -L.
ENDS_EARLY = re.compile(
    r"(?<!\|)\|\s*(?:\\\n\s*)?grep\s(?:[^|\n]*\s)?"
    r"(?:-[A-Za-z]*[qmL]|--quiet|--silent|--max-count|--files-without-match)"
)


def shell_of(project: Path) -> dict[str, str]:
    """Each script of a project and each command of its workflows and of its action, by
    where it is."""
    found = {
        path: (project / path).read_text(encoding="utf-8")
        for path in project_files(project)
        if path.endswith(".sh") or path.startswith(".githooks/")
    }
    for path in (*project.glob(".github/workflows/*.yml"), *project.glob("action.yml")):
        data = load_yaml(path.read_text(encoding="utf-8"))
        jobs = data["jobs"] if "jobs" in data else {"action": data["runs"]}
        for name, job in jobs.items():
            for number, step in enumerate(job.get("steps", [])):
                where = f"{path.name}, {name}, {step.get('name', number)}"
                found[where] = step.get("run", "")
    return found


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_no_script_and_no_step_pipes_into_a_grep_that_ends_early(
    projects: dict[str, Path], kind: str
) -> None:
    # With pipefail, such a pipe can fail although grep finds the text: grep ends at
    # once, and what still writes to it fails (SC2337 of ShellCheck 0.12). GitHub runs a
    # step without a shell of its own without pipefail, but actionlint checks it as if
    # it had one, and a line moves from one step to another.
    shell = shell_of(ROOT if kind == "blueprint" else projects[kind])
    assert {"scripts/check.sh", ".githooks/pre-push"} <= shell.keys()
    assert [where for where, text in shell.items() if ENDS_EARLY.search(text)] == []


@pytest.mark.parametrize(
    ("command", "early"),
    [
        ("occ status | grep -q installed", True),
        ("git show HEAD |\n  grep --fixed-strings --quiet text", True),
        ("git show HEAD | \\\n  grep -F -m 1 text", True),
        ("cat a b | grep -vqE '^x'", True),
        ('grep -q installed <<<"$(occ status)"', False),
        ("test -f a || grep -q text a", False),
        ("occ status | grep -c installed", False),
    ],
)
def test_the_search_for_such_a_pipe_knows_each_way_to_write_it(
    command: str, early: bool
) -> None:
    assert bool(ENDS_EARLY.search(command)) == early


def test_the_lock_file_of_the_dev_container_pins_shellcheck_alone() -> None:
    # shellcheck-py has no dependencies, and Renovate keeps the lock file current.
    wanted = (ROOT / "stacks/devcontainer/requirements.in").read_text(encoding="utf-8")
    (wants,) = [line for line in wanted.splitlines() if not line.startswith("#")]
    assert re.fullmatch(r"shellcheck-py==[\d.]+", wants)
    lock = (ROOT / "stacks/devcontainer/requirements.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^(\S+)==\S+ \\$", lock, re.MULTILINE)
    assert pins == ["shellcheck-py"]
    assert re.search(
        r"^shellcheck-py==\S+ \\\n(?:    --hash=sha256:[0-9a-f]{64} \\\n)+"
        r"    --hash=sha256:[0-9a-f]{64}\n",
        lock,
        re.MULTILINE,
    )


def test_the_shellcheck_of_the_dev_container_is_that_of_the_blueprint() -> None:
    # The dev container of every repository runs the ShellCheck that the blueprint's
    # own checks run; Renovate moves both in one pull request. The sources name the
    # version, or a refresh of one lock file would move it there alone.
    versions = {
        name: re.findall(
            r"^shellcheck-py==(\S+) \\$",
            (ROOT / name).read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        for name in ("requirements-dev.txt", "stacks/devcontainer/requirements.txt")
    }
    assert len(set(map(tuple, versions.values()))) == 1
    assert len(versions["requirements-dev.txt"]) == 1
    for name in versions:
        source = (ROOT / name).with_suffix(".in").read_text(encoding="utf-8")
        assert (
            re.findall(r"^shellcheck-py==(\S+)$", source, re.MULTILINE)
            == (versions[name])
        )
    rules = renovate_rules(
        (ROOT / ".github/renovate.json5").read_text(encoding="utf-8")
    )["packageRules"]
    grouped = [rule for rule in rules if rule.get("groupName") == "ShellCheck"]
    assert grouped == [
        {
            "matchPackageNames": ["shellcheck-py"],
            "semanticCommitType": "fix",
            "groupName": "ShellCheck",
        }
    ]
    # After every rule of the files that hold it, so that none of them takes it into
    # a group of its own.
    assert rules.index(grouped[0]) == len(rules) - 2
