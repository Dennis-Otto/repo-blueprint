"""Runs a step of a workflow as GitHub does, with a fake gh, for the tests of the bots.

A bot of the blueprint is mostly bash in the `run:` of a step: it deletes branches,
starts workflows, merges pull requests and comments. run_step() takes that script from
the parsed workflow and runs it in bash, with the options that GitHub runs it with, in
folders of the test for the workspace and $RUNNER_TEMP, and with the files of
$GITHUB_STEP_SUMMARY, $GITHUB_OUTPUT and $GITHUB_ENV. The variables of the step come
from its `env:`, those of the job and of the workflow: a value without an expression as
it is, one of a known context, such as `${{ github.repository }}`, as the test runner
sets it, and every other from the test, which fails without it. gh is
tests/fake_gh.py, which answers as the test planned and writes down every call, and
other commands can be stubs. acting_steps() finds the steps that change something on
GitHub, which tests/test_workflow_steps.py makes sure a test runs. parse(), job_in(),
step_in() and condition_of() give the tests a job, a step and the condition of either
from the parsed workflow, never from a slice of its text.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from shared import load_yaml
from shell import BASH, in_bash

from blueprint.github import API_VERSION_HEADER

ROOT = Path(__file__).parents[1]
FAKE_GH = Path(__file__).with_name("fake_gh.py")

# The values of the run that every step sees, as the runner sets them.
REPOSITORY = "o/r"
SHA = "abc1234def5678abc1234def5678abc1234def56"
RUN_ID = "5"
RUN_URL = f"https://github.com/{REPOSITORY}/actions/runs/{RUN_ID}"
TOKEN = "the-token"
CONTEXTS = {
    "github.repository": REPOSITORY,
    "github.repository_owner": REPOSITORY.split("/")[0],
    "github.sha": SHA,
    "github.run_id": RUN_ID,
    "github.server_url": "https://github.com",
    "github.token": TOKEN,
    "secrets.GITHUB_TOKEN": TOKEN,
}
EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
# The variables of the machine that are the runner's: the tests set their own.
RUNNER_VARIABLES = re.compile(r"(GITHUB|GH|RUNNER|ACTIONS)_\w*")

# The script of gh, which starts tests/fake_gh.py: with arguments as bash passed them,
# which Git Bash would otherwise turn into Windows paths when one starts with /.
GH = """#!/usr/bin/env bash
export MSYS2_ARG_CONV_EXCL='*'
exec "$FAKE_GH_PYTHON" -I -S -X utf8 "$FAKE_GH" "$@"
"""
# jq.exe, the jq of Windows, ends each line that it writes with CRLF, where the jq of
# the runners of GitHub, on Linux, ends it with LF. read and mapfile of bash keep the
# CR, so a step that took the lines of jq got each of them with a CR at its end on
# Windows (#676). There, a jq in front of that one runs it with --binary, which writes
# LF as on Linux; a stub of the test named jq still comes first.
JQ = shutil.which("jq")
JQ_AS_ON_LINUX = (
    {"jq": f'exec "{Path(JQ).as_posix()}" --binary "$@"\n'}
    if os.name == "nt" and JQ
    else {}
)


@dataclass(frozen=True)
class Answer:
    """How gh answers a call whose arguments, joined by spaces, match args in full:
    with out, err and code, with json through the filter of --jq, which needs jq, or
    with page, the status of an answer that is the page of a gateway, as in an outage.
    An answer with once answers one call, and a later answer the next. A call of gh api
    that fails prints the body of GitHub's answer too, as gh does (tests/fake_gh.py)."""

    args: str
    out: str = ""
    err: str = ""
    code: int = 0
    json: Any = None
    page: int = 0
    once: bool = False


