"""Tests of the mutation tests: the plan of the parts, the results of each part, the
kinds of survivors, the report of the run and the issue of a score that dropped."""

from __future__ import annotations

import ast
import fnmatch
import importlib.metadata
import json
import re
import subprocess
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import workflow_steps

from blueprint import cli, mutation
from blueprint.github import Api
from blueprint.mutation import (
    EVERY_FILE,
    LOGIC,
    MOST_FAILING,
    MOST_KEPT,
    NOTHING_MATCHES,
    TEXT,
    TITLE,
    VALUE,
    Module,
    Report,
    Unit,
    baseline_of,
    classify,
    collect,
    comparison,
    configuration,
    configure,
    default_paths,
    diff_of,
    dropped,
    estimate,
    failing_tests,
    function_of,
    issue_body,
    keep_issue,
    kind_of,
    last_words,
    module_name,
    modules,
    no_mutant_ran,
    no_mutant_ran_error,
    php_files,
    php_sources,
    plan,
    read_parts,
    read_previous,
    read_stats,
    sampled,
    sampled_files,
    split,
    stats_summary,
    stopped,
    summary,
    survivors_text,
    traceback_tests,
)

REPO = "Dennis-Otto/demo"
RUN = "https://github.com/Dennis-Otto/demo/actions/runs/2"
BEFORE = "https://github.com/Dennis-Otto/demo/actions/runs/1"
NOW = datetime(2026, 10, 24, 3, 0, tzinfo=UTC)


def files(root: Path, entries: dict[str, str]) -> Path:
    for name, text in entries.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


# ---------------------------------------------------------------- the plan


@pytest.mark.parametrize(
    ("entries", "kind"),
    [
        ({"appinfo/info.xml": "<info/>", ".python-version": "3.12\n"}, "php"),
        (
            {".python-version": "3.12\n", ".github/mutation-requirements.txt": ""},
            "python",
        ),
        (
            {".python-version": "3.12\n", "stacks/mutation/requirements.txt": ""},
            "python",
        ),
        # A Python project without the pinned mutmut, such as one of Node.
        ({".python-version": "3.12\n"}, ""),
        ({".github/mutation-requirements.txt": ""}, ""),
    ],
)
def test_the_tool_follows_the_kind_of_project(
    tmp_path: Path, entries: dict[str, str], kind: str
) -> None:
    assert kind_of(files(tmp_path, entries)) == kind


@pytest.mark.parametrize(
    ("names", "paths"),
    [
        (
            [
                "blueprint/__init__.py",
                "blueprint.py",
                "conftest.py",
                "tests/__init__.py",
            ],
            ["blueprint", "blueprint.py"],
        ),
        (["src/demo/__init__.py", "demo.py"], ["src"]),
        (["custom_components/demo/__init__.py", "src/x.py"], ["custom_components"]),
    ],
)
def test_without_a_configuration_the_plan_mutates_what_the_workflow_does(
    tmp_path: Path, names: list[str], paths: list[str]
) -> None:
    # tests/test_template/ runs the step of the workflow on the same folders.
    assert default_paths(files(tmp_path, dict.fromkeys(names, ""))) == paths


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        (
            {
                "pyproject.toml": '[tool.mutmut]\nsource_paths = ["lib"]\n'
                'only_mutate = ["lib/a.py"]\ndo_not_mutate = "lib/b.py"\n',
                "setup.cfg": "[mutmut]\nsource_paths=other\n",
            },
            (["lib"], ["lib/a.py"], ["lib/b.py"]),
        ),
        (
            {"pyproject.toml": '[tool.mutmut]\npaths_to_mutate = "lib"\n'},
            (["lib"], [], []),
        ),
        # mutmut reads setup.cfg only without a table of its own in pyproject.toml.
        (
            {
                "pyproject.toml": "[tool.ruff]\n",
                "setup.cfg": "[mutmut]\nsource_paths=\n    a\n    b.py\n"
                "do_not_mutate=a/c.py\n",
            },
            (["a", "b.py"], [], ["a/c.py"]),
        ),
        ({"setup.cfg": "[mutmut]\npaths_to_mutate=lib\n"}, (["lib"], [], [])),
        ({"setup.cfg": "[flake8]\nmax-line-length=99\n"}, None),
        ({}, None),
    ],
)
def test_the_configuration_of_the_project_wins(
    tmp_path: Path,
    entries: dict[str, str],
    expected: tuple[list[str], list[str], list[str]] | None,
) -> None:
    assert configuration(files(tmp_path, entries)) == expected


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("blueprint/cli.py", "blueprint.cli"),
        ("blueprint.py", "blueprint"),
        ("src/demo/__init__.py", "demo"),
        ("custom_components/demo/sensor.py", "custom_components.demo.sensor"),
    ],
)
def test_the_name_of_a_module_is_that_of_its_mutants(path: str, name: str) -> None:
    assert module_name(path) == name


SOURCE = '''"""The module."""
import functools

LIMIT = 3


def add(a: int, b: int = 1) -> int:
    """Adds."""
    total = a + b
    return total


class Run:
    def of(self, x):
        return x.lower() if x else "A"

    @staticmethod
    def static(x):
        return not x

    @property
    def skipped(self):
        return 1 + 2


@functools.cache
def cached():
    return 1


def every(items, flag):
    count: int = 0
    seen: set[str]
    for item in items:
        if item is None or item in ("a", "B") and flag:
            continue
        if item < 0 <= count:
            break
        count += 1
        key = lambda value: value
        print(f"{item + 1}", b"raw", None, 2.5, True, key, sep="")
    match flag:
        case 1:
            pass
        case _:
            pass
    match count:
        case _:
            pass
    return r"""raw""", count
'''


def test_the_estimate_counts_what_mutmut_changes() -> None:
    assert estimate(SOURCE) == {
        # The assignment, the operator and the default; no type, no docstring.
        "x_add": 3,
        # Two of the condition, the swap of lower and three changes of "A" but one
        # that leaves it as it is.
        "xǁRunǁof": 5,
        "xǁRunǁstatic": 1,
        # The function with a decorator, cached and skipped, runs as the module
        # loads and keeps its code; so does the code outside of a function.
        "x_every": 43,
    }


def test_code_that_doesnt_parse_has_no_estimate() -> None:
    assert estimate("def broken(:\n") is None


# mutmut writes a whole copy of a function for each of its mutants, and Python compiles
# every copy when a test imports the module. main() of blueprint/cli.py, with the parser
# of every command, made 1,800 copies of its 640 lines: 51 MB of code that each part of
# the Mutation workflow, and every project of the tests that runs its blueprint.py,
# compiled for minutes, past the time limits of the run and of a test (#219). The
# largest function now makes about 20,000 lines.
MOST_COPIED_LINES = 50_000


def copied_lines(path: Path) -> dict[str, int]:
    """About the lines that mutmut writes for each function of a module: its lines
    for each of its mutants."""
    source = path.read_text(encoding="utf-8")
    counts = estimate(source) or {}
    lengths: dict[str, int] = {}
    for name, function in mutation.functions(ast.parse(source)):
        end = function.end_lineno or function.lineno
        lengths[name] = lengths.get(name, 0) + end - function.lineno + 1
    return {name: lengths[name] * count for name, count in counts.items()}


# It reads the code as text, which the copy of the mutation tests has with every
# mutant.
@pytest.mark.mutation_unsafe
def test_mutmut_makes_no_copy_of_a_function_too_large_to_compile() -> None:
    root = Path(__file__).parent.parent
    paths = [root / name for name in default_paths(root)]
    modules = sorted(
        {
            path
            for item in paths
            for path in ([item] if item.is_file() else item.rglob("*.py"))
        }
    )
    assert root / "blueprint/cli.py" in modules
    heavy = {
        f"{path.relative_to(root).as_posix()}: {name}": lines
        for path in modules
        for name, lines in copied_lines(path).items()
        if lines > MOST_COPIED_LINES
    }
    # Split such a function into smaller ones, as the parser of blueprint.py is.
    assert not heavy, heavy


def test_the_copied_lines_of_a_function_are_its_lines_for_each_mutant(
    tmp_path: Path,
) -> None:
    module = tmp_path / "module.py"
    module.write_text(
        'def add(a, b=1):\n    total = a + b\n    return total\n\n\nNAME = "x"\n',
        encoding="utf-8",
    )
    # Three lines, three mutants: the assignment, the operator and the default.
    assert copied_lines(module) == {"x_add": 9}


# A test that copies a module of the code into a repository of its own, such as pins.py
# for the fix bot, runs it there. In the copy of the mutation tests that is the code with
# the mutants, which asks mutmut for its configuration, and outside of mutants/ mutmut
# finds none: the test fails before any mutant, and so does every part of the Mutation
# workflow (#405). Such a test gets the marker, and this test asks for it in the checks
# of the pull request, not only the weekly run.
UNSAFE = "pytest.mark.mutation_unsafe"
COPIES = frozenset({"copy", "copy2", "copyfile", "copytree"})


def is_code(node: ast.expr, code: Sequence[str]) -> bool:
    """Whether node is the path of a module that mutmut mutates, as ROOT / "pins.py" or
    ROOT / "blueprint" / "fixes.py"."""
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = node.left, node.right
        if isinstance(left, ast.Name) and isinstance(right, ast.Constant):
            return left.id == "ROOT" and str(right.value).split("/")[0] in code
        node = left
    return False


def copies_code(function: ast.FunctionDef, code: Sequence[str]) -> bool:
    """Whether the function copies a module of the code, with shutil or read_bytes().

    Bytes that a test only compares, as with the module that a repository gets from the
    blueprint, stay in mutants/ and run nowhere else."""
    compared = {
        id(inner)
        for node in ast.walk(function)
        if isinstance(node, ast.Compare)
        for inner in ast.walk(node)
    }
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        called = node.func
        if isinstance(called, ast.Attribute) and called.attr == "read_bytes":
            if id(node) not in compared and is_code(called.value, code):
                return True
        elif isinstance(called, ast.Attribute | ast.Name) and node.args:
            name = called.attr if isinstance(called, ast.Attribute) else called.id
            if name in COPIES and is_code(node.args[0], code):
                return True
    return False


# The tool of a project that the template makes is a copy of the code as well: the
# template takes .github/blueprint.py and .github/blueprint/ from the modules of
# mutants/, and a process of its own finds no configuration of mutmut there either. A
# test that starts it, or hands its path to the steps of scripts/check.sh, broke every
# part of the Mutation workflow again (#508), so the same test asks for the marker here.
TOOL = ".github/blueprint.py"


def is_the_tool(node: ast.expr) -> bool:
    """Whether node names the tool of a project, as ".github/blueprint.py" or
    project / ".github/blueprint.py"."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        node = node.right
    return isinstance(node, ast.Constant) and node.value == TOOL


def starts_the_tool(node: ast.AST) -> bool:
    """Whether node is the command that starts the tool with the Python of the tests, as
    [sys.executable, ".github/blueprint.py", "--help"]."""
    return (
        isinstance(node, ast.List)
        and len(node.elts) > 1
        and ast.unparse(node.elts[0]) == "sys.executable"
        and is_the_tool(node.elts[1])
    )


def is_the_text_of_the_tool(node: ast.AST) -> bool:
    """Whether node makes the text of the path of the tool, which only a script needs,
    as (project / ".github/blueprint.py").as_posix() or str(project / ...)."""
    if not isinstance(node, ast.Call):
        return False
    called = node.func
    if isinstance(called, ast.Attribute):
        return called.attr == "as_posix" and is_the_tool(called.value)
    return ast.unparse(called) == "str" and any(map(is_the_tool, node.args))


def runs_the_step_of_the_tool(function: ast.FunctionDef) -> bool:
    """Whether the function runs the step "Pages in one column" of scripts/check.sh, which
    finds the tool itself, and whose text pages_step of tests/test_template/ cuts out.

    A test that only reads the text of the step runs no mutant."""
    names = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)}
    return "pages_step" in names and bool(names & {"BASH", "run_the_steps"})


def runs_the_tool(function: ast.FunctionDef) -> bool:
    """Whether the function starts the tool of a project or hands its path to a script.

    A test that only reads the tool, or writes one of its own there, runs no mutant."""
    return runs_the_step_of_the_tool(function) or any(
        starts_the_tool(node) or is_the_text_of_the_tool(node)
        for node in ast.walk(function)
    )


# The scripts of a project start its tool as well: scripts/diagrams.sh hands each source
# to .github/blueprint.py, and so does a step of scripts/check.sh. A test that ran
# scripts/diagrams.sh in a project of the fixture projects came without the marker
# (#1013) and broke the Mutation workflow once more, so a test that runs such a script
# of a project with bash asks for the marker too.
INCLUDE = re.compile(r'\[%-?\s*include\s+"([^"]+)"')


def scripts_that_start_the_tool(root: Path) -> frozenset[str]:
    """The scripts of a project that name its tool, as "scripts/diagrams.sh", with the
    files of the blueprint that the template includes in them."""
    found = set()
    for path in (root / "template" / "scripts").iterdir():
        text = path.read_text(encoding="utf-8")
        for include in INCLUDE.findall(text):
            text += (root / include).read_text(encoding="utf-8")
        if TOOL in text:
            name = re.sub(r"\[%.*?%\]", "", path.name).removesuffix(".jinja")
            found.add(f"scripts/{name}")
    return frozenset(found)


def runs_a_script_of_the_tool(
    function: ast.FunctionDef, scripts: Collection[str]
) -> bool:
    """Whether the function takes the fixture projects and runs one of the scripts with
    bash, as in_bash("scripts/diagrams.sh", "--check") or [BASH, "scripts/check.sh"].

    A test that only reads such a script, or runs another one, runs no mutant."""
    names = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)}
    if "projects" not in names | {argument.arg for argument in function.args.args}:
        return False
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "in_bash":
            arguments = node.args
        elif isinstance(node, ast.List) and node.elts:
            if ast.unparse(node.elts[0]) != "BASH":
                continue
            arguments = node.elts[1:]
        else:
            continue
        if any(
            isinstance(inner, ast.Constant) and inner.value in scripts
            for argument in arguments
            for inner in ast.walk(argument)
        ):
            return True
    return False


# A step of a workflow starts the tool of a project as well: the step "Allow the
# blueprint's own action and reusable workflows" of quick-checks.yml runs
# .github/blueprint.py dependency-review. A test that ran it in every project of the
# fixture projects came without the marker (#1230) and broke the Mutation workflow once
# more, so a test that takes the fixture projects and runs such a step in a workspace of
# its own asks for the marker too. The workspace may be a project itself or a folder that
# the tool was copied into from one. A test may name the step by a constant of its
# module. A step that a test names by another variable or a parameter stays out, since
# its script is unknown here.
StepScript = Callable[[str, str, str], str]
# The settings with which a step runs Ruff on the code of the tool, which finds more in
# the mutants of a function than in the function.
RUFF = ".github/blueprint/ruff.toml"


def constants_of(tree: ast.Module) -> dict[str, str]:
    """The texts that a module gives a name, as STEP = "Check the code"."""
    return {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def runs_a_step_of_the_tool(
    function: ast.FunctionDef, script: StepScript, constants: Mapping[str, str]
) -> bool:
    """Whether the function takes the fixture projects and runs a step of a workflow whose
    script names the tool, or checks its code with Ruff, in a workspace, as
    run_step(tmp_path, "quick-checks.yml", "dependency-review", "Allow …",
    workspace=projects[kind]).

    script gives the script of a step by the names of its workflow, its job and itself,
    and constants the texts by which the module names them. A step without a workspace
    runs in an empty folder of the test, where no tool is."""
    names = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)}
    if "projects" not in names | {argument.arg for argument in function.args.args}:
        return False
    for node in ast.walk(function):
        if not (
            isinstance(node, ast.Call)
            and ast.unparse(node.func).rpartition(".")[2] == "run_step"
            and any(keyword.arg == "workspace" for keyword in node.keywords)
        ):
            continue
        named = [
            constants.get(name.id) if isinstance(name, ast.Name) else name.value
            for name in node.args[1:4]
            if isinstance(name, ast.Constant | ast.Name)
        ]
        names_of_a_step = [name for name in named if isinstance(name, str)]
        if len(names_of_a_step) != 3:
            continue
        text = script(*names_of_a_step)
        if TOOL in text or RUFF in text:
            return True
    return False


def unmarked_copies(
    source: str, code: Sequence[str], scripts: Collection[str], script: StepScript
) -> list[str]:
    """The tests of a module that copy the code, run the tool of a project, run one of its
    scripts or a step of a workflow that start the tool, themselves or through a helper or
    a fixture of the module, without the marker mutation_unsafe."""
    tree = ast.parse(source)
    functions = {
        node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)
    }
    constants = constants_of(tree)
    markers = {UNSAFE}
    for node in tree.body:
        if isinstance(node, ast.Assign) and UNSAFE in ast.unparse(node.value):
            names = [target for target in node.targets if isinstance(target, ast.Name)]
            if any(name.id == "pytestmark" for name in names):
                return []
            markers |= {name.id for name in names}
    uses = {
        name: {
            node.id
            for node in ast.walk(function)
            if isinstance(node, ast.Name) and node.id in functions
        }
        | {argument.arg for argument in function.args.args if argument.arg in functions}
        for name, function in functions.items()
    }
    copying = {
        name
        for name, function in functions.items()
        if copies_code(function, code)
        or runs_the_tool(function)
        or runs_a_script_of_the_tool(function, scripts)
        or runs_a_step_of_the_tool(function, script, constants)
    }
    while grown := {
        name for name in functions if name not in copying and uses[name] & copying
    }:
        copying |= grown
    return [
        name
        for name in sorted(copying)
        if name.startswith("test_")
        and not any(
            ast.unparse(decorator) in markers
            for decorator in functions[name].decorator_list
        )
    ]


def test_a_test_that_runs_a_copy_of_the_code_stays_out_of_the_mutation_tests() -> None:
    root = Path(__file__).parent.parent
    code = default_paths(root)
    assert "pins.py" in code
    assert "blueprint" in code
    scripts = scripts_that_start_the_tool(root)
    assert {"scripts/check.sh", "scripts/diagrams.sh"} <= scripts
    assert "scripts/markdownlint.sh" not in scripts

    def script(name: str, job_id: str, step_name: str) -> str:
        return str(workflow_steps.step(name, job_id, step_name, root).get("run", ""))

    assert TOOL in script(
        "quick-checks.yml",
        "dependency-review",
        "Allow the blueprint's own action and reusable workflows",
    )

    # The tests of the template share their helpers and fixtures, so each of their files
    # counts with those.
    folder = root / "tests/test_template"
    shared = "".join(
        (folder / name).read_text(encoding="utf-8")
        for name in ("rendering.py", "conftest.py")
    )
    found = sorted((root / "tests").rglob("test_*.py"))
    assert folder / "test_checks.py" in found
    unmarked = {
        f"{path.relative_to(root).as_posix()}::{name}": "needs @" + UNSAFE
        for path in found
        for name in unmarked_copies(
            (shared if path.parent == folder else "")
            + path.read_text(encoding="utf-8"),
            code,
            scripts,
            script,
        )
    }

    assert not unmarked, unmarked


def test_the_tests_that_run_a_copy_of_the_code() -> None:
    source = """
