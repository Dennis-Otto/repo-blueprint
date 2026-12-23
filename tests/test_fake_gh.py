"""The fake gh of the tests, tests/fake_gh.py, against the real one, and what the steps
ask of the real one.

What the fake gh says decides what the tests of the bots can prove: for months, it
printed nothing for an error of the API, where gh prints the body of GitHub's answer
also with --jq, and the steps that took that JSON for an answer passed their tests. So
the same calls go to both here. The real gh gets the answers of a small server on this
machine, never those of GitHub, through HTTP_PROXY: gh asks the host github.localhost
without TLS, as GitHub's own developers do. Without a gh as current as that of the
runners, these tests are skipped, as on a machine without the GitHub CLI."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fake_gh import GUARDED_SINCE, NAMES, PAGE, body_of
from workflow_steps import FAKE_GH, ROOT, RUNNER_VARIABLES, Answer, workflow

from blueprint.github import API_VERSION_HEADER

GH = shutil.which("gh")
WITH_JQ = pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq")
HOST = "github.localhost"


def version_of(gh: str | None) -> tuple[int, ...]:
    """The version of the GitHub CLI, such as (2, 103, 3), or () without one."""
    if gh is None:
        return ()
    said = subprocess.run(
        [gh, "--version"], capture_output=True, encoding="utf-8", check=False
    ).stdout
    found = re.search(r"gh version (\d+)\.(\d+)\.(\d+)", said)
    return tuple(map(int, found.groups())) if found else ()


WITH_GH = pytest.mark.skipif(
    version_of(GH) < GUARDED_SINCE,
    reason="needs a GitHub CLI as current as that of the runners",
)


@dataclass(frozen=True)
class Said:
    """What a gh printed for a call, and its exit code."""

    out: str
    err: str
    code: int


class GitHub(ThreadingHTTPServer):
    """What GitHub answers to each request: data as JSON, a list of it in the pages of
    the API with the link to the next one, or an error with its body, or, with page, the
    page of a gateway."""

    data: Any = None
    status = 200
    page = False
    daemon_threads = True

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server: GitHub

    def answer(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        github, kind, link = self.server, "application/json; charset=utf-8", ""
        named = f"{github.status} {NAMES.get(github.status, 'OK')}"
        if github.page:
            kind = "text/html; charset=utf-8"
            text = f"<html><body><h1>{named}</h1></body></html>\n"
        elif github.status >= 400:
            text = body_of(github.status, "")
        else:
            data, link = self.page_of(github.data)
            text = json.dumps(data)
        body = text.encode()
        self.send_response(github.status, NAMES.get(github.status, "OK"))
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        if link:
            self.send_header("Link", link)
        self.end_headers()
        self.wfile.write(body)

    def page_of(self, data: Any) -> tuple[Any, str]:
        """The page of the list that the address asks for, and the link to the next."""
        query = parse_qs(urlsplit(self.path).query)
        asked = {name: int(value[0]) for name, value in query.items()}
        size, number = min(asked.get("per_page", 30), 100), asked.get("page", 1)
        name = (
            next(iter(data.keys() - {"total_count"})) if "total_count" in data else ""
        )
        items = data[name] if name else data
        if not isinstance(items, list):
            return data, ""
        part = items[(number - 1) * size : number * size]
        # As GitHub does, it names the list by an address of its own, not by the one asked.
        link = (
            f"<http://api.{HOST}/repositories/1/list?per_page={size}&page={number + 1}>;"
            ' rel="next"'
            if number * size < len(items)
            else ""
        )
        return ({**data, name: part} if name else part), link

    do_GET = do_POST = do_PATCH = do_DELETE = answer

    def log_message(self, format: str, *arguments: Any) -> None:
        """Nothing: the output of a test is that of gh."""


@pytest.fixture
def github() -> Iterator[GitHub]:
    with GitHub(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield server
        server.shutdown()
        thread.join()


def real(tmp_path: Path, github: GitHub, arguments: Sequence[str]) -> Said:
    """What the real gh says, which reaches only the server, without the sign-in and
    the settings of this machine."""
    assert GH
    environment = {
        name: value
        for name, value in os.environ.items()
        if not RUNNER_VARIABLES.fullmatch(name)
        and name.upper() not in ("HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "HTTP_PROXY")
    }
    done = subprocess.run(
        [GH, *arguments],
        cwd=tmp_path,
        env={
            **environment,
            "HTTP_PROXY": github.address,
            "GH_HOST": HOST,
            "GH_ENTERPRISE_TOKEN": "no-token",
            "GH_CONFIG_DIR": str(tmp_path / "settings"),
            "GH_NO_UPDATE_NOTIFIER": "1",
            "GH_PROMPT_DISABLED": "1",
            "GH_TELEMETRY": "0",
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        check=False,
    )
    return Said(done.stdout.decode(), done.stderr.decode(), done.returncode)


def fake(
    tmp_path: Path,
    arguments: Sequence[str],
    *answers: Answer,
    env: Mapping[str, str] | None = None,
) -> Said:
    """What the fake gh says, with these answers planned."""
    files = {name: tmp_path / name for name in ("answers", "log", "used")}
    files["answers"].write_text(
        json.dumps(
            [
                {
                    key: value
                    for key, value in asdict(answer).items()
                    if key != "json" or value is not None
                }
                for answer in answers
            ]
        ),
        encoding="utf-8",
    )
    files["used"].touch()
    done = subprocess.run(
        [sys.executable, str(FAKE_GH), *arguments],
        env={
            **os.environ,
            **{f"FAKE_GH_{name.upper()}": str(path) for name, path in files.items()},
            "FAKE_GH_VERSION": API_VERSION_HEADER,
            **(env or {}),
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        check=False,
    )
    return Said(done.stdout.decode(), done.stderr.decode(), done.returncode)


def api(*words: str) -> list[str]:
    return ["api", "--header", API_VERSION_HEADER, *words]


def without_an_address(said: Said) -> Said:
    """What gh said without the address that it asked, which is another one here."""
    return Said(
        said.out, re.sub(r"\(https?://[^)]*\)", "(address)", said.err), said.code
    )


# An error of the API, by its status alone in the answer that a test plans.


@WITH_GH
@pytest.mark.parametrize("status", [404, 403, 422, 429, 502])
@pytest.mark.parametrize(
    "more", [[], ["--jq", ".object.sha"], ["--silent"]], ids=["raw", "jq", "silent"]
)
def test_an_error_of_the_api_comes_with_its_body_as_from_gh(
    tmp_path: Path, github: GitHub, status: int, more: list[str]
) -> None:
    github.status = status
    call = api("repos/o/r/git/ref/heads/x", *more)
    planned = Answer(r"api .*", err=f"gh: {NAMES[status]} (HTTP {status})\n", code=1)

    said = real(tmp_path, github, call)

    assert fake(tmp_path, call, planned) == said
    # Also through --jq, so that a step finds JSON in what it asked for.
    assert bool(said.out) == (more != ["--silent"])


def test_a_call_of_the_api_that_only_fails_finds_nothing_there(tmp_path: Path) -> None:
    said = fake(tmp_path, api("repos/o/r/x"), Answer(r"api .*", code=1))

    assert said == Said(body_of(404, ""), "gh: Not Found (HTTP 404)\n", 1)
    # A command that asks for no address of the API says what the test planned, and an
    # answer with a body of its own keeps it.
    view = fake(tmp_path, ["pr", "view", "1"], Answer(r"pr .*", err="no\n", code=1))
    assert view == Said("", "no\n", 1)
    own = Answer(r"api .*", "{}", "gh: Not Found (HTTP 404)\n", 1)
    assert fake(tmp_path, api("x"), own).out == "{}"
    # Without an answer of GitHub, there is no body either.
    lost = Answer(r"api .*", err="error connecting to api.github.com\n", code=1)
    assert fake(tmp_path, api("x"), lost).out == ""


# The page of a gateway.


@WITH_GH
@pytest.mark.parametrize(
    "arguments",
    [
        api("repos/o/r"),
        api("repos/o/r", "--jq", ".id"),
        api("repos/o/r", "--silent"),
        api("graphql", "-f", "query=query { viewer { login } }", "--jq", ".data"),
        ["pr", "merge", "3", "--squash", "--repo", f"{HOST}/o/r"],
        ["pr", "view", "3", "--json", "state", "--repo", f"{HOST}/o/r"],
        ["pr", "edit", "3", "--add-label", "bug", "--repo", f"{HOST}/o/r"],
        ["pr", "comment", "3", "--body", "Text", "--repo", f"{HOST}/o/r"],
        ["issue", "list", "--json", "number", "--repo", f"{HOST}/o/r"],
        ["issue", "close", "3", "--repo", f"{HOST}/o/r"],
        ["release", "view", "--json", "tagName", "--repo", f"{HOST}/o/r"],
        ["release", "list", "--json", "tagName", "--repo", f"{HOST}/o/r"],
        ["workflow", "run", "x.yml", "--ref", "main", "--repo", f"{HOST}/o/r"],
    ],
    ids=lambda arguments: " ".join(
        word for word in arguments[:6] if "-" not in word and HOST not in word
    ),
)
def test_the_page_of_a_gateway_fails_as_it_fails_gh(
    tmp_path: Path, github: GitHub, arguments: list[str]
) -> None:
    github.status, github.page = 502, True

    said = without_an_address(real(tmp_path, github, arguments))

    planned = Answer(r".*", page=502)
    assert without_an_address(fake(tmp_path, arguments, planned)) == said
    assert said.code == 1


@WITH_GH
def test_the_release_of_a_tag_fails_with_one_of_two_errors(
    tmp_path: Path, github: GitHub
) -> None:
    github.status, github.page = 502, True
    call = ["release", "view", "v1", "--json", "tagName", "--repo", f"{HOST}/o/r"]

    said = without_an_address(real(tmp_path, github, call))

    planned = fake(tmp_path, call, Answer(r".*", page=502))
    assert planned.err.startswith("non-200 OK status code: 502 Bad Gateway body: ")
    assert said.err in (planned.err, "HTTP 502: 502 Bad Gateway (address)\n")


# The pages of a list.

BRANCHES = [{"name": f"b{number}"} for number in range(5)]
JOBS = {"total_count": 5, "jobs": BRANCHES}
MANY = [{"name": f"b{number}"} for number in range(PAGE + 1)]
# A string, null, a truth, numbers, and a list and an object with each of them, with
# characters that JSON or HTML may escape, and what gh prints of them.
OF_EACH_KIND = [
    ["ü <b>\n", None, True, 1.0, 0.12345, 2.5, 1e20],
    [["ü <b>\u2028\t", None, True, 1.0, 2.5], {"b": 1, "a": [{"d": 1, "c": 2}]}],
]
PRINTED = (
    "ü <b>\n\n\ntrue\n1\n0.12\n2.50\n100000000000000000000\n"
    '["ü \\u003cb\\u003e\\u2028\\t",null,true,1,2.5]\n{"a":[{"c":2,"d":1}],"b":1}\n'
)


@WITH_GH
@pytest.mark.parametrize(
    ("data", "more"),
    [
        (BRANCHES, []),
        (BRANCHES, ["--paginate"]),
        (JOBS, []),
        pytest.param(BRANCHES, ["--jq", ".[].name"], marks=WITH_JQ),
        pytest.param(BRANCHES, ["--paginate", "--jq", ".[].name"], marks=WITH_JQ),
        # Once for each page.
        pytest.param(BRANCHES, ["--paginate", "--jq", "length"], marks=WITH_JQ),
        pytest.param(JOBS, ["--paginate", "--jq", "[.jobs[].name]"], marks=WITH_JQ),
        pytest.param([], ["--paginate", "--jq", "length"], marks=WITH_JQ),
        pytest.param(OF_EACH_KIND, ["--jq", ".[] | .[]"], marks=WITH_JQ),
    ],
)
def test_a_list_comes_in_the_pages_of_the_api_as_from_gh(
    tmp_path: Path, github: GitHub, data: Any, more: list[str]
) -> None:
    github.data = data
    # The size of a page in the address, or as a field of a call that reads.
    call = api("repos/o/r/things?per_page=2", *more)
    if "--paginate" not in more:
        call = api("--method", "GET", "repos/o/r/things", "-f", "per_page=2", *more)

    said = real(tmp_path, github, call)
    planned = fake(tmp_path, call, Answer(r"api .*", json=data))

    assert (planned.err, planned.code) == (said.err, said.code) == ("", 0)
    if "--jq" in more:
        assert planned.out == said.out
    else:
        assert json.loads(planned.out) == json.loads(said.out)


@pytest.mark.parametrize("by", [pytest.param("jq", marks=WITH_JQ), "gh"])
def test_what_a_filter_finds_is_printed_as_by_gh(
    tmp_path: Path, github: GitHub, by: str
) -> None:
    # On a machine with only one of jq and gh as well.
    if by == "gh" and version_of(GH) < GUARDED_SINCE:
        pytest.skip("needs a GitHub CLI as current as that of the runners")
    github.data = OF_EACH_KIND
    call = api("x", "--jq", ".[] | .[]")

    said = (
        real(tmp_path, github, call)
        if by == "gh"
        else fake(tmp_path, call, Answer(r"api .*", json=OF_EACH_KIND))
    )

    assert said == Said(PRINTED, "", 0)


@WITH_JQ
def test_a_list_without_paginate_ends_after_its_first_page(tmp_path: Path) -> None:
    def counted(call: list[str], data: Any = MANY) -> list[str]:
        said = fake(tmp_path, call, Answer(r".*", json=data))
        assert said.code == 0, said.err
        return said.out.split()

    assert counted(api("repos/o/r/branches", "--jq", "length")) == ["30"]
    assert counted(api("--paginate", "repos/o/r/branches", "--jq", "length")) == [
        "30",
        "1",
    ]
    assert counted(api("x?per_page=100", "--jq", "length")) == ["31"]
    # The API gives 100 at most, whatever the address asks for.
    assert counted(api("x?per_page=500", "--jq", "length"), MANY * 4) == ["100"]
    # The lists of gh's own commands are as long as --limit says, 30 without it.
    assert counted(["pr", "list", "--json", "name", "--jq", "length"]) == ["30"]
    assert counted(["pr", "list", "--limit", "31", "--jq", "length"]) == ["31"]
    # An object that is no page of a list stays whole.
    pull = {"number": 1, "labels": MANY}
    assert counted(api("pulls/1", "--jq", ".labels | length"), pull) == ["31"]
    assert counted(["pr", "view", "1", "--jq", ".labels | length"], pull) == ["31"]


# What the steps ask of gh.

# The filter of --jq in a script: one word of bash, of texts between single or double
# quotes and bare ones side by side, and each of these parts.
PART = r"""'(?P<single>[^']*)'|"(?P<double>(?:[^"\\]|\\.)*)"|(?P<bare>\.[^\s'"|)]+)"""
FILTER = re.compile(
    rf"--jq(?:=|\s+)(?P<word>(?:{re.sub('[?]P<[a-z]+>', '?:', PART)})+)"
)
# A command of gh and the fields that it asks for with --json.
FIELDS = re.compile(
    r"\bgh (?P<command>(?:pr|issue|release|run|cache|label|repo|workflow) [a-z-]+)\b"
    r"[^\n|]*?--json[= ]['\"]?(?P<fields>[A-Za-z]+(?:,[A-Za-z]+)*)"
)