# What the GitHub CLI prints when GitHub failed or gave no answer.
NO_ANSWERS = (
    "HTTP 503: Service Unavailable (https://api.github.com/repos/o/r)",
    "gh: Server Error (HTTP 500)",
    # The lookup of its address failed; gh tells it in words of its own.
    "error connecting to api.github.com\ncheck your internet connection or"
    " https://githubstatus.com",
    'Get "https://api.github.com/repos/o/r": dial tcp 140.82.121.6:443: i/o timeout',
    'Get "https://api.github.com/repos/o/r": context deadline exceeded',
    'Get "https://api.github.com/repos/o/r": net/http: TLS handshake timeout',
    'Get "https://api.github.com/repos/o/r": EOF',
    'Get "https://api.github.com/repos/o/r": unexpected EOF',
    "read tcp 10.1.0.4:39532->140.82.121.6:443: read: connection reset by peer",
    "dial tcp 140.82.121.6:443: connect: connection refused",
    "dial tcp 140.82.121.6:443: connect: network is unreachable",
    "dial tcp 140.82.121.6:443: connect: no route to host",
    "http2: server sent GOAWAY and closed the connection",
    "stream error: stream ID 3; INTERNAL_ERROR; received from peer",
    "gh: Something went wrong while executing your query. Please include `FC97` when"
    " reporting this issue.",
    # The page of a gateway in place of JSON, and one without a body: gh api --jq fails
    # on its first character, and gh pr merge and gh release view have words of their
    # own for it, where every other command says HTTP 502.
    "invalid character '<' looking for beginning of value",
    "unexpected end of JSON input",
    'non-200 OK status code: 502 Bad Gateway body: "<html></html>"',
)
# Answers of GitHub, which another try doesn't change.
REFUSALS = (
    "gh: Not Found (HTTP 404)",
    "HTTP 403: Resource not accessible by integration",
    "HTTP 422: Validation Failed",
    'non-200 OK status code: 401 Unauthorized body: "{}"',
    "invalid character in the name of a label",
    "no artifact matches any of the names or patterns provided",
    "run 5 cannot be rerun; This workflow is already running",
)


def exact(command: str, out: str = "", *, code: int = 0, err: str = "") -> Answer:
    """The answer to the call of gh with exactly these arguments, joined by spaces."""
    return Answer(re.escape(command), out, err, code)


@dataclass
class StepResult:
    """What a step did: its exit code and output, the calls of gh, each with what gh
    read for it by its option, such as --body-file, the calls of the stubs, and what
    it wrote to the files of the runner."""

    returncode: int
    stdout: str
    stderr: str
    calls: list[list[str]]
    read: list[dict[str, str]]
    stubbed: list[str]
    summary: str
    outputs: dict[str, str]
    exported: dict[str, str]
    workspace: Path
    runner_temp: Path = field(repr=False)

    @property
    def commands(self) -> list[str]:
        """The calls of gh, each as its arguments joined by spaces."""
        return [" ".join(call) for call in self.calls]

    def called(self, pattern: str) -> list[str]:
        """The calls of gh whose arguments, joined by spaces, start with a match."""
        return [command for command in self.commands if re.match(pattern, command)]

    def read_by(self, pattern: str, option: str) -> list[str]:
        """What gh read for the option, such as --body-file, in the calls that match."""
        return [
            read[option]
            for command, read in zip(self.commands, self.read, strict=True)
            if re.match(pattern, command) and option in read
        ]


@cache
def parse(text: str) -> dict[str, Any]:
    """A workflow parsed from its text, such as one that a test rendered or changed:
    the same object for the same text, which no test changes. A test reads a job, a
    permission or a condition from it, never from a slice of the text, which can hold
    a line of another job or of a comment."""
    data: dict[Any, Any] = load_yaml(text)
    # YAML 1.1, which PyYAML reads, takes the key on for true.
    if True in data:
        data["on"] = data.pop(True)
    return data


@cache
def _parsed(path: Path) -> dict[str, Any]:
    return parse(path.read_text(encoding="utf-8"))


def workflow(name: str, root: Path = ROOT) -> dict[str, Any]:
    """A workflow of .github/workflows, parsed; the same object for each test, which
    none changes."""
    return _parsed((root / ".github/workflows" / name).resolve())


def job_in(found: Mapping[str, Any] | str, job_id: str) -> dict[str, Any]:
    """A job of a workflow, parsed or as its text, by its id."""
    parsed = parse(found) if isinstance(found, str) else found
    jobs: dict[str, Any] = parsed["jobs"]
    assert job_id in jobs, f"the workflow has no job {job_id}, but {sorted(jobs)}"
    return dict(jobs[job_id])


def step_in(settings: Mapping[str, Any], step_name: str) -> dict[str, Any]:
    """A step of a parsed job, by its name or its id."""
    steps = settings.get("steps") or []
    for found in steps:
        if step_name in (found.get("name"), found.get("id")):
            return dict(found)
    names = [found.get("name") or found.get("id") for found in steps]
    raise AssertionError(f"the job has no step {step_name!r}, but {names}")


def condition_of(settings: Mapping[str, Any]) -> str:
    """The if of a job or a step on one line, as GitHub reads it, or "" without one."""
    return " ".join(str(settings.get("if", "")).split())


def job(name: str, job_id: str, root: Path = ROOT) -> dict[str, Any]:
    """A job of a workflow, by its id."""
    jobs: dict[str, Any] = workflow(name, root)["jobs"]
    assert job_id in jobs, f"{name} has no job {job_id}, but {sorted(jobs)}"
    return dict(jobs[job_id])