import shutil
import pytest
from shutil import copytree

runs_the_tool = pytest.mark.mutation_unsafe
STEP = "With the tool"


def with_tool(root):
    shutil.copy(ROOT / "tool.py", root)


def repository(root):
    return with_tool(root)


def test_through_a_helper(tmp_path):
    repository(tmp_path)


def test_through_a_fixture(with_tool):
    pass


def test_with_its_bytes(tmp_path):
    (tmp_path / "tool.py").write_bytes((ROOT / "tool.py").read_bytes())


def test_with_a_package(tmp_path):
    copytree(ROOT / "package" / "sub", tmp_path / "package")


@pytest.mark.mutation_unsafe
def test_marked(tmp_path):
    with_tool(tmp_path)


@runs_the_tool
def test_marked_by_name(tmp_path):
    with_tool(tmp_path)


def test_that_compares_its_bytes(tmp_path):
    assert (tmp_path / "tool.py").read_bytes() == (ROOT / "tool.py").read_bytes()


def test_that_reads_the_code_as_text():
    assert "def" in (ROOT / "tool.py").read_text()


def test_of_other_files(tmp_path):
    shutil.copy(ROOT / "README.md", tmp_path)
    shutil.copy(OTHER / "tool.py", tmp_path)
    shutil.copy(tmp_path / ROOT, tmp_path)
    shutil.rmtree(tmp_path)
    print(len("tool.py"))


def steps_with_the_tool(project):
    return f"tool={(project / '.github/blueprint.py').as_posix()}"


def test_that_starts_the_tool_of_a_project(project):
    subprocess.run([sys.executable, ".github/blueprint.py", "--help"], cwd=project)


def test_that_starts_it_by_its_path(project):
    subprocess.run([sys.executable, project / ".github/blueprint.py"])


def test_with_the_text_of_its_path(project):
    script = str(project / ".github/blueprint.py")


def test_through_the_steps_with_the_tool(project):
    steps_with_the_tool(project)


@pytest.mark.mutation_unsafe
def test_marked_that_starts_the_tool_of_a_project(project):
    subprocess.run([sys.executable, ".github/blueprint.py", "--help"], cwd=project)


@runs_the_tool
def test_marked_through_the_steps_with_the_tool(project):
    steps_with_the_tool(project)


def test_that_reads_the_tool_of_a_project(project):
    assert (project / ".github/blueprint.py").read_text()
    assert (project / ".github/blueprint.py").is_file()
    assert (project / "scripts/check.sh").as_posix()
    assert str(project / "README.md")
    assert str()


def test_that_runs_the_step_of_the_tool(check):
    subprocess.run([BASH, "-c", pages_step(check)])


def test_that_runs_the_steps_of_the_tool(project, check):
    run_the_steps(project, pages_step(check))


def test_that_reads_the_step_of_the_tool(check):
    assert '"$tool" pages' in pages_step(check)


def test_with_other_steps_in_bash(project, check):
    subprocess.run([BASH, "-c", fragments_step(check)])
    run_the_steps(project, check)


def test_with_a_tool_of_its_own(tmp_path):
    (tmp_path / ".github/blueprint.py").write_text("print()")
    (tmp_path / ".github/blueprint.py").unlink()


def test_that_lists_the_tool_of_a_project(project):
    assert project in [".github/blueprint.py", "blueprint.py"]
    assert project in [sys.executable, "blueprint.py"]
    assert project in [sys.executable]
    assert project in [".github/blueprint.py", sys.executable]
    assert project in []


def test_that_runs_a_script_of_a_project(projects, tmp_path):
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    subprocess.run(in_bash("scripts/draw.sh", "--check"), cwd=project)


def test_that_runs_it_by_its_path(projects):
    subprocess.run([BASH, (projects["generic"] / "scripts/draw.sh").as_posix()])


def draw(projects, kind):
    return subprocess.run([BASH, "scripts/draw.sh"], cwd=projects[kind])


def test_through_a_helper_of_the_projects(projects):
    draw(projects, "generic")


@runs_the_tool
def test_marked_that_runs_a_script_of_a_project(projects):
    subprocess.run(in_bash("scripts/draw.sh"), cwd=projects["generic"])


def test_that_runs_another_script_of_a_project(projects):
    subprocess.run(in_bash("scripts/lint.sh"), cwd=projects["generic"])
    subprocess.run([BASH, "scripts/lint.sh"], cwd=projects["generic"])
    subprocess.run([sys.executable, "scripts/draw.sh"], cwd=projects["generic"])
    assert projects in [[]]


def test_that_reads_a_script_of_a_project(projects):
    assert (projects["generic"] / "scripts/draw.sh").read_text()


def test_that_runs_a_script_without_a_project(tmp_path):
    subprocess.run(in_bash("scripts/draw.sh"), cwd=tmp_path)


def test_that_runs_a_step_of_the_tool(tmp_path, projects, kind):
    workflow_steps.run_step(
        tmp_path, "checks.yml", "review", "With the tool", workspace=projects[kind]
    )


def review(tmp_path, projects):
    shutil.copytree(projects["generic"] / ".github", tmp_path / ".github")
    return run_step(tmp_path, "checks.yml", "review", "With the tool", workspace=tmp_path)


def test_through_a_helper_of_the_step(tmp_path, projects):
    review(tmp_path, projects)


@runs_the_tool
def test_marked_that_runs_a_step_of_the_tool(tmp_path, projects):
    workflow_steps.run_step(
        tmp_path, "checks.yml", "review", "With the tool", workspace=projects["generic"]
    )


def test_that_runs_another_step_in_a_project(tmp_path, projects):
    workflow_steps.run_step(
        tmp_path, "checks.yml", "review", "Without it", workspace=projects["generic"]
    )


def test_that_runs_a_step_of_the_tool_without_a_workspace(tmp_path, projects):
    workflow_steps.run_step(
        tmp_path, "checks.yml", "review", "With the tool", root=projects["generic"]
    )


def test_that_runs_a_step_of_the_tool_without_a_project(tmp_path):
    workflow_steps.run_step(
        tmp_path, "checks.yml", "review", "With the tool", workspace=tmp_path
    )


def test_that_names_the_step_of_the_tool_by_a_constant(tmp_path, projects):
    workflow_steps.run_step(
        tmp_path, "checks.yml", "review", STEP, workspace=projects["generic"]
    )


def test_that_lints_the_code_of_the_tool(tmp_path, projects):
    workflow_steps.run_step(
        tmp_path, "checks.yml", "review", "Its code", workspace=projects["generic"]
    )


def test_that_names_its_step_by_a_parameter(tmp_path, projects, step_name):
    workspace = projects["generic"]
    workflow_steps.run_step(tmp_path, "checks.yml", "review", step_name, workspace=workspace)
    workflow_steps.run_step(tmp_path, "checks.yml", "review", workspace=workspace)
    workflow_steps.run_step(tmp_path, "checks.yml", "review", 1, workspace=workspace)
    workflow_steps.step(tmp_path, "checks.yml", "review", "With the tool", workspace=workspace)