def scripts_of(name: str) -> str:
    """Every script of a workflow, with the lines that a backslash continues joined."""
    return "\n".join(
        str(each.get("run") or "").replace("\\\n", " ")
        for settings in workflow(name)["jobs"].values()
        for each in settings.get("steps") or []
    )


def filters_of(name: str) -> list[str]:
    """The filters of --jq of a workflow, each once, with the text of a variable of its
    env, such as OWN_ISSUE, and a 1 in place of one that only the script knows; without
    those that such a variable holds whole."""
    env = {
        variable: str(value)
        for variable, value in (workflow(name).get("env") or {}).items()
    }
    found = set()
    for match in FILTER.finditer(scripts_of(name)):
        text = ""
        for part in re.finditer(PART, match["word"]):
            if part["double"] is None:
                text += part["single"] or part["bare"] or ""
                continue
            known = re.sub(
                r"\$\{?(\w+)[^}\s\"]*\}|\$(\w+)",
                lambda each: env.get(each[1] or each[2], "1"),
                part["double"],
            )
            text += re.sub(r"\\([\"$`\\])", r"\1", known)
        if text != "1":
            found.add(text)
    return sorted(found)


ASKING = [
    path.name
    for path in sorted((ROOT / ".github/workflows").glob("*.yml"))
    if FILTER.search(path.read_text(encoding="utf-8"))
]