def step(name: str, job_id: str, step_name: str, root: Path = ROOT) -> dict[str, Any]:
    """A step of a job, by its name or its id."""
    try:
        return step_in(job(name, job_id, root), step_name)
    except AssertionError as error:
        raise AssertionError(f"{name}/{job_id}: {error}") from None


def resolve(value: object, contexts: Mapping[str, str]) -> str | None:
    """The value of a variable of env: as the runner sets it, or None while it has an
    expression whose context the test runner doesn't know."""
    text = str(value).lower() if isinstance(value, bool) else str(value)
    unknown = False

    def known(found: re.Match[str]) -> str:
        nonlocal unknown
        if found[1] in contexts:
            return contexts[found[1]]
        unknown = True
        return found[0]

    resolved = EXPRESSION.sub(known, text)
    return None if unknown else resolved


def commands_file(text: str) -> dict[str, str]:
    """The values of a file such as $GITHUB_OUTPUT: name=value, or name<<END, the lines
    of the value and END."""
    values: dict[str, str] = {}
    lines = iter(text.splitlines())
    for line in lines:
        if "<<" in line and ("=" not in line or line.index("<<") < line.index("=")):
            name, end = line.split("<<", 1)
            value = []
            for following in lines:
                if following == end:
                    break
                value.append(following)
            values[name] = "\n".join(value)
        elif "=" in line:
            name, value_of_line = line.split("=", 1)
            values[name] = value_of_line
    return values


def shell_options(
    name: str, job_id: str, found: Mapping[str, Any], root: Path = ROOT
) -> list[str]:
    """The options of bash for the step, as GitHub starts it: -e by default on Linux,
    and with pipefail and without the profile for `shell: bash`."""
    shell = found.get("shell") or (
        job(name, job_id, root).get("defaults", {}).get("run", {}).get("shell")
        or workflow(name, root).get("defaults", {}).get("run", {}).get("shell")
    )
    if shell is None:
        return ["-e"]
    assert shell == "bash", f"{name}/{job_id}: the tests run bash steps, not {shell}"
    return ["--noprofile", "--norc", "-e", "-o", "pipefail"]


def recording(name: str, then: str = "") -> str:
    """The text of a stub that writes its call down for StepResult.stubbed, then runs
    the bash of then."""
    return f'printf "%s\\n" "{name} $*" >> "$STUB_CALLS"\n{then}\n'