"""
    code = ["tool.py", "package"]
    scripts = {"scripts/draw.sh"}
    looked_up = []

    def script(name: str, job_id: str, step_name: str) -> str:
        looked_up.append((name, job_id, step_name))
        if step_name == "With the tool":
            return 'python3 .github/blueprint.py review "$PATHS"\n'
        if step_name == "Its code":
            return "ruff check --config .github/blueprint/ruff.toml\n"
        return "echo review\n"

    assert unmarked_copies(source, code, scripts, script) == [
        "test_that_lints_the_code_of_the_tool",
        "test_that_names_the_step_of_the_tool_by_a_constant",
        "test_that_runs_a_script_of_a_project",
        "test_that_runs_a_step_of_the_tool",
        "test_that_runs_it_by_its_path",
        "test_that_runs_the_step_of_the_tool",
        "test_that_runs_the_steps_of_the_tool",
        "test_that_starts_it_by_its_path",
        "test_that_starts_the_tool_of_a_project",
        "test_through_a_fixture",
        "test_through_a_helper",
        "test_through_a_helper_of_the_projects",
        "test_through_a_helper_of_the_step",
        "test_through_the_steps_with_the_tool",
        "test_with_a_package",
        "test_with_its_bytes",
        "test_with_the_text_of_its_path",
    ]
    # Only a step named by constants, in a test that takes projects, is looked up.
    assert sorted(set(looked_up)) == [
        ("checks.yml", "review", "Its code"),
        ("checks.yml", "review", "With the tool"),
        ("checks.yml", "review", "Without it"),
    ]
    # The marker of every test of the module.
    everywhere = "pytestmark = [pytest.mark.mutation_unsafe]\n"
    assert unmarked_copies(everywhere + source, code, scripts, script) == []


def test_the_scripts_of_a_project_that_start_its_tool(tmp_path: Path) -> None:
    root = files(
        tmp_path,
        {
            "template/scripts/check.sh.jinja": 'tool=.github/blueprint.py\n"$tool"\n',
            "template/scripts/draw.sh.jinja": '[% include "scripts/draw.sh" -%]\n',
            "scripts/draw.sh": "python3 .github/blueprint.py diagrams extract\n",
            "template/scripts/[% if sample_code %]shots.sh[% endif %].jinja": (
                "python3 .github/blueprint.py pages\n"
            ),
            "template/scripts/lint.sh.jinja": '[% include "scripts/lint.sh" -%]\n',
            "scripts/lint.sh": "markdownlint-cli2 '**/*.md'\n",
            "template/scripts/deploy.sh": "wrangler deploy  # not blueprint.py\n",
        },
    )

    assert scripts_that_start_the_tool(root) == {
        "scripts/check.sh",
        "scripts/draw.sh",
        "scripts/shots.sh",
    }


def test_the_modules_of_the_plan(tmp_path: Path) -> None:
    root = files(
        tmp_path,
        {
            "pyproject.toml": '[tool.mutmut]\nsource_paths = ["lib", "tool.py", "gone"]\n'
            'do_not_mutate = ["lib/skip.py"]\n',
            "lib/__init__.py": "VERSION = 1\n",
            "lib/core.py": "def a(x):\n    return x + 1\n",
            "lib/skip.py": "def b(x):\n    return x + 1\n",
            "lib/new.py": "def c(x):\n    match x:\n        case 1 if y:\n            pass\n",
            "lib/newer.py": "def d[T](x: T) -> T:\n    return x\nprint(x)!\n",
            "tool.py": "def e(x):\n    return -x\n",
        },
    )

    found = {module.name: module for module in modules(root)}

    # No __init__ without a function, and the code that doesn't parse here counts
    # a mutant for each of its lines.
    assert sorted(found) == ["lib.core", "lib.new", "lib.newer", "tool"]
    assert found["lib.core"].functions == {"x_a": 2}
    assert found["lib.newer"] == Module("lib.newer", {}, lines=3)
    assert found["lib.newer"].mutants == 3
    assert found["tool"].mutants == 1


def test_only_mutate_keeps_the_modules_it_names(tmp_path: Path) -> None:
    root = files(
        tmp_path,
        {
            "setup.cfg": "[mutmut]\nonly_mutate=\n    a/b*\n",
            "a/b.py": "def f(x):\n    return x + 1\n",
            "a/c.py": "def g(x):\n    return x + 1\n",
        },
    )

    assert [module.name for module in modules(root)] == []
    (root / "setup.cfg").write_text(
        "[mutmut]\nsource_paths=a\nonly_mutate=a/b*\n", encoding="utf-8"
    )
    assert [module.name for module in modules(root)] == ["a.b"]


def test_a_script_and_a_package_of_one_name_are_one_module(tmp_path: Path) -> None:
    root = files(
        tmp_path,
        {
            "tool.py": "def main(x):\n    return x + 1\n",
            "tool/__init__.py": "def main(x):\n    return x - 1\n\ndef run(x):\n"
            "    return not x\n",
        },
    )

    # tool.py and tool/__init__.py both name their mutants tool.x_main__mutmut_1.
    assert modules(root) == [Module("tool", {"x_main": 4, "x_run": 1})]


def test_a_module_in_one_part_or_its_functions_in_several() -> None:
    module = Module("app.run", {"x_run": 3, "x_run_all": 2, "xǁJobǁstart": 1})

    assert module.whole() == Unit("app.run", ("app.run.x_*", "app.run.xǁ*"), 6)
    # run is the start of run_all: its pattern takes only its own mutants.
    assert module.split() == [
        Unit("app.run.x_run", ("app.run.x_run__mutmut_*",), 3),
        Unit("app.run.x_run_all", ("app.run.x_run_all*",), 2),
        Unit("app.run.xǁJobǁstart", ("app.run.xǁJobǁstart*",), 1),
    ]
    # Code that doesn't parse here has no functions to split.
    assert Module("app.new", {}, lines=9).split() == [
        Unit("app.new", ("app.new.x_*", "app.new.xǁ*"), 9)
    ]


def test_the_parts_have_about_the_same_number_of_mutants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mutation, "PART_MUTANTS", 10)
    found = [
        Module("big", {"x_a": 9, "x_b": 8, "x_c": 0}),
        Module("small", {"x_d": 2}),
        Module("tiny", {"x_e": 1}),
    ]

    parts = split(found, None)

    # 20 mutants make two parts, of 10 at most each: big splits into its functions,
    # which have more mutants than a part has. Its function that the estimate puts
    # at none comes last, into the smallest part: mutmut may still find mutants there.
    assert [[unit.name for unit in part] for part in parts] == [
        ["big.x_a", "tiny", "big.x_c"],
        ["big.x_b", "small"],
    ]
    assert [[unit.name for unit in part] for part in split(found, 1)] == [
        ["big", "small", "tiny"]
    ]
    # No more parts than units, and never more than the most.
    assert len(split(found, 5)) == 4
    monkeypatch.setattr(mutation, "MOST_PARTS", 2)
    assert len(split(found, 5)) == 2
    assert split([], None) == [[]]


def test_the_plan_of_each_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert plan(tmp_path, None) == ("", [])
    php = files(tmp_path / "php", {"appinfo/info.xml": "<info/>"})
    assert plan(php, None) == (
        "php",
        [{"part": 1, "parts": 1, "patterns": "", "mutants": 0}],
    )
    python = files(
        tmp_path / "python",
        {
            ".python-version": "3.12\n",
            ".github/mutation-requirements.txt": "",
            "a.py": "def f(x):\n    return x + 1\n",
            "b.py": "def g(x):\n    return x - 1\n",
        },
    )
    # One part runs every mutant, without names.
    assert plan(python, None) == (
        "python",
        [{"part": 1, "parts": 1, "patterns": "", "mutants": 4}],
    )
    assert plan(python, 2) == (
        "python",
        [
            {"part": 1, "parts": 2, "patterns": "a.x_*\na.xǁ*", "mutants": 2},
            {"part": 2, "parts": 2, "patterns": "b.x_*\nb.xǁ*", "mutants": 2},
        ],
    )


def test_every_function_of_a_large_module_is_in_a_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mutation, "PART_MUTANTS", 4)
    python = files(
        tmp_path,
        {
            ".python-version": "3.12\n",
            ".github/mutation-requirements.txt": "",
            "a.py": "def f(x):\n    return x + 1 + 2 + 3\n\n"
            "def g(x):\n    return x - 1 - 2 - 3\n\n"
            "def h(x):\n    return x\n",
        },
    )

    _, parts = plan(python, None)

    # h has no mutant that the estimate sees; mutmut may find one all the same, which
    # then belongs to a part.
    patterns = [pattern for part in parts for pattern in part["patterns"].split()]
    assert sorted(patterns) == ["a.x_f*", "a.x_g*", "a.x_h*"]
    for name in ("a.x_f__mutmut_1", "a.x_g__mutmut_1", "a.x_h__mutmut_1"):
        assert any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def test_the_plan_is_written_for_the_workflow(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = files(
        tmp_path,
        {
            ".python-version": "3.12\n",
            ".github/mutation-requirements.txt": "",
            "a.py": "def f(x):\n    return x + 1\n",
            "b.py": "def g(x):\n    return x - 1\n",
        },
    )

    assert cli.main(["mutation", "plan", "--parts", "2"], root=root) == 0

    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert lines[0] == "kind=python"
    assert lines[1].startswith("parts=")
    assert [part["part"] for part in json.loads(lines[1].removeprefix("parts="))] == [
        1,
        2,
    ]
    # The names stay as they are, not escaped, for the step of each part.
    assert "xǁ" in lines[1]
    assert "Part 2 of 2: about 2 mutants" in captured.err
    assert cli.main(["mutation", "plan"], root=root) == 0


@pytest.mark.parametrize("parts", ["0", "two", "-1"])
def test_the_parts_are_a_number(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], parts: str
) -> None:
    assert cli.main(["mutation", "plan", "--parts", parts], root=tmp_path) == 2
    assert "a number or auto" in capsys.readouterr().err


# ---------------------------------------------------------------- the sample of a pull request

SAMPLE = [
    Module("a", {"x_f": 3, "x_g": 5, "x_h": 0}),
    Module("b", {"x_k": 4, "xǁC.m": 2}),
    # Code that doesn't parse here, which a part runs whole.
    Module("c", {}, lines=9),
]


def test_a_sample_takes_functions_up_to_its_size() -> None:
    chosen = sampled(SAMPLE, 8)

    assert chosen
    assert sum(unit.mutants for unit in chosen) <= 8
    # The same code gives the same sample, whatever the order of its modules.
    assert sampled(SAMPLE[::-1], 8) == chosen
    # A function without a mutant that the estimate sees takes no place of it.
    assert "a.x_h" not in [unit.name for unit in chosen]
    every = {unit.name for module in SAMPLE for unit in module.split()}
    assert {unit.name for unit in chosen} <= every


def test_a_sample_of_all_the_code_is_none() -> None:
    # The part then runs every mutant, without names.
    assert sampled(SAMPLE, 23) == []
    assert sampled(SAMPLE, 100) == []


def test_a_sample_smaller_than_every_function_takes_the_smallest() -> None:
    assert sampled(SAMPLE, 1) == [Unit("b.xǁC.m", ("b.xǁC.m*",), 2)]


def test_a_pull_request_tries_a_sample_in_one_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = files(
        tmp_path,
        {
            ".python-version": "3.12\n",
            ".github/mutation-requirements.txt": "",
            "a.py": "def f(x):\n    return x + 1\n",
            "b.py": "def g(x):\n    return x - 1\n",
        },
    )

    # Code with no more mutants than the sample runs whole, also with parts asked for.
    assert plan(python, 2, sample=True) == (
        "python",
        [{"part": 1, "parts": 1, "patterns": "", "mutants": 4}],
    )
    monkeypatch.setattr(mutation, "SAMPLE_MUTANTS", 2)
    kind, parts = plan(python, None, sample=True)
    assert kind == "python"
    assert len(parts) == 1
    assert parts[0]["mutants"] == 2
    assert parts[0]["patterns"] in ("a.x_f*", "b.x_g*")


def test_the_sample_from_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = files(
        tmp_path,
        {
            ".python-version": "3.12\n",
            ".github/mutation-requirements.txt": "",
            "a.py": "def f(x):\n    return x + 1\n",
            "b.py": "def g(x):\n    return x - 1\n",
        },
    )

    assert cli.main(["mutation", "plan", "--parts", "2", "--sample"], root=root) == 0

    lines = capsys.readouterr().out.splitlines()
    assert len(json.loads(lines[1].removeprefix("parts="))) == 1


# A class with code that Infection changes, of so many lines.
def php_class(name: str, lines: int) -> str:
    padding = "\n" * max(lines - 5, 0)
    return (
        f"<?php\nclass {name} {{\n    public function run(int $a): int {{\n"
        f"        return $a + 1;\n    }}\n}}{padding}"
    )


def test_the_sources_of_infection(tmp_path: Path) -> None:
    # Without a configuration, the workflow writes one with lib/.
    assert php_sources(tmp_path) == ["lib"]
    # JSON5 with comments, single quotes and a key without quotes; the // of a URL
    # after a value stays.
    (tmp_path / "infection.json5").write_text(
        "{\n"
        '  "$schema": "https://example.com/schema.json",\n'
        '  // The directories: ["comment"]\n'
        '  source: {directories: [\'lib/\', "src"], excludes: ["Migration"]},\n'
        "}\n",
        encoding="utf-8",
    )
    assert php_sources(tmp_path) == ["lib", "src"]
    # Infection reads infection.json5 before infection.json.
    (tmp_path / "infection.json").write_text(
        '{"source": {"directories": ["other"]}}', encoding="utf-8"
    )
    assert php_sources(tmp_path) == ["lib", "src"]
    (tmp_path / "infection.json5").unlink()
    assert php_sources(tmp_path) == ["other"]
    # A configuration that names no directory, or only the root, leaves lib/.
    (tmp_path / "infection.json").write_text('{"timeout": 30}', encoding="utf-8")
    assert php_sources(tmp_path) == ["lib"]
    (tmp_path / "infection.json").write_text(
        '{"source": {"directories": ["/"]}}', encoding="utf-8"
    )
    assert php_sources(tmp_path) == ["lib"]
    (tmp_path / "infection.json").unlink()
    (tmp_path / "infection.json.dist").write_text(
        '{"source": {"directories": ["dist"]}}', encoding="utf-8"
    )
    assert php_sources(tmp_path) == ["dist"]


def test_the_php_files_with_code_to_change(tmp_path: Path) -> None:
    files(
        tmp_path,
        {
            "lib/Service/Sync.php": php_class("Sync", 10),
            "lib/Db/Mapper.php": php_class("Mapper", 7),
            # No code that Infection changes.
            "lib/Contract.php": "<?php\ninterface Contract {\n"
            "    public function run(int $a): int;\n}\n",
            "lib/Value.php": "<?php\nfinal class Value {\n"
            "    public function __construct(public int $a) {}\n}\n",
            "lib/notes.txt": "function a() { return 1; }\n",
            # Not in the source.
            "tests/SyncTest.php": php_class("SyncTest", 10),
        },
    )
    (tmp_path / "lib/Folder.php").mkdir()

    assert php_files(tmp_path) == {"lib/Db/Mapper.php": 7, "lib/Service/Sync.php": 10}

    # source.excludes leaves out folders and files of a source directory, and those
    # that a regular expression finds; a folder only matches whole names.
    files(
        tmp_path,
        {
            "lib/Migration/Version1.php": php_class("Version1", 5),
            "lib/MigrationHelper.php": php_class("MigrationHelper", 8),
            "lib/Cache/Store.php": php_class("Store", 6),
            "lib/Generated/Proxy.php": php_class("Proxy", 3),
        },
    )
    (tmp_path / "infection.json5").write_text(
        "{source: {directories: ['lib'], excludes: "
        "['Migration/', 'Cache/Store.php', '#^Gener#', '/']}}\n",
        encoding="utf-8",
    )
    assert php_files(tmp_path) == {
        "lib/Db/Mapper.php": 7,
        "lib/MigrationHelper.php": 8,
        "lib/Service/Sync.php": 10,
    }


def test_a_sample_of_php_files_takes_files_up_to_its_lines() -> None:
    found = {f"lib/File{number}.php": 10 + number for number in range(10)}

    chosen = sampled_files(found, 40)

    assert chosen
    assert sum(found[path] for path in chosen) <= 40
    # The same files each time, whatever their order, and in the order of their paths.
    assert sampled_files(dict(reversed(found.items())), 40) == chosen
    assert chosen == sorted(chosen)
    # All of the code is no sample: the part changes every file.
    assert sampled_files(found, 145) == []
    # A sample smaller than every file takes the smallest.
    assert sampled_files(found, 5) == ["lib/File0.php"]


def test_a_pull_request_of_a_nextcloud_app_tries_a_sample_of_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    php = files(
        tmp_path,
        {
            "appinfo/info.xml": "<info/>",
            "lib/A.php": php_class("A", 10),
            "lib/B.php": php_class("B", 10),
        },
    )
    every = ("php", [{"part": 1, "parts": 1, "patterns": "", "mutants": 0}])
    # The weekly run, and a pull request of code no larger than the sample, change
    # every file.
    assert plan(php, None) == every
    assert plan(php, 2, sample=True) == every
    monkeypatch.setattr(mutation, "SAMPLE_LINES", 10)

    kind, parts = plan(php, 3, sample=True)

    assert kind == "php"
    assert len(parts) == 1
    assert parts[0]["patterns"] in ("lib/A.php", "lib/B.php")
    assert cli.main(["mutation", "plan", "--sample"], root=php) == 0
    captured = capsys.readouterr()
    assert f"Infection changes the sample: {parts[0]['patterns']}." in captured.err
    assert cli.main(["mutation", "plan"], root=php) == 0
    captured = capsys.readouterr()
    assert "Infection changes every file." in captured.err
    assert "about" not in captured.err


# ---------------------------------------------------------------- the configuration


def test_without_a_configuration_mutmut_gets_one(tmp_path: Path) -> None:
    root = files(
        tmp_path,
        {
            "demo.py": "",
            "tests/test_demo.py": "",
            ".git/HEAD": "",
            "mutants/mutmut-stats.json": "{}",
            "docs/index.md": "",
        },
    )

    assert configure(root) == (
        "[mutmut]\n"
        "source_paths=\n"
        "    demo.py\n"
        # The tests may read any file of the repository; Git stays the checkout's
        # own, and mutants/ is mutmut's copy.
        "also_copy=\n"
        "    demo.py\n"
        "    docs\n"
        "    tests\n"
        "pytest_add_cli_args=\n"
        "    -m\n"
        "    not mutation_unsafe\n"
    )


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("setup.cfg", "[mutmut]\nsource_paths=lib\n"),
        ("pyproject.toml", '[tool.mutmut]\nsource_paths = ["lib"]\n'),
    ],
)
def test_the_configuration_of_a_project_stays(
    tmp_path: Path, name: str, text: str
) -> None:
    root = files(tmp_path, {name: text})

    assert configure(root) is None


def test_the_configuration_from_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A setup.cfg of the project, without a newline at its end.
    root = files(tmp_path, {"demo.py": "", "setup.cfg": "[flake8]\nmax-line-length=88"})

    assert cli.main(["mutation", "configure"], root=root) == 0

    text = (root / "setup.cfg").read_text(encoding="utf-8")
    assert text.startswith("[flake8]\nmax-line-length=88\n[mutmut]\nsource_paths=\n")
    assert capsys.readouterr().out.startswith("[mutmut]\n")
    # The next time, the configuration is there.
    assert cli.main(["mutation", "configure"], root=root) == 0
    assert (root / "setup.cfg").read_text(encoding="utf-8") == text
    assert "configures mutmut itself" in capsys.readouterr().out
    # Without a setup.cfg, it writes one.
    other = files(tmp_path / "other", {"demo.py": ""})
    assert cli.main(["mutation", "configure"], root=other) == 0
    assert (other / "setup.cfg").read_text(encoding="utf-8").startswith("[mutmut]\n")


# ---------------------------------------------------------------- the kinds of survivors


def change(old: str, new: str, before: str = "", after: str = "") -> str:
    """A change as mutmut show prints it, between the lines before and after."""
    lines = ["# a.x_f__mutmut_1: survived", "--- a.py", "+++ a.py", "@@ -1,3 +1,3 @@"]
    lines += [f" {line}" for line in before.splitlines()]
    lines += [f"-{line}" for line in old.splitlines()]
    lines += [f"+{line}" for line in new.splitlines()]
    lines += [f" {line}" for line in after.splitlines()]
    return "\n".join(lines)


@pytest.mark.parametrize(
    ("diff", "kind"),
    [
        # A text, as of a message or a help.
        (change('    print("Done")', '    print("XXDoneXX")'), TEXT),
        (change("    log('Done')  # pragma", "    log('done')  # pragma"), TEXT),
        # A text that a comparison reads decides a branch.
        (change('    if kind == "php":', '    if kind == "XXphpXX":'), LOGIC),
        (change('    if "a" in kind:', '    if "XXaXX" in kind:'), LOGIC),
        # So does a key, the name of an attribute and a text after in, as mutmut
        # changed them in a run.
        (change('    x = now["score"]', '    x = now["XXscoreXX"]'), LOGIC),
        (change('    x = {"score": 1}', '    x = {"SCORE": 1}'), LOGIC),
        (change('    x = data.get("base")', '    x = data.get("XXbaseXX")'), LOGIC),
        (change('    x = os.getenv("CI", "a")', '    x = os.getenv("CI", "A")'), TEXT),
        (change('    x = getattr(a, "name")', '    x = getattr(a, "NAME")'), LOGIC),
        (
            change(
                '    x = getattr(f(a), "b", "c")', '    x = getattr(f(a), "b", "C")'
            ),
            TEXT,
        ),
        (
            change(
                '    if state in ("killed", "survived"):',
                '    if state in ("killed", "XXsurvivedXX"):',
            ),
            LOGIC,
        ),
        (change('    x = [f(a), "b"]', '    x = [f(a), "B"]'), TEXT),
        (change('    x = g({"a": "Done"})', '    x = g({"a": "DONE"})'), TEXT),
        # The code in the braces of an f-string is code; its texts are texts.
        (change('    x = f"{a + 1}!"', '    x = f"{a - 1}!"'), LOGIC),
        (change("    x = f\"{f(a, 'b')}\"", '    x = f"{f(a, )}"'), VALUE),
        (change("    x = rf'{a[\"k\"]}'", "    x = rf'{a[\"XXkXX\"]}'"), LOGIC),
        (change('    x = f"{{a}}{b:>3}"', '    x = f"{{a}}{b:>4}"'), LOGIC),
        (change('    x = f"{ {1: a}[1] }"', '    x = f"{ {1: a}[2] }"'), LOGIC),
        (change('    x = f"{a", "b"', '    x = f"{a", "B"'), TEXT),
        (change('    x = "a"', '    x = "b"'), TEXT),
        (change('    ("a")', '    ("XXaXX")'), TEXT),
        # An index, not a text, and a bracket closed before the text.
        (change('    x = a[1], "b"', '    x = a[1], "B"'), TEXT),
        # A value that becomes None, or None that becomes a text.
        (change("    run(a, b)", "    run(None, b)"), VALUE),
        (change("    x = compute()", "    x = None"), VALUE),
        (change("    x = None", '    x = ""'), VALUE),
        # An argument left out: the first, the last, or one on a line of its own.
        (change("    run(a, b)", "    run(b)"), VALUE),
        (change("    run(a, b)", "    run(a, )"), VALUE),
        (
            change('        help="the x",', "", '    add(\n        "--x",', "    )"),
            VALUE,
        ),
        # The last argument of a call on lines of their own, whose comma the match
        # of the tokens takes from the line before, as mutmut showed it in a run.
        (
            change(
                '        "https://example.com/new",\n    ),',
                "        ),",
                '    Step(\n        "A title",\n        "projects/" in readme,',
                "    Step(",
            ),
            VALUE,
        ),
        (change("    run(a, b, a)", "    run(a, b)"), VALUE),
        (change("    run(b, b)", "    run(b)"), VALUE),
        (change("    f(a, a, b, c)", "    f(a, b, c)"), VALUE),
        # Not a value: a part of an expression left out.
        (change("    return -x", "    return x"), LOGIC),
        # The logic: an operator, a removed not, a condition, a number.
        (change("    return a + b", "    return a - b"), LOGIC),
        (change("    if not ready:", "    if ready:"), LOGIC),
        (change("    y = a if c else b", "    y = a if (c) and False else b"), LOGIC),
        (change("    x = 1  # one", "    x = 2  # one"), LOGIC),
        (change("    return x", "    return x"), LOGIC),
        # The kind that matters most wins.
        (change('    f("a", 1)', '    f("b", 2)'), LOGIC),
        (change('    f("a", b)', '    f("XXaXX", None)'), VALUE),
    ],
)
def test_the_kind_of_a_survivor(diff: str, kind: str) -> None:
    assert classify(diff) == kind


@pytest.mark.parametrize(
    ("name", "function"),
    [
        ("blueprint.cli.x_main__mutmut_3", "blueprint.cli.main"),
        ("a.b.xǁRunǁof__mutmut_12", "a.b.Run.of"),
        ("x_add__mutmut_1", "add"),
    ],
)
def test_the_function_of_a_mutant(name: str, function: str) -> None:
    assert function_of(name) == function


# ---------------------------------------------------------------- one part

RESULTS = """\
    a.x_f__mutmut_1: killed
    a.x_f__mutmut_2: survived
    a.x_f__mutmut_3: survived
    a.xǁRunǁof__mutmut_1: timeout
    b.x_g__mutmut_1: not checked
