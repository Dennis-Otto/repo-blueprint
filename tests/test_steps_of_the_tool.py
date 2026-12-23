"""Tests of the steps of the workflows that hand their work to blueprint.py: each asks
it for a command that it has, with the options of that command, and a step that does
nothing else fails when blueprint.py fails and shows what it said. A typo in an option,
or a pipe that hides an exit code, would otherwise show only once the workflow runs in
every repository. What the commands do is tested with their code."""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from shell import BASH
from workflow_steps import (
    CONTEXTS,
    ROOT,
    StepResult,
    job,
    recording,
    resolve,
    run_step,
    step_in,
    workflow,
)

from blueprint import cli

# blueprint.py as the steps start it, by a variable, a copy of it or its own path, and
# as their messages name it for a person, between \` and \`.
TOOL = re.compile(
    r"(?:\bpython3|/bin/python\")\s+"
    r"(?:\"\$(?:script|tool)\"|\"\$tool/blueprint\.py\"|(?:\.github/)?blueprint\.py)"
    r"\s+(?P<arguments>[^`\n]*)"
)
# Where the arguments of a command end in a line of bash that holds no quote any more.
END = re.compile(r"^(?:\d?[<>]|\||;|&|\)$)")
# A program other than the tool that a step may start, which this file doesn't run.
OTHER = re.compile(
    r"(?<![\w./-])(?:gh|git|curl|npm|composer|copier|docker|jq|bash|mutmut) |vendor/bin/"
)
TOOL_OF_A_REPOSITORY = r"python3 \S*blueprint\.py "
# The steps that go on without an answer of the tool, each with its reason.
GOES_ON = {
    # Without the list, the flaky-test bot runs every failed job once more.
    ("after-checks.yml", "Read the steps that can't pass when they run again"),
}


def code_of(script: str) -> str:
    """The script without its comments, and with the lines that a backslash continues
    joined."""
    lines = [line for line in script.splitlines() if not line.lstrip().startswith("#")]
    return "\n".join(lines).replace("\\\n", " ")


def steps_with_a_script() -> Iterator[tuple[str, str, str, str]]:
    """Each step of the workflows that runs a script: its workflow, its job, its name
    and the code."""
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for job_id, settings in workflow(path.name)["jobs"].items():
            for number, each in enumerate(settings.get("steps") or [], 1):
                if each.get("run"):
                    name = each.get("name") or each.get("id") or f"step {number}"
                    yield path.name, job_id, name, code_of(each["run"])