def run_step(
    tmp_path: Path,
    workflow_name: str,
    job_id: str,
    step_name: str,
    *,
    answers: Sequence[Answer] = (),
    env: Mapping[str, str] | None = None,
    stubs: Mapping[str, str] | None = None,
    files: Mapping[str, str] | None = None,
    root: Path = ROOT,
    workspace: Path | None = None,
) -> StepResult:
    """Runs the step of the job as GitHub does, in tmp_path: gh answers with answers,
    each stub, a name with the text of its bash, comes first on the PATH, as does a jq
    that writes LF on Windows too, and files are the files of the workspace by their
    paths, such as those that a checkout brings, or of $RUNNER_TEMP by a path that
    starts with it, such as those of a step before. The workspace is
    tmp_path/workspace, or the checkout of a repository that the test made, such as
    one with the history of a pull request."""
    assert BASH, "the steps run in bash, Git Bash on Windows"
    found = step(workflow_name, job_id, step_name, root)
    script = found.get("run")
    assert script, f"{step_name} runs no script"
    # GitHub puts the values of expressions into the script before it runs; the bots
    # hand them over as variables, which the tests set.
    assert "${{" not in script, f"{step_name} has an expression in its script"
    folders = {
        name: tmp_path / name for name in ("workspace", "runner", "stubs", "github")
    }
    if workspace is not None:
        folders["workspace"] = workspace
    for folder in folders.values():
        folder.mkdir(parents=True, exist_ok=True)
    for name, text in (files or {}).items():
        folder, inside = folders["workspace"], name
        if name.startswith("$RUNNER_TEMP/"):
            folder, inside = folders["runner"], name.removeprefix("$RUNNER_TEMP/")
        target = folder / inside
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    github = folders["github"]
    paths = {
        name: github / name
        for name in ("summary", "output", "env", "path", "calls", "stubbed", "used")
    }
    for empty in paths.values():
        empty.write_text("", encoding="utf-8")
    (github / "answers.json").write_text(
        json.dumps(
            [
                {
                    key: value
                    for key, value in asdict(answer).items()
                    if key != "json" or answer.json is not None
                }
                for answer in answers
            ]
        ),
        encoding="utf-8",
    )
    for name, text in {"gh": GH, **JQ_AS_ON_LINUX, **(stubs or {})}.items():
        stub = folders["stubs"] / name
        body = text if text.startswith("#!") else f"#!/usr/bin/env bash\n{text}"
        stub.write_text(body, encoding="utf-8", newline="\n")
        stub.chmod(0o755)
    (github / "step.sh").write_text(script, encoding="utf-8", newline="\n")

    runner_temp = folders["runner"].as_posix()
    contexts = {**CONTEXTS, "runner.temp": runner_temp}
    declared = {
        **workflow(workflow_name, root).get("env", {}),
        **job(workflow_name, job_id, root).get("env", {}),
        **found.get("env", {}),
    }
    given = dict(env or {})
    variables: dict[str, str] = {}
    for name, value in declared.items():
        resolved = resolve(value, contexts)
        if name in given:
            continue
        # A value that the script reads comes from the test; one of the job that
        # this step doesn't read is empty, as an expression without a value is.
        reads = re.search(rf"\$\{{?{name}\b", script)
        assert resolved is not None or not reads, (
            f"the test gives no value for {name}: {value}"
        )
        variables[name] = resolved or ""
    environment = {
        **{
            name: value
            for name, value in os.environ.items()
            if not RUNNER_VARIABLES.fullmatch(name)
        },
        "CI": "true",
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": REPOSITORY,
        "GITHUB_REPOSITORY_OWNER": REPOSITORY.split("/")[0],
        "GITHUB_SHA": SHA,
        "GITHUB_RUN_ID": RUN_ID,
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_WORKSPACE": folders["workspace"].as_posix(),
        "GITHUB_STEP_SUMMARY": paths["summary"].as_posix(),
        "GITHUB_OUTPUT": paths["output"].as_posix(),
        "GITHUB_ENV": paths["env"].as_posix(),
        "GITHUB_PATH": paths["path"].as_posix(),
        "RUNNER_TEMP": runner_temp,
        "RUNNER_OS": "Linux",
        "STUBS": folders["stubs"].as_posix(),
        "STUB_CALLS": paths["stubbed"].as_posix(),
        "FAKE_GH": FAKE_GH.as_posix(),
        "FAKE_GH_PYTHON": Path(sys.executable).as_posix(),
        "FAKE_GH_ANSWERS": (github / "answers.json").as_posix(),
        "FAKE_GH_LOG": paths["calls"].as_posix(),
        "FAKE_GH_USED": paths["used"].as_posix(),
        "FAKE_GH_VERSION": API_VERSION_HEADER,
        **variables,
        **given,
    }
    options = shell_options(workflow_name, job_id, found, root)
    # The output of the step goes into files, never into a pipe of the test. On Windows
    # such a pipe is one of Windows, which Git Bash shares with the programs of Windows
    # that the step starts, such as Python for the fake gh, and a write of bash into it
    # once broke there: bash ended at once by SIGPIPE, with code 141 and without a word
    # of the steps after it (#868). A write into a file can't break that way.
    written = {name: github / f"{name}.txt" for name in ("stdout", "stderr")}
    with (
        written["stdout"].open("wb") as stdout,
        written["stderr"].open("wb") as stderr,
    ):
        returncode = subprocess.run(
            in_bash(*options, (github / "step.sh").as_posix()),
            cwd=folders["workspace"] / found.get("working-directory", "."),
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            timeout=120,
            check=False,
        ).returncode
    output = {name: path.read_text(encoding="utf-8") for name, path in written.items()}
    logged = [
        json.loads(line)
        for line in paths["calls"].read_text(encoding="utf-8").splitlines()
    ]
    return StepResult(
        returncode=returncode,
        stdout=output["stdout"],
        stderr=output["stderr"],
        calls=[call["args"] for call in logged],
        read=[call["read"] for call in logged],
        stubbed=paths["stubbed"].read_text(encoding="utf-8").splitlines(),
        summary=paths["summary"].read_text(encoding="utf-8"),
        outputs=commands_file(paths["output"].read_text(encoding="utf-8")),
        exported=commands_file(paths["env"].read_text(encoding="utf-8")),
        workspace=folders["workspace"],
        runner_temp=folders["runner"],
    )