some other line
"""
SHOWN = {
    "a.x_f__mutmut_2": change("    return a + b", "    return a - b"),
    "a.x_f__mutmut_3": change('    log("Done")', '    log("XXDoneXX")'),
}
# The output of mutmut when the tests fail without a mutant, with its spinner.
FAILED = (
    "⠋ Generating mutants\r⠙ Generating mutants\n"
    "    done in 597ms (2 files mutated, 0 ignored, 0 unmodified)\n"
    "⠋ Running stats\r"
    "FAILED tests/test_a.py::test_one - AssertionError: assert 1 == 2\n"
    "FAILED tests/test_a.py::test_one - AssertionError: assert 1 == 2\n"
    "ERROR tests/test_b.py - ImportError: no module named b\n"
    "FAILED: Unable to force test failures\n"
    "failed to collect stats. runner returned 1\n"
)


def test_a_part_keeps_its_own_mutants_and_the_change_of_each_survivor() -> None:
    part = collect(RESULTS, "done\n", ["a.x_*", "a.xǁ*"], 0, (1, 2), SHOWN.__getitem__)

    assert part["part"] == 1
    assert part["parts"] == 2
    assert part["generated"] == 5
    assert part["results"] == {
        "a.x_f__mutmut_1": "killed",
        "a.x_f__mutmut_2": "survived",
        "a.x_f__mutmut_3": "survived",
        "a.xǁRunǁof__mutmut_1": "timeout",
    }
    assert part["survivors"] == [
        {
            "name": "a.x_f__mutmut_2",
            "kind": LOGIC,
            "diff": "-    return a + b\n+    return a - b",
        },
        {
            "name": "a.x_f__mutmut_3",
            "kind": TEXT,
            "diff": '-    log("Done")\n+    log("XXDoneXX")',
        },
    ]
    # Mutants ran, so nothing failed without them.
    assert part["failing"] == []
    assert part["last_words"] == []
    assert not part["empty"]


def test_a_part_without_names_keeps_every_mutant() -> None:
    part = collect(RESULTS, "", [], 124, (1, 1), SHOWN.__getitem__, workers=0)

    assert len(part["results"]) == 5
    assert part["status"] == 124


def test_a_part_names_the_tests_that_fail_without_any_mutant() -> None:
    results = "    a.x_f__mutmut_1: not checked\n"

    part = collect(results, FAILED, [], 1, (1, 1), SHOWN.__getitem__)

    assert part["failing"] == ["tests/test_a.py::test_one", "tests/test_b.py"]
    assert part["last_words"][0] == "⠙ Generating mutants"
    assert part["last_words"][-1] == "failed to collect stats. runner returned 1"


def test_a_part_without_mutants_is_empty() -> None:
    part = collect(
        "", f"AssertionError: {NOTHING_MATCHES}\n", ["c.x_*"], 1, (2, 2), str
    )

    assert part["empty"]
    assert Report.of([part]).silent == []


def test_the_last_words_and_the_failing_tests_of_mutmut() -> None:
    assert last_words("a\rb\nc\n") == ["b", "c"]
    # Parameters with spaces, a " - " and brackets of their own, as pytest prints
    # them; the message after the id may hold brackets too.
    workflow = "steps:\\n      - uses: a@b # v1\\n-False"
    assert failing_tests(
        "FAILED tests/x.py::t[1-2] - boom - again [3]\nERROR x\n"
        f"FAILED tests/x.py::t[{workflow}] - assert [1] == []\n"
        "ERROR tests/y.py - ImportError\nFAILED tests/x.py::t[[a] b]\n"
        "FAILED tests/x.py::t[unclosed - boom\n"
    ) == [
        "tests/x.py::t[1-2]",
        f"tests/x.py::t[{workflow}]",
        "tests/y.py",
        "tests/x.py::t[[a] b]",
        "tests/x.py::t[unclosed - boom",
    ]


# The output of the stats when pytest prints no short summary, as with -q twice: only
# the tracebacks of --tb=native name the test.
TRACEBACK = (
    "⠋ Running stats\r⠹ Running stats\n"
    "Traceback (most recent call last):\n"
    '  File "/home/runner/work/demo/demo/mutants/tests/test_templates.py", line 456, '
    "in test_the_tool_checkout\n"
    "    assert found == expected\n"
    '  File "/usr/lib/python3.12/site-packages/x.py", line 3, in helper\n'
    "AssertionError: assert {'/XXissue_assistant.pyXX'} == set()\n"
    '  File "D:\\a\\demo\\demo\\mutants\\tests\\test_b.py", line 9, in test_two\n'
    '  File "tests/test_c.py", line 1, in test_three\n'
    '  File "/home/runner/work/demo/demo/mutants/tests/test_templates.py", line 460, '
    "in test_the_tool_checkout\n"
    "1 failed, 1574 passed in 900.00s\n"
    "failed to collect stats. runner returned 1\n"
)


def test_the_tracebacks_name_the_failing_tests_without_a_summary() -> None:
    expected = [
        "tests/test_templates.py::test_the_tool_checkout",
        "tests/test_b.py::test_two",
        "tests/test_c.py::test_three",
    ]

    assert traceback_tests(TRACEBACK) == expected
    assert failing_tests(TRACEBACK) == expected
    # The short summary of pytest wins.
    assert failing_tests(TRACEBACK + "FAILED tests/test_d.py::test_four - x\n") == [
        "tests/test_d.py::test_four"
    ]
    assert traceback_tests("all passed\n") == []


def test_the_change_without_the_headers_of_mutmut_show() -> None:
    assert diff_of(SHOWN["a.x_f__mutmut_2"]) == "-    return a + b\n+    return a - b"
    assert diff_of("-a\n+b") == "-a\n+b"


def part_data(**fields: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "part": 1,
        "parts": 1,
        "status": 0,
        "empty": False,
        "generated": 0,
        "results": {},
        "survivors": [],
        "failing": [],
        "last_words": [],
    }
    data.update(fields)
    return data


def test_why_no_mutant_ran() -> None:
    failing = [f"tests/test_a.py::test_{number}" for number in range(MOST_FAILING + 2)]
    text = no_mutant_ran(part_data(failing=failing, last_words=["failed to collect"]))

    assert text.startswith("**The tests fail without any mutant.**")
    assert "- `tests/test_a.py::test_0`\n" in text
    assert f"- `tests/test_a.py::test_{MOST_FAILING}`" not in text
    assert "- and 2 more\n" in text
    assert "`@pytest.mark.mutation_unsafe`" in text
    assert "runs a copy of it in a folder of its own" in text
    assert "`cache_clear()`" in text
    assert text.endswith("```text\nfailed to collect\n```")
    assert no_mutant_ran(part_data()) == (
        "No mutant ran. The end of the output of mutmut:\n\n```text\n\n```"
    )


def test_the_annotation_of_a_part_without_a_mutant_names_the_failing_test() -> None:
    # The bot-health bot quotes it in its issue, in place of the exit code (#405).
    test = "tests/test_fixes.py::test_a_pin[100%]"

    assert no_mutant_ran_error(part_data(failing=[test])) == (
        "::error title=No mutant ran::The tests fail without any mutant: "
        "tests/test_fixes.py::test_a_pin[100%25]. A test that can't pass in the copy "
        "of mutmut, mutants/, gets the marker @pytest.mark.mutation_unsafe; the "
        "summary of the job says why."
    )
    assert "mutant: tests/a.py::one and 2 more. A test" in no_mutant_ran_error(
        part_data(failing=["tests/a.py::one", "tests/a.py::two", "tests/a.py::six"])
    )
    assert no_mutant_ran_error(part_data()) == (
        "::error title=No mutant ran::No mutant ran; the summary of the job has the "
        "end of the output of mutmut."
    )


# ---------------------------------------------------------------- the stats

STATS = {
    "tests_by_mangled_function_name": {"demo.x_add": ["tests/test_demo.py::test_add"]},
    "duration_by_test": {
        "tests/test_demo.py::test_add": 0.1,
        "tests/test_demo.py::test_other": 0.2,
    },
    "stats_time": 0.5,
}


def test_the_stats_that_mutmut_saved(tmp_path: Path) -> None:
    path = tmp_path / "mutmut-stats.json"
    assert read_stats(path) is None
    path.write_text("{", encoding="utf-8")
    assert read_stats(path) is None
    path.write_text("[]", encoding="utf-8")
    assert read_stats(path) is None
    path.write_text(json.dumps(STATS), encoding="utf-8")
    assert read_stats(path) == STATS


def test_the_summary_of_the_stats() -> None:
    text = stats_summary(STATS, f"AssertionError: {NOTHING_MATCHES}\n")

    assert text.startswith("### The stats of mutmut\n\n")
    assert "2 tests reach 1 functions" in text
    assert "Every part loads these stats" in text


def test_stats_that_fail_name_the_test_and_start_no_part() -> None:
    text = stats_summary(None, TRACEBACK)

    assert "No part runs." in text
    assert "**The tests fail without any mutant.**" in text
    assert "- `tests/test_templates.py::test_the_tool_checkout`\n" in text
    assert "looked for its mutants" not in text
    assert stopped(TRACEBACK)["last_words"][-1] == (
        "failed to collect stats. runner returned 1"
    )


def test_a_mutmut_that_looks_for_its_mutants_first_saves_no_stats() -> None:
    text = stats_summary(
        None, f"⠋ Generating mutants\nAssertionError: {NOTHING_MATCHES}\n"
    )

    assert "**mutmut looked for its mutants before it saved its stats.**" in text
    assert "No mutant ran." in text


def test_the_stats_from_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "stats.txt"
    output.write_text(TRACEBACK, encoding="utf-8", newline="")

    assert cli.main(["mutation", "stats", str(output)], root=tmp_path) == 1

    captured = capsys.readouterr()
    assert "- `tests/test_templates.py::test_the_tool_checkout`" in captured.out
    # The annotation, which the bot-health bot quotes, names the test.
    assert captured.err.startswith(
        "::error title=No mutant ran::The tests fail without any mutant: "
        "tests/test_templates.py::test_the_tool_checkout and 2 more."
    )
    files(tmp_path, {"mutants/mutmut-stats.json": json.dumps(STATS)})
    assert cli.main(["mutation", "stats", str(output)], root=tmp_path) == 0
    captured = capsys.readouterr()
    assert "2 tests reach 1 functions" in captured.out
    assert captured.err == ""


# ---------------------------------------------------------------- the whole run


def survivor(name: str, kind: str, diff: str = "-a\n+b") -> dict[str, Any]:
    return {"name": name, "kind": kind, "diff": diff}


def two_parts() -> list[dict[str, Any]]:
    return [
        part_data(
            part=2,
            parts=2,
            generated=6,
            results={
                "b.x_g__mutmut_1": "killed",
                "b.x_g__mutmut_2": "survived",
                "a.x_f__mutmut_9": "killed",
            },
            survivors=[survivor("b.x_g__mutmut_2", VALUE)],
        ),
        part_data(
            part=1,
            parts=2,
            generated=6,
            results={
                "a.x_f__mutmut_1": "killed",
                "a.x_f__mutmut_2": "survived",
                "a.x_f__mutmut_3": "survived",
                "a.x_f__mutmut_9": "survived",
                "a.xǁRunǁof__mutmut_1": "timeout",
            },
            survivors=[
                survivor("a.x_f__mutmut_2", LOGIC),
                survivor("a.x_f__mutmut_3", TEXT),
            ],
        ),
    ]


def test_the_parts_make_one_report() -> None:
    report = Report.of(two_parts())

    assert report.parts == 2
    assert [part["part"] for part in report.reported] == [1, 2]
    # A mutant that two parts ran counts once, as the first part found it.
    assert report.results["a.x_f__mutmut_9"] == "survived"
    assert (report.killed, report.survived, report.other) == (2, 4, 1)
    assert report.measured
    assert report.complete
    assert report.score == pytest.approx(100 * 2 / 6)
    # Only the survivors that change the logic count against the logic.
    assert report.logic_score == pytest.approx(100 * 2 / 3)
    assert report.by_function(LOGIC) == {"a.f": 1}
    assert report.data(RUN, NOW) == {
        "tool": "mutmut",
        "run": RUN,
        "date": "2026-10-24T03:00:00+00:00",
        "complete": True,
        "parts": 2,
        "killed": 2,
        "survived": 4,
        "other": 1,
        "score": 33.3,
        "logic_score": 66.7,
        "kinds": {LOGIC: 1, VALUE: 1, TEXT: 1},
        "logic_by_function": {"a.f": 1},
    }
    assert report.results_text().startswith(
        "    a.x_f__mutmut_1: killed\n    a.x_f__mutmut_2: survived\n"
    )


def test_a_run_with_a_gap_is_incomplete() -> None:
    first, second = two_parts()[1], two_parts()[0]

    missing = Report.of([first])
    assert missing.missing == [2]
    # The mutants of the missing part aren't counted twice as unknown.
    assert missing.unmatched == 0
    assert not missing.complete
    stopped = Report.of([{**first, "status": 124}, second])
    assert stopped.stopped
    assert not stopped.complete
    unmatched = Report.of([{**first, "generated": 9}, second])
    # The two parts ran 7 of the 9 mutants that mutmut made.
    assert unmatched.unmatched == 2
    assert not unmatched.complete
    silent = Report.of(
        [{**first, "results": {"a.x_f__mutmut_1": "not checked"}}, second]
    )
    assert [part["part"] for part in silent.silent] == [1]
    assert not silent.complete
    assert not Report.of([]).measured
    assert Report.of([]).score == 0


def test_the_summary_lists_the_logic_first() -> None:
    report = Report.of(
        [
            part_data(
                generated=6,
                results={
                    "a.x_f__mutmut_1": "killed",
                    "a.x_f__mutmut_2": "survived",
                    "a.x_f__mutmut_3": "survived",
                    "a.x_g__mutmut_1": "survived",
                    "a.x_h__mutmut_1": "survived",
                    "a.x_h__mutmut_2": "survived",
                },
                survivors=[
                    survivor("a.x_f__mutmut_2", LOGIC, "-    a + b\n+    a - b"),
                    survivor("a.x_f__mutmut_3", LOGIC, "-    1\n+    2"),
                    survivor("a.x_g__mutmut_1", LOGIC, "-    c\n+    d"),
                    survivor("a.x_h__mutmut_1", VALUE),
                    survivor("a.x_h__mutmut_2", TEXT),
                ],
            )
        ]
    )

    text = summary(report, report.data(RUN, NOW), None, most_diffs=2)

    assert text.startswith(
        "### Mutation tests (mutmut)\n\n**16.7 %** of the mutants were noticed by a "
        "test: 1 killed, 5 survived, 0 other.\n\nThe score of the logic is "
        "**25.0 %**: 3 of the survivors change what the code does, 1 pass None or "
        "leave out an argument, and 1 change only a text.\n"
    )
    assert "No complete run before this one to compare with." in text
    logic = text.index("#### 3 survivors change the logic")
    assert logic < text.index("#### 1 survivors pass None or leave out an argument")
    assert text.index("#### 1 survivors pass None") < text.index(
        "#### 1 survivors change only a text"
    )
    # The function with the most survivors first, each with its change while the
    # summary has room for it.
    assert text.index("<code>a.f</code>: 2") < text.index("<code>a.g</code>: 1")
    assert "```diff\n-    a + b\n+    a - b\n```" in text
    assert "```diff\n-    c\n+    d\n```" not in text
    assert "`a.x_g__mutmut_1`" in text
    assert "The changes of the other 1 are in `survivors.md`" in text
    assert "| `a.h` | 1 |" in text
    assert "`# pragma: no mutate`" in text
    assert text.endswith("\n")
    assert not text.endswith("\n\n")


def test_the_summary_shows_the_first_functions_of_a_table() -> None:
    report = Report.of(
        [
            part_data(
                results={
                    "a.x_f__mutmut_1": "killed",
                    "a.x_f__mutmut_2": "survived",
                    "a.x_g__mutmut_1": "survived",
                    "a.x_h__mutmut_1": "survived",
                },
                survivors=[
                    survivor("a.x_f__mutmut_2", TEXT),
                    survivor("a.x_g__mutmut_1", TEXT),
                    survivor("a.x_h__mutmut_1", TEXT),
                ],
            )
        ]
    )

    text = summary(report, report.data(RUN, NOW), None, most_rows=1)

    assert "#### 3 survivors change only a text" in text
    assert "| `a.f` | 1 |\n| 2 more functions | 2 |" in text
    assert "change the logic" not in text
    assert "#### 3 survivors pass None" not in text


def test_the_summary_leaves_out_the_kinds_without_survivors() -> None:
    report = Report.of(
        [
            part_data(
                results={"a.x_f__mutmut_1": "survived"},
                survivors=[survivor("a.x_f__mutmut_1", LOGIC)],
            )
        ]
    )

    text = summary(report, report.data(RUN, NOW), None)

    assert "#### 1 survivors change the logic" in text
    assert "pass None or leave out an argument\n" not in text
    assert "change only a text\n" not in text


def test_the_summary_of_a_run_that_measured_nothing() -> None:
    parts = two_parts()
    parts[1]["results"] = {"a.x_f__mutmut_1": "not checked"}
    parts[1]["failing"] = ["tests/test_a.py::test_one"]
    parts[0]["results"] = {}

    report = Report.of(parts)
    text = summary(report, report.data(RUN, NOW), None)

    assert text.startswith(
        "### Mutation tests (mutmut)\n\nNo mutant ran, in 2 parts.\n"
    )
    assert "Part 1 of 2: **The tests fail without any mutant.**" in text
    assert "Part 2 of 2: No mutant ran. The end of the output of mutmut:" in text
    assert "score of the logic" not in text


def test_the_summary_names_the_gaps_of_a_run() -> None:
    first = two_parts()[1]

    text = summary(Report.of([{**first, "status": 124}]), {}, None)

    assert "Part 2 of 2 sent no results: its job failed." in text
    assert "The run stopped at its time limit" in text
    assert "The run is incomplete, so it is compared with no other." in text
    unmatched = Report.of([{**first, "generated": 9}, two_parts()[0]])
    assert "2 mutants belong to no part of the plan" in summary(unmatched, {}, None)


def comparable(score: float, logic_score: float, **fields: Any) -> dict[str, Any]:
    return {
        "complete": True,
        "score": score,
        "logic_score": logic_score,
        "kinds": {LOGIC: 3, VALUE: 0, TEXT: 0},
        "logic_by_function": {"a.f": 2, "a.g": 1},
        "run": BEFORE,
        "date": "2026-10-17T03:00:00+00:00",
        **fields,
    }


def test_the_comparison_with_the_run_before() -> None:
    now = comparable(80.0, 90.0, run=RUN, date="2026-10-24T03:00:00+00:00")

    assert comparison(now, comparable(82.2, 96.0)) == (
        f"Since [the run of 2026-10-17]({BEFORE}): the score 82.2 % → 80.0 %, the "
        "score of the logic 96.0 % → 90.0 %."
    )
    assert comparison(now, {"complete": False}) == (
        "No complete run before this one to compare with."
    )
    assert comparison({"complete": True, "score": "x"}, None).startswith(
        "The run is incomplete"
    )


@pytest.mark.parametrize(
    ("now", "before", "fell"),
    [
        ((80.0, 96.0), (82.2, 96.0), True),
        ((82.2, 94.0), (82.2, 96.0), True),
        # Within the tolerance of a run that measures a little differently.
        ((81.8, 95.6), (82.2, 96.0), False),
        ((90.0, 99.0), (82.2, 96.0), False),
    ],
)
def test_a_drop_of_the_score_or_of_the_score_of_the_logic(
    now: tuple[float, float], before: tuple[float, float], fell: bool
) -> None:
    assert dropped(comparable(*now), comparable(*before)) is fell


def test_the_artifact_keeps_every_survivor_with_its_change() -> None:
    text = survivors_text(Report.of(two_parts()))

    assert text.startswith(
        "# The surviving mutants\n\n## Survivors that change the logic: 1"
    )
    assert "### `a.x_f__mutmut_2`\n\n```diff\n-a\n+b\n```" in text
    assert "## Survivors that change only a text: 1" in text


def test_the_parts_and_the_run_before_from_their_files(tmp_path: Path) -> None:
    folder = tmp_path / "parts"
    files(
        folder,
        {
            "part-1.json": json.dumps(part_data(part=1)),
            "nested/part-2.json": json.dumps(part_data(part=2)),
            "part-3.json": json.dumps([1]),
            "part-4.json": json.dumps({"results": []}),
            "other.json": json.dumps(part_data(part=5)),
        },
    )

    assert [part["part"] for part in read_parts(folder)] == [2, 1]
    assert read_parts(tmp_path / "none") == []
    assert read_previous(None) is None
    assert read_previous(tmp_path / "none.json") is None
    files(tmp_path, {"bad.json": "{", "list.json": "[]", "good.json": '{"score": 1}'})
    assert read_previous(tmp_path / "bad.json") is None
    assert read_previous(tmp_path / "list.json") is None
    assert read_previous(tmp_path / "good.json") == {"score": 1}


# ---------------------------------------------------------------- the issue


class FakeGitHub:
    """The issues of GitHub's API that the report uses, kept in memory."""

    def __init__(self) -> None:
        self.issues: dict[int, dict[str, Any]] = {}
        self.comments: dict[int, list[str]] = {}
        # GitHub refuses every request, as on a hiccup.
        self.down = False

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        if "--slurp" in arguments:
            return self.pages(arguments)
        method, path = arguments[3], arguments[4].removeprefix(f"repos/{REPO}")
        payload: Any = json.loads(body) if body else None
        status: int = 200
        data: Any = None
        if self.down:
            status, data = 502, {"message": "Bad Gateway"}
        elif path == "/issues?labels=maintenance&state=open&per_page=100":
            data = [
                dict(issue)
                for issue in self.issues.values()
                if issue["state"] == "open"
            ]
        elif path == "/issues":
            number = len(self.issues) + 1
            self.issues[number] = {**payload, "number": number, "state": "open"}
            status, data = 201, self.issues[number]
        elif match := re.fullmatch(r"/issues/(\d+)", path):
            self.issues[int(match[1])].update(payload)
        elif match := re.fullmatch(r"/issues/(\d+)/comments", path):
            self.comments.setdefault(int(match[1]), []).append(payload["body"])
            status = 201
        else:
            raise AssertionError(f"unexpected request {method} {path}")
        text = "" if data is None else json.dumps(data)
        return subprocess.CompletedProcess(
            arguments, 0, f"HTTP/2.0 {status} X\r\n\r\n{text}", ""
        )

    def pages(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Every page of the closed issues, the newest first, as GitHub lists them."""
        assert arguments[-1] == (
            f"repos/{REPO}/issues?labels=maintenance&state=closed&per_page=100"
        )
        closed = [
            dict(issue)
            for _, issue in sorted(self.issues.items(), reverse=True)
            if issue["state"] == "closed"
        ]
        pages = [closed[start : start + 100] for start in range(0, len(closed), 100)]
        return subprocess.CompletedProcess(arguments, 0, json.dumps(pages), "")

    def add(self, body: str, **fields: Any) -> int:
        number = len(self.issues) + 1
        self.issues[number] = {
            "number": number,
            "body": body,
            "state": "open",
            **fields,
        }
        return number


def test_a_drop_opens_one_issue() -> None:
    github = FakeGitHub()
    now = comparable(
        80.0,
        90.0,
        run=RUN,
        date="2026-10-24T03:00:00+00:00",
        kinds={LOGIC: 9},
        logic_by_function={"a.f": 5, "a.g": 1, "a.h": 2},
    )

    line = keep_issue(Api(github), REPO, now, comparable(82.2, 96.0))

    assert line == "The score dropped: opened #1."
    issue = github.issues[1]
    assert issue["title"] == TITLE
    assert issue["labels"] == ["maintenance"]
    body = issue["body"]
    assert (
        f"dropped in [the run of 2026-10-24]({RUN}), below that of [the run of 2026-10-17]({BEFORE})"
        in body
    )
    assert "| Score | 82.2 % | 80.0 % |" in body
    assert "| Score of the logic | 96.0 % | 90.0 % |" in body
    assert "| Survivors that change the logic | 3 | 9 |" in body
    # The functions that gained survivors of the logic, the most first.
    assert "| `a.f` | 3 |\n| `a.h` | 2 |\n" in body
    assert "`a.g`" not in body


def test_the_issue_follows_the_score_until_it_is_back() -> None:
    github = FakeGitHub()
    api = Api(github)
    before = comparable(82.2, 96.0)
    keep_issue(api, REPO, comparable(80.0, 90.0, run=RUN), before)

    # Still low, compared with the run before the drop, not with the last one.
    line = keep_issue(
        api, REPO, comparable(81.0, 96.0, run=RUN), comparable(80.0, 90.0)
    )
    assert line == "The score is still below that before the drop: updated #1."
    assert "| Score | 82.2 % | 81.0 % |" in github.issues[1]["body"]

    line = keep_issue(
        api, REPO, comparable(82.0, 96.0, run=RUN, date="2026-10-31"), None
    )
    assert line == "The score is back: closed #1."
    assert github.issues[1]["state"] == "closed"
    assert github.issues[1]["state_reason"] == "completed"
    assert github.comments[1] == [
        f"[The run of 2026-10-31]({RUN}) is back at the score of "
        f"[the run of 2026-10-17]({BEFORE}) before the drop: 82.0 %."
    ]


@pytest.mark.parametrize(
    "previous",
    [
        None,
        {"complete": False, "score": 99.0, "logic_score": 99.0},
        comparable(80.0, 90.0),
    ],
)
def test_no_issue_without_a_drop(previous: dict[str, Any] | None) -> None:
    github = FakeGitHub()

    line = keep_issue(Api(github), REPO, comparable(80.0, 90.0), previous)

    assert line == "The score didn't drop."
    assert github.issues == {}


def test_an_incomplete_run_leaves_the_issue_alone() -> None:
    github = FakeGitHub()

    line = keep_issue(Api(github), REPO, {"complete": False}, comparable(99.0, 99.0))

    assert line == "An incomplete run leaves the issue of the score as it is."
    assert github.issues == {}


def test_other_issues_are_no_issue_of_the_score() -> None:
    github = FakeGitHub()
    github.add("A pull request <!-- mutation-score {} -->", pull_request={})
    github.add("Another issue.")
    github.add("<!-- mutation-score {broken} -->")
    github.add("<!-- mutation-score [1] -->")
    github.add('<!-- mutation-score {"baseline": {"complete": false}} -->')

    line = keep_issue(Api(github), REPO, comparable(80.0, 90.0), comparable(82.2, 96.0))

    assert line == "The score dropped: opened #6."


def test_the_issue_keeps_the_first_functions_of_the_run_before() -> None:
    many = {f"a.f{number}": 1 for number in range(MOST_KEPT + 5)}
    body = issue_body(
        comparable(80.0, 90.0, logic_by_function={}, kinds=None),
        comparable(82.2, 96.0, logic_by_function=many, note="a--b"),
    )

    state = json.loads(
        re.search(r"<!-- mutation-score (\{.*\}) -->", body)[1]  # type: ignore[index]
    )
    assert len(state["baseline"]["logic_by_function"]) == MOST_KEPT
    # Two hyphens would end the comment of the marker.
    assert "a--b" not in body
    assert state["baseline"]["note"] == "a--b"
    assert "| Survivors that change the logic | 3 | 0 |" in body
    assert "The functions with more survivors" not in body
    # The latest run, which later runs compare with once a maintainer accepts it.
    assert state["latest"]["score"] == 80.0
    assert "To accept the lower score, close it as not planned" in body


def test_the_issue_names_no_function_that_only_its_marker_leaves_out() -> None:
    # 305 functions with survivors, the most first, of which the marker keeps 300.
    many = {f"a.f{number}": 400 - number for number in range(MOST_KEPT + 5)}
    now = comparable(80.0, 90.0, logic_by_function=many | {"a.f0": 401, "a.new": 1})
    before = comparable(82.2, 96.0, logic_by_function=many)

    body = issue_body(now, before)

    assert "| `a.f0` | 1 |\n| `a.new` | 1 |\n" in body
    assert body.count("\n| `") == 2
    # A later run compares with the functions of the marker: one that they lack had as
    # many survivors as the last of them at most.
    state = json.loads(
        re.search(r"<!-- mutation-score (\{.*\}) -->", body)[1]  # type: ignore[index]
    )
    again = issue_body(
        comparable(80.0, 90.0, logic_by_function=many | {"a.f304": 103}),
        state["baseline"],
    )
    assert "| `a.f304` | 2 |\n" in again
    assert again.count("\n| `") == 1


def weekly_runs(
    api: Api, scores: Sequence[tuple[float, float]]
) -> tuple[list[str], dict[str, Any]]:
    """keep_issue after each of a series of complete weekly runs, with the mark that
    the report gives each; the lines and the last run."""
    lines = []
    previous: dict[str, Any] | None = None
    for week, (score, logic) in enumerate(scores):
        now = comparable(
            score, logic, run=f"{BEFORE}{week}", date=f"2026-09-{week + 10}"
        )
        now["best"] = mutation.raised(mutation.best_of(previous), now)
        lines.append(keep_issue(api, REPO, now, previous))
        previous = now
    assert previous is not None
    return lines, previous


def test_a_slow_fall_adds_up_to_a_drop() -> None:
    # Each week 0.4 points below the week before, within the tolerance of a run, but
    # the third week is 0.8 points below the best: twenty such weeks lost eight points
    # without an issue when each run was compared only with the run before.
    github = FakeGitHub()

    lines, _ = weekly_runs(Api(github), [(90.0, 95.0), (89.6, 95.0), (89.2, 95.0)])

    assert lines == [
        "The score didn't drop.",
        "The score didn't drop.",
        "The score dropped: opened #1.",
    ]
    body = github.issues[1]["body"]
    assert f"below that of [the run of 2026-09-10]({BEFORE}0)" in body
    assert "| Score | 90.0 % | 89.2 % |" in body


def test_the_mark_follows_each_score_on_its_own() -> None:
    # The best score and the best score of the logic come from different runs: the
    # logic falls from the run of its own best.
    github = FakeGitHub()

    lines, last = weekly_runs(
        Api(github), [(90.0, 90.0), (91.0, 89.8), (91.0, 89.6), (90.8, 89.4)]
    )

    assert lines[-1] == "The score dropped: opened #1."
    # A run that reaches the best score again takes its place.
    assert last["best"]["score"]["run"] == f"{BEFORE}2"
    assert last["best"]["logic_score"]["run"] == f"{BEFORE}0"
    assert "| Score of the logic | 90.0 % | 89.4 % |" in github.issues[1]["body"]
    # A run keeps no mark or baseline of the runs before in its mark.
    assert "best" not in last["best"]["score"]


def test_a_maintainer_accepts_a_lower_score_by_closing_the_issue_as_not_planned() -> (
    None
):
    github = FakeGitHub()
    api = Api(github)
    lines, last = weekly_runs(api, [(90.0, 95.0), (85.0, 95.0)])
    assert lines[-1] == "The score dropped: opened #1."
    github.issues[1].update(state="closed", state_reason="not_planned")

    # The mark stays at 90, but the accepted 85 is what later runs compare with.
    now = comparable(84.8, 95.0, run=RUN, date="2026-09-24")
    now["best"] = mutation.raised(mutation.best_of(last), now)
    assert now["best"]["score"]["score"] == 90.0
    assert keep_issue(api, REPO, now, last) == "The score didn't drop."

    # A fall below the accepted score is a drop again, from the accepted score.
    lower = comparable(84.4, 95.0, run=RUN, date="2026-10-01")
    lower["best"] = mutation.raised(mutation.best_of(now), lower)
    assert keep_issue(api, REPO, lower, now) == "The score dropped: opened #2."
    assert "| Score | 85.0 % | 84.4 % |" in github.issues[2]["body"]


def test_an_accepted_score_counts_however_many_issues_closed_since() -> None:
    github = FakeGitHub()
    api = Api(github)
    _, last = weekly_runs(api, [(90.0, 95.0), (85.0, 95.0)])
    github.issues[1].update(state="closed", state_reason="not_planned")
    # The other bots close issues of the label every few days.
    for number in range(150):
        github.add(f"Issue {number} of another bot.", state="closed")

    now = comparable(85.0, 95.0, run=RUN, date="2026-12-20")
    now["best"] = mutation.raised(mutation.best_of(last), now)

    assert keep_issue(api, REPO, now, last) == "The score didn't drop."


def test_one_closure_accepts_the_fall_of_both_scores_from_marks_of_different_runs() -> (
    None
):
    # The best score comes from the second run, the best of the logic from the first;
    # the third run falls below both.
    github = FakeGitHub()
    api = Api(github)
    lines, last = weekly_runs(api, [(90.0, 95.0), (91.0, 94.8), (85.0, 90.0)])
    assert lines[-1] == "The score dropped: opened #1."
    # The issue keeps the runs of both marks; an update keeps them as well.
    again = comparable(85.0, 90.0, run=RUN, date="2026-09-20")
    again["best"] = mutation.raised(mutation.best_of(last), again)
    assert keep_issue(api, REPO, again, last).startswith("The score is still below")
    issue = mutation.open_issue_of(api, REPO)
    assert issue is not None
    assert [mark["run"] for mark in issue.marks] == [f"{BEFORE}1", f"{BEFORE}0"]
    github.issues[1].update(state="closed", state_reason="not_planned")

    now = comparable(85.0, 90.0, run=RUN, date="2026-09-24")
    now["best"] = mutation.raised(mutation.best_of(again), now)
    assert keep_issue(api, REPO, now, again) == "The score didn't drop."


def test_the_marks_of_an_issue_take_only_runs() -> None:
    assert mutation.marks_in({"marks": "run"}) == ()
    assert mutation.marks_in({"marks": [1, {"run": "x"}]}) == (
        {"run": "x", "date": ""},
    )
    assert mutation.fallen_marks(comparable(80.0, 90.0), None) == ()


def test_only_an_issue_of_a_drop_closed_as_not_planned_accepts_a_score() -> None:
    github = FakeGitHub()
    latest = comparable(85.0, 95.0, run=RUN)
    good = issue_body(latest, comparable(90.0, 95.0))
    closed = {"state": "closed", "state_reason": "not_planned"}
    github.add(good, pull_request={}, **closed)
    github.add(good, state="closed", state_reason="completed")
    github.add("Another issue.", **closed)
    github.add("<!-- mutation-score {broken} -->", **closed)
    github.add("<!-- mutation-score [1] -->", **closed)
    github.add('<!-- mutation-score {"baseline": {"complete": false}} -->', **closed)
    github.add(
        issue_body({**latest, "complete": False}, comparable(90.0, 95.0)), **closed
    )

    assert mutation.accepted_levels(Api(github), REPO) == {}
    github.add(issue_body(comparable(86.0, 95.0), comparable(90.0, 95.0)), **closed)
    github.add(good, **closed)
    # The newest issue of a run counts.
    levels = mutation.accepted_levels(Api(github), REPO)
    assert [level["score"] for level in levels.values()] == [85.0]


def test_the_high_water_mark_of_the_runs() -> None:
    run = comparable(80.0, 90.0)
    own = {"score": run, "logic_score": run}
    assert mutation.best_of(None) is None
    assert mutation.best_of({"complete": False}) is None
    # A run from before the mark is its own mark, also through an incomplete run.
    assert mutation.best_of(run) == own
    assert mutation.best_of({"complete": False, "baseline": run}) == own
    assert mutation.mark_in({"best": {"score": run}}) is None
    assert mutation.mark_in({"best": "x"}) is None
    assert mutation.best_of({**run, "best": own}) == own
    # An incomplete run keeps the mark, and the first complete run starts it.
    assert mutation.raised(own, {"complete": False}) == own
    assert mutation.raised(None, {"complete": False}) is None
    assert mutation.raised(None, {**run, "best": own}) == own
    # A run that reaches a score of the mark takes its place for that score.
    even = comparable(80.0, 89.0, run=RUN)
    assert mutation.raised(own, even) == {"score": even, "logic_score": run}


# ---------------------------------------------------------------- the command line


def test_a_part_from_the_command_line(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "show_mutant", SHOWN.__getitem__)
    files(tmp_path, {"results.txt": RESULTS, "run.txt": "done\n"})
    out = tmp_path / "part-1.json"
    arguments = ["mutation", "collect", str(tmp_path / "results.txt")]

    code = cli.main(
        [
            *arguments,
            str(tmp_path / "run.txt"),
            "--part",
            "1/2",
            "--patterns",
            "a.x_*\na.xǁ*",
            "--out",
            str(out),
        ],
    )

    assert code == 0
    assert capsys.readouterr().out == ""
    part = json.loads(out.read_text(encoding="utf-8"))
    assert (part["part"], part["parts"]) == (1, 2)
    assert len(part["survivors"]) == 2

    files(tmp_path, {"results.txt": "    a.x_f__mutmut_1: not checked\n"})
    code = cli.main(
        [
            *arguments,
            str(tmp_path / "missing.txt"),
            "--part",
            "1",
            "--status",
            "1",
            "--out",
            str(out),
        ],
    )

    assert code == 1
    captured = capsys.readouterr()
    assert "No mutant ran. The end of the output of mutmut:" in captured.out
    assert (
        captured.err
        == f"{no_mutant_ran_error(json.loads(out.read_text(encoding='utf-8')))}\n"
    )
    assert captured.err.startswith("::error title=No mutant ran::No mutant ran; ")


def test_mutmut_shows_a_survivor_on_the_python_that_has_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(
        tmp_path,
        {
            "modules/mutmut.py": "import sys\nprint('shown:', *sys.argv[1:])\n",
            # The folder of the project comes after the modules of Python.
            "mutmut.py": "print('the project')\n",
        },
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "modules"))
    monkeypatch.chdir(tmp_path)

    assert (
        cli.show_mutant("a.xǁRunǁof__mutmut_1") == "shown: show a.xǁRunǁof__mutmut_1\n"
    )


def report_of(
    folder: Path, parts: Sequence[dict[str, Any]], previous: Path | None
) -> tuple[int, dict[str, Any]]:
    """mutation report of these parts, with mutation.json of the run before."""
    found = folder / "parts"
    for part in parts:
        files(found, {f"part-{part['part']}.json": json.dumps(part)})
    out = folder / "mutation"
    arguments = ["mutation", "report", str(found), "--out", str(out), "--run", RUN]
    if previous is not None:
        arguments += ["--previous", str(previous)]
    code = cli.main(arguments)
    return code, json.loads((out / "mutation.json").read_text(encoding="utf-8"))


def test_the_report_from_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    previous = files(tmp_path, {"previous.json": json.dumps(comparable(90.0, 99.0))})
    github = FakeGitHub()
    out = tmp_path / "run/mutation"

    code, data = report_of(tmp_path / "run", two_parts(), previous / "previous.json")

    assert code == 0
    text = capsys.readouterr().out
    assert text.startswith("### Mutation tests (mutmut)\n\n**33.3 %**")
    assert data["score"] == 33.3
    assert data["run"] == RUN
    # A complete run is a baseline itself; it keeps what it compared with for the job
    # of the issue.
    assert "baseline" not in data
    assert json.loads((out / "previous.json").read_text(encoding="utf-8")) == (
        comparable(90.0, 99.0)
    )
    assert "a.x_f__mutmut_2: survived" in (out / "results.txt").read_text(
        encoding="utf-8"
    )
    assert (
        (out / "survivors.md").read_text(encoding="utf-8").startswith("# The surviving")
    )

    # The report writes nothing to GitHub: a job of its own keeps the issue.
    assert github.issues == {}
    issue = ["--repo", REPO, "mutation", "issue", str(out)]
    assert cli.main(issue, Api(github)) == 0
    assert capsys.readouterr().out == "The score dropped: opened #1.\n"
    github.down = True
    assert cli.main(issue, Api(github)) == 2
    assert "GitHub answered 502: Bad Gateway" in capsys.readouterr().err


def test_the_issue_needs_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--repo", REPO, "mutation", "issue", str(tmp_path)]) == 1
    assert "No mutation.json in" in capsys.readouterr().out


def test_a_drop_past_an_incomplete_run_still_shows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = files(tmp_path, {"first.json": json.dumps(comparable(90.0, 99.0))})

    # The second run lacks a part: it compares with no other and keeps the first.
    code, second = report_of(tmp_path / "second", two_parts()[:1], first / "first.json")
    assert code == 1
    assert second["complete"] is False
    assert second["baseline"] == comparable(90.0, 99.0)

    # The third compares with the first, through the second, and the issue opens.
    code, third = report_of(
        tmp_path / "third",
        two_parts(),
        tmp_path / "second/mutation/mutation.json",
    )
    assert code == 0
    assert third["complete"] is True
    assert "baseline" not in third
    assert f"Since [the run of 2026-10-17]({BEFORE})" in capsys.readouterr().out
    github = FakeGitHub()
    folder = str(tmp_path / "third/mutation")
    assert cli.main(["--repo", REPO, "mutation", "issue", folder], Api(github)) == 0
    assert capsys.readouterr().out == "The score dropped: opened #1.\n"


def test_the_report_carries_the_high_water_mark_forward(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, plain = report_of(tmp_path / "plain", two_parts(), None)
    score, logic = plain["score"], plain["logic_score"]
    # The run before was as good as this one, but a run before it was a point better.
    higher = comparable(score + 1.0, logic)
    before = {
        **comparable(score + 0.3, logic),
        "best": {"score": higher, "logic_score": comparable(score, logic - 1.0)},
    }
    first = files(tmp_path, {"first.json": json.dumps(before)})

    code, now = report_of(tmp_path / "now", two_parts(), first / "first.json")

    assert code == 0
    assert now["best"]["score"] == higher
    assert now["best"]["logic_score"]["score"] == score
    assert now["best"]["logic_score"]["run"] == RUN
    capsys.readouterr()
    github = FakeGitHub()
    folder = str(tmp_path / "now/mutation")
    assert cli.main(["--repo", REPO, "mutation", "issue", folder], Api(github)) == 0
    assert capsys.readouterr().out == "The score dropped: opened #1.\n"
    # The run of the mark is the run before the drop.
    marker = mutation.MARKER.search(github.issues[1]["body"])
    assert marker
    state = json.loads(marker[1])
    assert state["baseline"]["score"] == score + 1.0


def test_the_baseline_of_a_run() -> None:
    assert baseline_of(None) is None
    assert baseline_of({"complete": False}) is None
    assert baseline_of({"complete": False, "baseline": "x"}) is None
    assert baseline_of({"complete": False, "baseline": {"complete": False}}) is None
    assert baseline_of(comparable(1.0, 2.0)) == comparable(1.0, 2.0)
    kept = {"complete": False, "baseline": comparable(1.0, 2.0)}
    assert baseline_of(kept) == comparable(1.0, 2.0)


def test_a_report_without_results_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "mutation"

    code = cli.main(["mutation", "report", str(tmp_path / "none"), "--out", str(out)])

    assert code == 1
    assert "No mutant ran." in capsys.readouterr().out
    assert (
        json.loads((out / "mutation.json").read_text(encoding="utf-8"))["complete"]
        is False
    )
    files(tmp_path, {"broken/part-1.json": "{"})
    assert (
        cli.main(["mutation", "report", str(tmp_path / "broken"), "--out", str(out)])
        == 2
    )


# ---------------------------------------------------------------- Infection

# The end of the output of Infection 0.35, and its text log, of a project in ROOT_PHP.
ROOT_PHP = "/home/runner/work/app/app"
INFECTION_OUTPUT = """\
40 mutations were generated:
      30 mutants were killed by Test Framework
       1 mutants were caught by Static Analysis
       0 mutants were configured to be ignored
       2 mutants were not covered by tests
       5 covered mutants were not detected
       1 errors were encountered
       0 syntax errors were encountered
       1 time outs were encountered
       0 mutants required more time than configured

Metrics:
         Mutation Score Indicator (MSI): 82%
         Mutation Code Coverage: 95%
         Covered Code MSI: 86.84%
"""
INFECTION_LOG = f"""\
Escaped mutants:
================

1) {ROOT_PHP}/lib/Service/Sync.php:42    [M] GreaterThan [ID] 1a2b