def words_of(line: str) -> list[str]:
    """The arguments of the tool in the rest of a line of bash, with 1 for each value
    that only the run knows, and without a list, which may be empty."""
    line = re.sub(r"\"\$\{\w+\[@\]\}\"", "", line.rstrip("\\"))
    line = re.sub(r"\s\d(?=>)", " ", line)
    # An option that only some runs have, with its value, such as ${A:+--after "$A"}.
    line = re.sub(r"\$\{\w+:\+([^}]*)\}", r"\1", line)
    # The inner command first, such as that of "$(date -u +%Y)".
    line = re.sub(r"\$\([^()]*\)", "1", line)
    line = re.sub(r"\$\{[^}]*\}|\$\w+", "1", line)
    lexer = shlex.shlex(line, posix=True, punctuation_chars="|&;<>()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    words = []
    for word in lexer:
        if END.match(word):
            break
        words.append(word)
    return words


def test_the_arguments_of_the_tool_end_where_its_command_ends() -> None:
    assert words_of('--repo "$R" fix run "$C" --keep "$T/fixes" >> "$S"') == (
        ["--repo", "1", "fix", "run", "1", "--keep", "1/fixes"]
    )
    assert words_of('next-branch "${only[@]}" --after "${A:-1}" | tee -a "$S"') == (
        ["next-branch", "--after", "1"]
    )
    assert words_of('look "$S" ${F:+--failed "$F"} --output "$O"') == (
        ["look", "1", "--failed", "1", "--output", "1"]
    )
    assert words_of('vex "$R" "$(date -u +%Y)" 2>&1 || status=$?') == ["vex", "1", "1"]
    assert words_of('screenshots parts "$kept")"') == ["screenshots", "parts", "1"]
    assert words_of("decisions --complete; then") == ["decisions", "--complete"]


ASKED = [
    pytest.param(match["arguments"], id=f"{name}-{job_id}-{step_name}"[:90])
    for name, job_id, step_name, code in steps_with_a_script()
    for match in TOOL.finditer(code)
]


def test_the_steps_of_the_tool_are_found() -> None:
    commands = {words_of(str(each.values[0]))[0] for each in ASKED}
    assert len(ASKED) > 90
    assert {"--repo", "coach", "fix", "screenshots", "site-check", "vex"} <= commands


@pytest.mark.parametrize("line", ASKED)
def test_every_step_asks_the_tool_for_a_command_that_it_has(
    line: str, capsys: pytest.CaptureFixture[str]
) -> None:
    words = words_of(line)
    try:
        cli.parser().parse_args(words)
    except SystemExit:
        said = capsys.readouterr().err
        # A value that only the run knows may be one of a few, and 1 is none of them.
        assert re.search(r"argument --\w[\w-]*: invalid choice: '1'", said), said


SIMPLE = [
    pytest.param(name, job_id, step_name, id=f"{name}-{job_id}-{step_name}"[:90])
    for name, job_id, step_name, code in steps_with_a_script()
    if len(TOOL.findall(code)) == 1
    and not OTHER.search(code)
    and "/bin/python" not in code
    and "\\`python3" not in code
    # The harness runs a step in a folder of the workspace, not in one of an expression.
    and "${{" not in step_in(job(name, job_id), step_name).get("working-directory", "")
    and (name, step_name) not in GOES_ON
]


def with_a_tool_that_ends(
    tmp_path: Path, name: str, job_id: str, step_name: str, code: int
) -> StepResult:
    """Runs the step with a blueprint.py that says why it ended with the code, and 1 for
    each value that only the run knows."""
    settings = job(name, job_id)
    declared: dict[str, Any] = {
        **(workflow(name).get("env") or {}),
        **(settings.get("env") or {}),
        **(step_in(settings, step_name).get("env") or {}),
    }
    contexts = {**CONTEXTS, "runner.temp": (tmp_path / "runner").as_posix()}
    return run_step(
        tmp_path,
        name,
        job_id,
        step_name,
        env={
            "GITHUB_EVENT_NAME": "push",
            **{
                variable: "1"
                for variable, value in declared.items()
                if resolve(value, contexts) is None
            },
        },
        stubs={
            "python3": recording("python3", f'echo "Why it ended." >&2; exit {code}')
        },
        files={".github/blueprint.py": ""},
    )


def test_the_steps_that_only_run_the_tool_are_found() -> None:
    names = {str(each.values[2]) for each in SIMPLE}
    assert len(SIMPLE) > 60
    assert {
        "Apply the settings as code",
        "Check the signature of every commit",
        "Close the alerts that osv-scanner.toml accepts",
        "Close the issues whose every fix makes no release",
        "Decide whether the engine writes a fix",
        "Bring the next pull request that waits for auto-merge up to date",
    } <= names


@pytest.mark.skipif(BASH is None, reason="the steps run in bash, Git Bash on Windows")
@pytest.mark.parametrize(("name", "job_id", "step_name"), SIMPLE)
def test_a_step_of_the_tool_fails_with_it_and_shows_what_it_said(
    tmp_path: Path, name: str, job_id: str, step_name: str
) -> None:
    works = with_a_tool_that_ends(tmp_path / "works", name, job_id, step_name, 0)

    assert works.returncode == 0, works.stdout + works.stderr
    # The copy that the blueprint keeps current in each repository.
    calls = [call for call in works.stubbed if re.match(TOOL_OF_A_REPOSITORY, call)]
    assert len(calls) == 1, works.stubbed

    fails = with_a_tool_that_ends(tmp_path / "fails", name, job_id, step_name, 3)

    assert fails.returncode != 0
    said = fails.stdout + fails.stderr + fails.summary
    assert "Why it ended." in said, "what the tool says of its failure is lost"