def test_the_filters_of_the_workflows_are_found() -> None:
    assert {"after-checks.yml", "release.yml", "cleanup.yml"} <= set(ASKING)
    assert "[.ahead_by, .behind_by] | @tsv" in filters_of("cleanup.yml")
    assert ".behind_by" in filters_of("release.yml")
    # Written between double quotes, with a variable of the shell and with quotes.
    assert any('"\\(.' in found for found in filters_of("after-checks.yml"))
    # From a variable of the workflow, whole and with more of the script behind it.
    assert any(".author_association" in found for found in filters_of("links.yml"))
    assert any(
        found.startswith("map(select(") and found.endswith('.[0].number // ""')
        for found in filters_of("release.yml")
    )


@WITH_GH
@pytest.mark.parametrize("name", ASKING)
def test_gh_can_read_every_filter_of_a_workflow(
    tmp_path: Path, github: GitHub, name: str
) -> None:
    # gh has a jq of its own, gojq, which lacks some functions of the jq that the fake
    # gh filters with and reads regular expressions of Go; and most tests answer a call
    # without its filter. An error of the filter on the null that it gets here is fine.
    for found in filters_of(name):
        said = real(tmp_path, github, api("x", "--jq", found))
        assert not re.search(r"failed to parse|not defined|invalid reg", said.err), (
            found,
            said.err,
        )