--- Original
+++ New
@@ @@
-        if ($a > $b) {{
+        if ($a >= $b) {{

2) {ROOT_PHP}/lib/Db/Mapper.php:7    [M] Plus [ID] 3c4d

--- Original
+++ New
@@ @@
-        return $a + 1;
+        return $a - 1;

3) {ROOT_PHP}/lib/Service/Sync.php:50    [M] TrueValue [ID] 5e6f

4) other/Outside.php:3    [M] Minus [ID] 7a8b

Timed Out mutants:
==================

1) {ROOT_PHP}/lib/Service/Slow.php:9    [M] For_ [ID] 9c0d

Not Covered mutants:
====================

1) {ROOT_PHP}/lib/Service/Unused.php:3    [M] Plus [ID] 1e2f
"""


def test_the_counts_and_the_score_of_infection() -> None:
    counts = mutation.infection_counts(INFECTION_OUTPUT)
    assert counts["mutations were generated"] == 40
    assert counts["covered mutants were not detected"] == 5
    assert mutation.infection_score(INFECTION_OUTPUT) == 86.84
    # No score after an error, nor when Infection generated no mutant.
    assert mutation.infection_score('Class "OCP\\App" not found\n') is None
    assert (
        mutation.infection_score(
            INFECTION_OUTPUT.replace("40 mutations", "0 mutations")
        )
        is None
    )


def test_the_escaped_mutants_of_infection() -> None:
    found = mutation.escaped_mutants(INFECTION_LOG, ROOT_PHP + "/")
    # Only those of the section of the escaped, by their path from the root.
    assert found == [
        {"name": "lib/Service/Sync.php:42 GreaterThan", "file": "lib/Service/Sync.php"},
        {"name": "lib/Db/Mapper.php:7 Plus", "file": "lib/Db/Mapper.php"},
        {"name": "lib/Service/Sync.php:50 TrueValue", "file": "lib/Service/Sync.php"},
        {"name": "other/Outside.php:3 Minus", "file": "other/Outside.php"},
    ]
    # Without a root, the paths stay as Infection wrote them.
    assert mutation.escaped_mutants(INFECTION_LOG, "")[0]["file"] == (
        f"{ROOT_PHP}/lib/Service/Sync.php"
    )
    assert mutation.escaped_mutants("", ROOT_PHP) == []


def test_a_run_of_infection_as_mutation_json() -> None:
    data = mutation.infection_data(
        INFECTION_OUTPUT, INFECTION_LOG, root=ROOT_PHP, run=RUN, now=NOW, sample=False
    )
    assert data == {
        "tool": "infection",
        "run": RUN,
        "date": "2026-10-24T03:00:00+00:00",
        "complete": True,
        "parts": 1,
        # Killed by the tests and the static analysis, errors and time outs.
        "killed": 33,
        "survived": 5,
        "other": 2,
        "score": 86.84,
        "logic_score": 86.84,
        "kinds": {LOGIC: 5, VALUE: 0, TEXT: 0},
        # The files with escaped mutants, the most first.
        "logic_by_function": {
            "lib/Service/Sync.php": 2,
            "lib/Db/Mapper.php": 1,
            "other/Outside.php": 1,
        },
    }
    # The sample of a pull request, and a run without a score, are incomplete.
    sample = mutation.infection_data(
        INFECTION_OUTPUT, "", root="", run=RUN, now=NOW, sample=True
    )
    assert sample["complete"] is False
    assert sample["logic_by_function"] == {}
    broken = mutation.infection_data("", "", root="", run=RUN, now=NOW, sample=False)
    assert broken["complete"] is False
    assert broken["score"] == 0.0
    assert broken["other"] == 0


def test_the_summary_of_infection() -> None:
    now = mutation.infection_data(
        INFECTION_OUTPUT, "", root="", run=RUN, now=NOW, sample=False
    )
    before = {**now, "score": 90.0, "logic_score": 90.0, "run": BEFORE}
    text = mutation.infection_summary(now, before, measured=True, sample=False)
    assert text == (
        "### The score of Infection\n\n"
        "**86.8 %** of the mutants of the code that the tests run were caught: 33 "
        "caught, 5 escaped, 2 other.\n\n"
        f"Since [the run of 2026-10-24]({BEFORE}): the score 90.0 % → 86.8 %.\n"
    )
    assert mutation.infection_summary(now, None, measured=True, sample=True).endswith(
        "A pull request tries a sample of the files, which is compared with no other "
        "run.\n"
    )
    assert "Infection reported no score" in mutation.infection_summary(
        now, None, measured=False, sample=False
    )


def test_a_drop_of_infection_opens_one_issue() -> None:
    github = FakeGitHub()
    now = mutation.infection_data(
        INFECTION_OUTPUT, INFECTION_LOG, root=ROOT_PHP, run=RUN, now=NOW, sample=False
    )
    before = {
        **now,
        "score": 92.0,
        "logic_score": 92.0,
        "kinds": {LOGIC: 3, VALUE: 0, TEXT: 0},
        "logic_by_function": {"lib/Service/Sync.php": 1, "lib/Db/Mapper.php": 1},
        "run": BEFORE,
        "date": "2026-10-17T03:00:00+00:00",
    }

    assert keep_issue(Api(github), REPO, now, before) == (
        "The score dropped: opened #1."
    )

    body = github.issues[1]["body"]
    assert "more mutants of the code escape" in body
    assert "| Score | 92.0 % | 86.8 % |" in body
    assert "| Escaped mutants | 3 | 5 |" in body
    # Infection has no score of the logic of its own.
    assert "Score of the logic" not in body
    assert "The files with more escaped mutants than before:" in body
    assert "| `lib/Service/Sync.php` | 1 |\n| `other/Outside.php` | 1 |\n" in body
    assert "`ignore` of its mutator in `infection.json5`" in body
    assert "pragma" not in body
    # Back at the score: the issue closes.
    back = {**now, "score": 92.0, "logic_score": 92.0}
    assert keep_issue(Api(github), REPO, back, now) == "The score is back: closed #1."


def test_the_report_of_infection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = files(
        tmp_path / "parts",
        {
            "infection-output.log": INFECTION_OUTPUT,
            "infection.log": INFECTION_LOG,
            "infection-summary.log": "Total: 40\n",
        },
    )
    before = {
        **comparable(92.0, 92.0),
        "tool": "infection",
        "logic_by_function": {"lib/Service/Sync.php": 1},
    }
    previous = files(tmp_path, {"previous/mutation.json": json.dumps(before)})
    out = tmp_path / "mutation"
    arguments = ["mutation", "infection", str(logs), "--out", str(out), "--run", RUN]

    code = cli.main(
        [
            *arguments,
            "--root",
            ROOT_PHP,
            "--previous",
            str(previous / "previous/mutation.json"),
        ]
    )

    assert code == 0
    printed = capsys.readouterr().out
    assert printed.startswith("### The score of Infection\n")
    assert "the score 92.0 % → 86.8 %." in printed
    now = json.loads((out / "mutation.json").read_text(encoding="utf-8"))
    assert now["score"] == 86.84
    assert now["best"]["score"]["score"] == 92.0
    assert json.loads((out / "previous.json").read_text(encoding="utf-8")) == before
    # The logs stay in the artifact, for the dashboard and the escaped mutants.
    assert sorted(path.name for path in out.glob("*.log")) == [
        "infection-output.log",
        "infection-summary.log",
        "infection.log",
    ]
    # The issue of the drop, from the folder of the report.
    github = FakeGitHub()
    assert cli.main(["--repo", REPO, "mutation", "issue", str(out)], Api(github)) == 0
    assert capsys.readouterr().out == "The score dropped: opened #1.\n"


def test_a_report_of_infection_without_a_score_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "mutation"

    code = cli.main(
        ["mutation", "infection", str(tmp_path / "none"), "--out", str(out), "--sample"]
    )

    assert code == 1
    assert "Infection reported no score" in capsys.readouterr().out
    data = json.loads((out / "mutation.json").read_text(encoding="utf-8"))
    assert data["complete"] is False
    assert not (out / "previous.json").exists()


# ---------------------------------------------------------------- the mutants of a pull request

# The function of Dennis-Otto/issue-assistant#573, whose wrapped `not` mutmut 3.8.1
# writes without its parentheses, and what it generates: the copy of the original and
# the mutant that drops the `not`, which isn't Python.
MARKUP = '''class Searches:
    def comment_end(self, opening: int) -> int:
        """Where the comment ends, or -1."""
        start, found = self.comment
        if (
            not start
            <= opening
            <= (len(self.text) if found < 0 else found - 3)
        ):
            found = self.text.find("-->", opening)
        return found
'''
BROKEN = """class Searches:
    def xǁSearchesǁcomment_end__mutmut_orig(self, opening: int) -> int:
        start, found = self.comment
        return found

    def xǁSearchesǁcomment_end__mutmut_2(self, opening: int) -> int:
        start, found = self.comment
        if start
            <= opening
            <= (len(self.text) if found < 0 else found - 3):
            found = self.text.find("-->", opening)
        return found