# What a command of a step changes on GitHub, by the pattern that finds it in the
# script, with the lines that a backslash continues joined.
ACTS = {
    "merges": r"\bgh pr merge\b",
    "comments": r"\bgh (?:pr|issue) comment\b|\bgh (?:pr|issue) close\b.*--comment\b",
    "deletes": (
        r"\bgh (?:release|cache|label|run|repo|issue|secret|variable) delete\b"
        r"|(?:--method[= ]?|(?<!\S)-X ?)DELETE\b|--delete-branch\b"
        r"|\bgit(?:\s+-[cC]\s+\S+)*\s+push\b.*(?:--delete\b|\s:\S)"
    ),
    "dispatches": r"\bgh workflow run\b|\bgh run rerun\b|/dispatches\b",
    "opens": r"\bgh (?:pr|issue|release|label) create\b|\bgh (?:pr|issue) reopen\b",
    "closes": r"\bgh (?:pr|issue) close\b",
    "cancels": r"\bgh run cancel\b",
    "edits": (
        r"\bgh (?:pr|issue|release|label|repo) edit\b|\bgh release upload\b"
        r"|\bgh pr (?:update-branch|ready|review)\b"
        r"|\bgh (?:pr|issue) (?:lock|unlock)\b|\bgh issue transfer\b"
        r"|\bgh (?:secret|variable) set\b|\bgh workflow (?:enable|disable)\b"
    ),
    "writes": r"(?:--method[= ]?|(?<!\S)-X ?)(?:POST|PATCH|PUT)\b",
    "pushes": r"\bgit(?:\s+-[cC]\s+\S+)*\s+push\b",
}
# gh takes the method of the API in any case.
IGNORING_CASE = {"deletes", "writes"}
# A call of the API with fields and no method is a POST: a write, other than a query
# of GraphQL.
FIELDS = re.compile(
    r"\bgh api\b(?!.*(?:--method\b|(?<!\S)-X))"
    r"(?=.*\s(?:-[fF]|--field|--raw-field|--input)\s)"
)
QUERY = re.compile(r"""\bgh api(?: --header \S+)? graphql\b.*\bquery=["']?query\b""")


def acts_of(script: str) -> list[str]:
    """What the commands of a script change on GitHub, by the names of ACTS."""
    lines = script.replace("\\\n", " ").splitlines()
    acts = {
        act
        for line in lines
        if not line.lstrip().startswith("#")
        for act, pattern in ACTS.items()
        if re.search(pattern, line, re.IGNORECASE if act in IGNORING_CASE else 0)
    }
    for line in lines:
        if line.lstrip().startswith("#"):
            continue
        if FIELDS.search(line) and not QUERY.search(line):
            acts.add("writes")
    return sorted(acts)


def acting_steps(root: Path = ROOT) -> dict[tuple[str, str, str], list[str]]:
    """The steps of the workflows that change something on GitHub, by the workflow,
    the job and the name of the step, each with what it changes."""
    found = {}
    for path in sorted((root / ".github/workflows").glob("*.yml")):
        for job_id, settings in (workflow(path.name, root).get("jobs") or {}).items():
            for each in settings.get("steps") or []:
                acts = acts_of(each.get("run") or "")
                if acts:
                    found[(path.name, job_id, each.get("name") or each["id"])] = acts
    return found


# A call of the API that doesn't ask right after `gh api` for the version of the API,
# with the variable that the environment of its step sets (decision 0125).
UNVERSIONED = re.compile(r'\bgh api\b(?! --header "\$API_VERSION_HEADER")')


def api_calls(found: Mapping[str, Any]) -> list[tuple[str, str, str | None]]:
    """Each line of a script of the parsed workflow that calls gh api, with its job and
    step and the version of the API that the environment of that step sets, if any.
    A comment calls nothing."""
    calls = []
    for job_id, settings in (found.get("jobs") or {}).items():
        for number, each in enumerate(settings.get("steps") or [], 1):
            env = {
                **(found.get("env") or {}),
                **(settings.get("env") or {}),
                **(each.get("env") or {}),
            }
            where = f"{job_id}: {each.get('name') or f'step {number}'}"
            calls += [
                (where, line.strip(), env.get("API_VERSION_HEADER"))
                for line in (each.get("run") or "").splitlines()
                if not line.lstrip().startswith("#") and re.search(r"\bgh api\b", line)
            ]
    return calls


def calls_without_the_version(found: Mapping[str, Any]) -> list[str]:
    """Each call of gh api of the parsed workflow that doesn't ask for the version of
    the API of blueprint/github.py, by its job and step, and why."""
    problems = []
    for where, line, version in api_calls(found):
        if version != API_VERSION_HEADER:
            problems.append(f"{where}: API_VERSION_HEADER is {version!r}: {line}")
        elif UNVERSIONED.search(line):
            problems.append(f"{where}: {line}")
    return problems