@WITH_GH
def test_gh_has_every_field_that_a_workflow_asks_for(
    tmp_path: Path, github: GitHub
) -> None:
    asked: dict[str, set[str]] = {}
    for name in ASKING:
        for match in FIELDS.finditer(scripts_of(name)):
            asked.setdefault(match["command"], set()).update(match["fields"].split(","))
    assert {"pr list", "pr view", "release view", "run view"} <= set(asked)
    for command, fields in asked.items():
        # Without a field, gh lists those that it has.
        words = [*command.split(), *(["1"] if command.endswith("view") else [])]
        said = real(tmp_path, github, [*words, "--repo", f"{HOST}/o/r", "--json"])
        has = set(re.findall(r"^  (\w+)$", said.err, re.M))
        assert has, (command, said)
        assert fields <= has, command


# The filters that decide what a bot does, but that the tests of its step answer without,
# each by its workflow and a part of its text, on an answer as GitHub gives it.
PICTURES = {"filename": "docs/images/a.png", "sha": "c", "status": "modified"}
ON_DATA: list[tuple[str, str, Any, str]] = [
    (
        "installers.yml",
        '.jobs[] | select(.name | startswith("installers ("))',
        {
            "total_count": 4,
            "jobs": [
                {
                    "id": 1,
                    "name": "installers (windows)",
                    "status": "completed",
                    "conclusion": "failure",
                    "steps": [
                        {"name": "Set up job", "conclusion": "success"},
                        {"name": "Build the installers", "conclusion": "failure"},
                        {"name": "Explain a failure", "conclusion": "failure"},
                    ],
                },
                # No runner took it, and one that still runs.
                {
                    "id": 2,
                    "name": "installers (macos)",
                    "status": "completed",
                    "conclusion": "cancelled",
                    "steps": [],
                },
                {
                    "id": 3,
                    "name": "installers (linux)",
                    "status": "in_progress",
                    "conclusion": None,
                    "steps": [{"name": "Set up job", "conclusion": None}],
                },
                {"id": 4, "name": "installers", "conclusion": None, "steps": []},
            ],
        },
        "installers (windows)\t1\tfailure\t3\tBuild the installers\n"
        "installers (macos)\t2\tcancelled\t0\t\n"
        "installers (linux)\t3\tin_progress\t1\t\n",
    ),
    (
        "after-checks.yml",
        '.jobs[] | select(.conclusion == "failure") | [.name,',
        {
            "jobs": [
                {
                    "name": "reuse",
                    "conclusion": "failure",
                    "steps": [
                        {
                            "name": "Make sure that Harden-Runner blocks",
                            "conclusion": "failure",
                        },
                        {"name": "Explain the failure", "conclusion": "failure"},
                        {"name": "Complete job", "conclusion": "success"},
                    ],
                },
                {"name": "lint", "conclusion": "failure", "steps": []},
                {"name": "docs", "conclusion": "success", "steps": []},
            ]
        },
        "reuse\tMake sure that Harden-Runner blocks|Explain the failure\nlint\t\n",
    ),
    (
        "release.yml",
        ".data.repository.pullRequests.nodes[].mergeCommit",
        {
            "data": {
                "repository": {
                    "pullRequests": {
                        "nodes": [
                            {
                                "mergeCommit": {
                                    "oid": "abc",
                                    "file": {"object": {"text": '{".":"1.2.0"}\n'}},
                                }
                            }
                        ]
                    }
                }
            }
        },
        "abc 1.2.0\n",
    ),
    (
        "release.yml",
        '"\\(.state) \\(.autoMergeRequest != null)"',
        {"state": "OPEN", "autoMergeRequest": {"mergeMethod": "SQUASH"}},
        "OPEN true\n",
    ),
    (
        "release.yml",
        '"\\(.state) \\(.autoMergeRequest != null)"',
        {"state": "OPEN", "autoMergeRequest": None},
        "OPEN false\n",
    ),
    ("release.yml", ".discussion_url // empty", {"discussion_url": None}, ""),
    # The pull request that a person put the label on, and one from a fork.
    (
        "release.yml",
        '| .[0].headRefName // ""',
        [
            {"headRefName": "fix/x", "isCrossRepository": False},
            {"headRefName": "release-please--x", "isCrossRepository": True},
            {"headRefName": "release-please--main", "isCrossRepository": False},
        ],
        "release-please--main\n",
    ),
    ("release.yml", '| .[0].headRefName // ""', [], "\n"),
    (
        "weekly-report.yml",
        '.data.repository | "\\(.id) ',
        {
            "data": {
                "repository": {
                    "id": "R_1",
                    "discussionCategories": {
                        "nodes": [
                            {"id": "DIC_1", "name": "Ideas"},
                            {"id": "DIC_2", "name": "General"},
                        ]
                    },
                }
            }
        },
        "R_1 DIC_2\n",
    ),
    (
        "sync-issue-assistant.yml",
        ".[] | select((.parents | length) == 1",
        [
            {"sha": "a", "parents": [{}], "author": {"login": "1[bot]"}},
            # A merge of main, a person, and someone whom GitHub doesn't know.
            {"sha": "b", "parents": [{}, {}], "author": {"login": "octocat"}},
            {"sha": "c", "parents": [{}], "author": {"login": "octocat"}},
            {"sha": "d", "parents": [{}], "author": None},
        ],
        "c\nd\n",
    ),
    (
        "docs-pictures.yml",
        "{behind_by, files:",
        {
            "status": "ahead",
            "ahead_by": 1,
            "behind_by": 0,
            "files": [PICTURES, {**PICTURES, "previous_filename": "docs/b.png"}],
        },
        '{"behind_by":0,"files":[{"filename":"docs/images/a.png",'
        '"previous_filename":null},{"filename":"docs/images/a.png",'
        '"previous_filename":"docs/b.png"}]}\n',
    ),
    (
        "rollout.yml",
        ".repositories[] | select(.archived | not)",
        {
            "total_count": 2,
            "repositories": [
                {"full_name": "o/a", "archived": False},
                {"full_name": "o/old", "archived": True},
            ],
        },
        "o/a\n",
    ),
]


@pytest.mark.parametrize("by", [pytest.param("jq", marks=WITH_JQ), "gh"])
@pytest.mark.parametrize(
    ("name", "part", "data", "printed"),
    ON_DATA,
    ids=[f"{name}-{number}" for number, (name, *_) in enumerate(ON_DATA)],
)
def test_a_filter_finds_in_the_answer_of_github_what_its_bot_needs(
    tmp_path: Path,
    github: GitHub,
    name: str,
    part: str,
    data: Any,
    printed: str,
    by: str,
) -> None:
    if by == "gh" and version_of(GH) < GUARDED_SINCE:
        pytest.skip("needs a GitHub CLI as current as that of the runners")
    found = [each for each in filters_of(name) if part in each]
    assert len(found) == 1, found
    github.data = data
    call = api("x", "--jq", found[0])

    said = (
        real(tmp_path, github, call)
        if by == "gh"
        else fake(tmp_path, call, Answer(r"api .*", json=data))
    )

    assert said == Said(printed, "", 0)