"""
BROKEN_SPANS = {
    "xǁSearchesǁcomment_end__mutmut_orig": (2, 4),
    "xǁSearchesǁcomment_end__mutmut_2": (6, 12),
}
MUTANT = "issue_assistant.markup.xǁSearchesǁcomment_end__mutmut_2"
PYTHON_PROJECT = {
    ".python-version": "3.12\n",
    ".github/mutation-requirements.txt": "mutmut==3.8.1\n",
    "src/demo/__init__.py": "",
}


@dataclass(frozen=True)
class Span:
    """LineSpan of mutmut: 1-based and inclusive."""

    start: int
    end: int


@dataclass(frozen=True)
class Mutated:
    """MutatedFile of mutmut, as mutate_file_contents returns it."""

    code: str
    line_span_by_function_name: dict[str, Span]


def mutated(code: str, spans: dict[str, tuple[int, int]]) -> Mutated:
    return Mutated(code, {name: Span(*lines) for name, lines in spans.items()})


PROBED = mutated(
    "def x_probe__mutmut_orig(a):\n    return a + 1\n\n"
    "def x_probe__mutmut_1(a):\n    return a - 1\n",
    {"x_probe__mutmut_orig": (1, 2), "x_probe__mutmut_1": (4, 5)},
)
VALID = mutated("def x_f__mutmut_1():\n    return 2\n", {"x_f__mutmut_1": (1, 2)})


class Rejected(Exception):
    """ParserSyntaxError of libcst."""


@dataclass
class Settings:
    """The configuration of mutmut, with its should_mutate()."""

    excluded: Collection[str] = ()

    def should_mutate(self, path: Path) -> bool:
        return path.as_posix() not in self.excluded


def fake_mutmut(
    monkeypatch: pytest.MonkeyPatch,
    outputs: dict[str, Mutated | None],
    *,
    walked: Sequence[str] = (),
    excluded: Collection[str] = (),
    mutate: Any = None,
) -> list[str]:
    """mutmut's generator, which answers with the outputs by the path of each file and
    raises the error of libcst for None, its configuration and its walk of the source
    paths, with threads in place of processes. The paths that it mutated."""
    calls: list[str] = []

    def mutate_file_contents(
        filename: str,
        code: str,
        covered_lines: set[int] | None = None,
        coverage_excluded_lines: set[int] | None = None,
    ) -> Mutated:
        # As mutmut run calls it without mutate_only_covered_lines.
        assert covered_lines is None
        assert coverage_excluded_lines == set()
        calls.append(filename)
        found = {"probe.py": PROBED, **outputs}[filename]
        if found is None:
            raise Rejected("unsupported syntax")
        return found

    modules = {
        "mutmut": ModuleType("mutmut"),
        "mutmut.mutation": ModuleType("mutmut.mutation"),
        "mutmut.mutation.file_mutation": ModuleType("mutmut.mutation.file_mutation"),
        "mutmut.configuration": ModuleType("mutmut.configuration"),
        "mutmut.utils": ModuleType("mutmut.utils"),
        "mutmut.utils.file_utils": ModuleType("mutmut.utils.file_utils"),
        "libcst": ModuleType("libcst"),
    }
    modules["mutmut.mutation.file_mutation"].__dict__.update(
        mutate_file_contents=mutate or mutate_file_contents
    )
    modules["libcst"].__dict__.update(ParserSyntaxError=Rejected)
    modules["mutmut.configuration"].__dict__.update(config=lambda: Settings(excluded))
    # Paths of the system, as mutmut walks them: with backslashes on Windows.
    modules["mutmut.utils.file_utils"].__dict__.update(
        walk_source_files=lambda: iter(Path(path) for path in walked)
    )
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(mutation, "pool", ThreadPoolExecutor)
    return calls


def test_the_check_names_the_function_whose_mutant_is_no_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files(tmp_path, {"issue_assistant/markup.py": MARKUP})
    fake_mutmut(
        monkeypatch,
        {"issue_assistant/markup.py": mutated(BROKEN, BROKEN_SPANS)},
        walked=["issue_assistant/markup.py"],
    )

    assert cli.main(["mutation", "mutants"], root=tmp_path) == 1

    captured = capsys.readouterr()
    # The annotation on the def of the function, with the module, the function, the
    # mutant and the message of the parser.
    assert captured.err == (
        "::error file=issue_assistant/markup.py,line=2,title=mutmut writes invalid "
        "Python::mutmut writes invalid Python for Searches.comment_end of "
        f"issue_assistant.markup: its mutant {MUTANT} doesn't parse (expected ':'), "
        "so the weekly run of the mutation tests would stop before any mutant. Write "
        "the construct another way that means the same; the summary of the job shows "
        "the generated lines.\n"
    )
    # The summary shows the generated lines around the error, the line of it marked.
    assert captured.out.startswith("### mutmut writes invalid Python\n\n")
    assert (
        "- `Searches.comment_end` in `issue_assistant/markup.py`: the mutant "
        f"`{MUTANT}` doesn't parse, `expected ':'`.\n"
    ) in captured.out
    assert (
        "```text\n"
        "   5 |\n"
        "   6 |     def xǁSearchesǁcomment_end__mutmut_2(self, opening: int) -> int:\n"
        "   7 |         start, found = self.comment\n"
        ">  8 |         if start\n"
        "   9 |             <= opening\n"
        "  10 |             <= (len(self.text) if found < 0 else found - 3):\n"
        '  11 |             found = self.text.find("-->", opening)\n'
        "```\n"
    ) in captured.out


def test_valid_mutants_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files(tmp_path, {"demo/core.py": "def f():\n    return 1\n"})
    calls = fake_mutmut(monkeypatch, {"demo/core.py": VALID}, walked=["demo/core.py"])

    assert cli.main(["mutation", "mutants"], root=tmp_path) == 0

    captured = capsys.readouterr()
    assert captured.out == "mutmut writes valid Python for every mutant of 1 file.\n"
    assert captured.err == ""
    # The probe first, then the file.
    assert calls == ["probe.py", "demo/core.py"]


def test_the_check_names_every_file_whose_mutants_are_no_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # mutmut run stops at the first one; the check goes on to the end.
    names = ["issue_assistant/markup.py", "issue_assistant/other.py", "demo.py"]
    files(tmp_path, dict.fromkeys(names, MARKUP))
    broken = mutated(BROKEN, BROKEN_SPANS)
    fake_mutmut(
        monkeypatch,
        {names[0]: broken, names[1]: broken, names[2]: VALID},
        walked=names,
    )

    assert cli.main(["mutation", "mutants"], root=tmp_path) == 1

    captured = capsys.readouterr()
    assert captured.err.count("::error ") == 2
    assert "file=issue_assistant/markup.py,line=2," in captured.err
    assert "file=issue_assistant/other.py,line=2," in captured.err
    assert "`issue_assistant.other.xǁSearchesǁcomment_end__mutmut_2`" in captured.out
    assert f"`{MUTANT}`" in captured.out


def test_a_file_that_libcst_cant_read_is_left_as_mutmut_leaves_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # mutmut copies such a file without any mutant, with a warning only.
    files(tmp_path, {"demo/new.py": "match x:\n    case 1: pass\n"})
    fake_mutmut(monkeypatch, {"demo/new.py": None}, walked=["demo/new.py"])

    assert cli.main(["mutation", "mutants"], root=tmp_path) == 0

    assert capsys.readouterr().out == (
        "mutmut writes valid Python for every mutant of 1 file.\n"
    )


def test_the_check_takes_the_files_that_mutmut_mutates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Of the changed files those that mutmut's should_mutate() takes, by only_mutate
    # and do_not_mutate; a deleted file is gone from its walk.
    files(tmp_path, {"demo/a.py": "", "demo/b.py": "", "demo/c.py": ""})
    (tmp_path / "changed.txt").write_text(
        "demo/a.py\ndemo/b.py\ndemo/gone.py\n\nREADME.md\n", encoding="utf-8"
    )
    calls = fake_mutmut(
        monkeypatch,
        {"demo/a.py": VALID, "demo/b.py": VALID, "demo/c.py": VALID},
        walked=[str(Path("demo/a.py")), str(Path("demo/b.py")), "demo/c.py"],
        excluded=["demo/b.py"],
    )

    files_list = str(tmp_path / "changed.txt")
    assert cli.main(["mutation", "mutants", "--files", files_list], root=tmp_path) == 0

    assert calls == ["probe.py", "demo/a.py"]
    assert capsys.readouterr().out == (
        "mutmut writes valid Python for every mutant of 1 file.\n"
    )


def test_a_pull_request_whose_changes_mutmut_doesnt_mutate_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "changed.txt").write_text("demo/gone.py\n", encoding="utf-8")
    calls = fake_mutmut(monkeypatch, {}, walked=["demo/a.py"])

    files_list = str(tmp_path / "changed.txt")
    assert cli.main(["mutation", "mutants", "--files", files_list], root=tmp_path) == 0

    # The probe all the same, so that an update of mutmut can't pass unchecked.
    assert calls == ["probe.py"]
    assert capsys.readouterr().out == (
        "mutmut mutates none of the files that the pull request changes.\n"
    )


def test_every_file_of_mutmut_is_checked_without_a_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files(tmp_path, {"demo/a.py": "", "demo/b.py": ""})
    calls = fake_mutmut(
        monkeypatch,
        {"demo/a.py": VALID, "demo/b.py": VALID},
        walked=["demo/b.py", "demo/a.py"],
    )

    assert cli.main(["mutation", "mutants"], root=tmp_path) == 0

    assert sorted(calls) == ["demo/a.py", "demo/b.py", "probe.py"]
    assert capsys.readouterr().out == (
        "mutmut writes valid Python for every mutant of 2 files.\n"
    )


def unusable(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, detail: str, version: str
) -> None:
    """The check failed with the message of a generator that it can't call."""
    assert cli.main(["mutation", "mutants"], root=tmp_path) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(
        "::error title=mutmut's generator can't be called::The check calls the "
        f"generator of mutmut {version}, mutate_file_contents of "
        "mutmut.mutation.file_mutation, which isn't mutmut's public interface, and "
        "can't call it as it did: "
    )
    assert detail in captured.err
    # Never the code's fault.
    assert captured.err.endswith(
        ". That is no fault of the code: mutation mutants in blueprint/mutation.py of "
        "the blueprint must follow the new version of mutmut.\n"
    )


def broken_generators() -> dict[str, tuple[str, Any]]:
    """How an update of mutmut can break what the check calls, and what it says."""

    def two_arguments(filename: str, code: str) -> Mutated:
        return VALID

    def no_spans(
        filename: str, code: str, covered: Any = None, excluded: Any = None
    ) -> object:
        return SimpleNamespace(code="")

    def spans_elsewhere(
        filename: str, code: str, covered: Any = None, excluded: Any = None
    ) -> Mutated:
        # 0-based lines, say: the first mutant is no longer where its span says.
        return mutated(PROBED.code, {"x_probe__mutmut_1": (3, 4)})

    def no_mutant(
        filename: str, code: str, covered: Any = None, excluded: Any = None
    ) -> Mutated:
        return mutated("", {})

    return {
        "signature": ("TypeError: too many positional arguments", two_arguments),
        "result": ("AttributeError: ", no_spans),
        "spans": (
            "the generated function x_probe__mutmut_1 is not on the lines",
            spans_elsewhere,
        ),
        "nothing": (
            "x_probe__mutmut_1 is not on the lines that line_span_by_function_name names, []",
            no_mutant,
        ),
    }


@pytest.mark.parametrize("broken", broken_generators())
def test_a_generator_that_changed_fails_with_its_own_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    broken: str,
) -> None:
    detail, mutate = broken_generators()[broken]
    fake_mutmut(monkeypatch, {}, mutate=mutate)
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "9.0.0")

    unusable(capsys, tmp_path, detail, "9.0.0")


@pytest.mark.parametrize(
    "missing",
    [
        "mutmut.mutation.file_mutation",
        "libcst",
        "mutmut.configuration",
        "mutmut.utils.file_utils",
    ],
)
def test_a_generator_that_cant_be_imported_fails_with_its_own_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    fake_mutmut(monkeypatch, {})
    monkeypatch.setitem(sys.modules, missing, None)

    def not_installed(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", not_installed)

    unusable(
        capsys, tmp_path, f"ModuleNotFoundError: import of {missing}", "(not installed)"
    )


def test_a_generator_that_moved_fails_with_its_own_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_mutmut(monkeypatch, {})
    monkeypatch.delitem(
        sys.modules["mutmut.mutation.file_mutation"].__dict__, "mutate_file_contents"
    )
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "3.10.0")

    unusable(
        capsys,
        tmp_path,
        "AttributeError: module 'mutmut.mutation.file_mutation'",
        "3.10.0",
    )


def test_an_error_outside_any_mutant_names_the_file() -> None:
    # Such as in the code that mutmut puts between the functions: no function to name,
    # and the annotation on the first line of the file.
    error = SyntaxError("invalid syntax")
    error.lineno = None
    invalid = mutation.Invalid.of("src/demo/core.py", "x = 1\n", "x = (\n", {}, error)

    assert invalid.line == 1
    assert (invalid.function, invalid.mutant) == ("", "")
    assert invalid.excerpt == ("> 1 | x = (",)
    assert invalid.annotation().startswith(
        "::error file=src/demo/core.py,line=1,title=mutmut writes invalid Python::"
        "mutmut writes invalid Python for demo.core: its code with mutants doesn't "
        "parse (invalid syntax)"
    )
    assert invalid.summary()[0] == (
        "- `src/demo/core.py`: the code with mutants doesn't parse, `invalid syntax`."
    )


def test_a_mutant_of_a_function_that_the_source_hides_names_the_first_line() -> None:
    # A function that mutmut names but the source doesn't have, as after a decorator
    # that the estimate leaves out: the annotation goes to the first line.
    error = SyntaxError("expected ':'")
    error.lineno = 2
    invalid = mutation.Invalid.of(
        "demo,a.py",
        "x = 1\n",
        "def x_g__mutmut_1():\n    if a\n",
        {"x_g__mutmut_1": (1, 2)},
        error,
    )

    assert (invalid.line, invalid.function) == (1, "g")
    assert invalid.mutant == "demo,a.x_g__mutmut_1"
    # A comma of the path can't end the property of the workflow command.
    assert invalid.annotation().startswith("::error file=demo%2Ca.py,line=1,")


def test_the_check_runs_in_processes() -> None:
    # The mutants of a large project take minutes of CPU: one process for each CPU.
    with mutation.pool(1) as running:
        assert isinstance(running, ProcessPoolExecutor)


@pytest.mark.parametrize(("platform", "expected"), [("win32", 61), ("linux", 100)])
def test_the_processes_stay_below_the_limit_of_windows(
    monkeypatch: pytest.MonkeyPatch, platform: str, expected: int
) -> None:
    # ProcessPoolExecutor raises a ValueError above 61 processes on Windows.
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(mutation, "ProcessPoolExecutor", ThreadPoolExecutor)
    with mutation.pool(100) as running:
        assert isinstance(running, ThreadPoolExecutor)
        # The executor has no public attribute for the number of its workers.
        assert running._max_workers == expected


@pytest.mark.parametrize(
    ("entries", "changed", "expected"),
    [
        # A Nextcloud app has Infection, which counts a mutant that isn't PHP.
        ({"appinfo/info.xml": "<info/>"}, ["lib/A.php"], ("none", [])),
        # A project without the pin of mutmut has no mutation tests.
        ({".python-version": "3.12\n"}, ["src/demo/core.py"], ("none", [])),
        # Every file on a schedule and by hand.
        (PYTHON_PROJECT, None, ("every", [])),
        # A change of what mutmut reads besides the code.
        *(
            (PYTHON_PROJECT, ["README.md", name], ("every", []))
            for name in sorted(EVERY_FILE)
        ),
        # The changed files of the source paths.
        (
            PYTHON_PROJECT,
            [
                "src/demo/core.py",
                "src/demo/core.py",
                "tests/test_core.py",
                "src/x.txt",
                "srcs/a.py",
            ],
            ("files", ["src/demo/core.py"]),
        ),
        (PYTHON_PROJECT, ["README.md", "tests/test_core.py"], ("unchanged", [])),
        (PYTHON_PROJECT, [], ("unchanged", [])),
        # A file that the pull request deletes, or renames away, has no mutants left.
        (PYTHON_PROJECT, ["src/demo/gone.py"], ("unchanged", [])),
        # The source paths of the project's own configuration.
        (
            {
                **PYTHON_PROJECT,
                "pyproject.toml": '[tool.mutmut]\nsource_paths = ["./lib/"]\n',
            },
            ["lib/a.py", "src/demo/core.py"],
            ("files", ["lib/a.py"]),
        ),
        (
            {
                **PYTHON_PROJECT,
                "setup.cfg": "[mutmut]\nsource_paths=\n    lib\n    one.py\n",
            },
            [],
            ("unchanged", []),
        ),
        # A configuration without source paths leaves them to mutmut's guess: every
        # changed file of Python may be one of them.
        (
            {**PYTHON_PROJECT, "setup.cfg": "[mutmut]\ndo_not_mutate=\n    x.py\n"},
            ["lib/a.py", "tests/test_a.py", "README.md"],
            ("files", ["lib/a.py", "tests/test_a.py"]),
        ),
    ],
)
def test_the_changes_that_the_check_of_the_mutants_takes(
    tmp_path: Path,
    entries: dict[str, str],
    changed: list[str] | None,
    expected: tuple[str, list[str]],
) -> None:
    # Every changed file is there, but one that the pull request deletes.
    there = {name: "" for name in changed or [] if "gone" not in name}
    root = files(tmp_path, {**there, **entries})

    assert mutation.changes(root, changed) == expected


def test_a_project_with_a_configuration_checks_its_own_source_paths(
    tmp_path: Path,
) -> None:
    root = files(
        tmp_path,
        {
            **PYTHON_PROJECT,
            "setup.cfg": "[mutmut]\nsource_paths=\n    lib\n    one.py\n",
            "one.py": "",
            "lib/x/a.py": "",
            "src/demo/core.py": "",
        },
    )

    assert mutation.changes(root, ["one.py", "lib/x/a.py", "src/demo/core.py"]) == (
        "files",
        ["lib/x/a.py", "one.py"],
    )


def test_the_changes_go_into_the_output_of_the_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = files(tmp_path / "project", {**PYTHON_PROJECT, "src/demo/core.py": ""})
    changed = tmp_path / "changed.txt"
    changed.write_text("src/demo/core.py\nREADME.md\n", encoding="utf-8")
    out = tmp_path / "files.txt"

    arguments = ["mutation", "changes", "--changed", str(changed), "--out", str(out)]
    assert cli.main(arguments, root=root) == 0

    assert capsys.readouterr().out == "files\n"
    assert out.read_bytes() == b"src/demo/core.py\n"
    # Without a list every file, and without --out no file.
    assert cli.main(["mutation", "changes"], root=root) == 0
    assert capsys.readouterr().out == "every\n"
