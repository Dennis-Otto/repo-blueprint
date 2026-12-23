"""The gh of the tests that run the steps of the workflows: it answers each call as the
test planned it and writes the call down, with what gh would have read for it.

tests/workflow_steps.py puts a script named gh first on the PATH of the step, which
starts this file with the Python of the tests. The test plans its answers in the file
$FAKE_GH_ANSWERS, a JSON list in which the first answer whose `args` match all the
arguments of the call, joined by spaces, answers it: with `out` on stdout, `err` on
stderr and `code` as the exit code, or with `json` through the filter of --jq, as gh
prints the answer of the API; to gh release download with --output, `out` goes into
that file, as the asset does. An answer with `once` answers one call only, so that a
later one answers the next. A call without an answer fails, as an unexpected call of
the real gh would do harm, and so does a call of gh api that doesn't ask right after
`api` for the version of the API in $FAKE_GH_VERSION, as every step asks with
--header "$API_VERSION_HEADER": the answers and the log hold the call without it.

It fails as gh fails, which decides what a step sees when GitHub does:

- An error of the API that a test plans by its status alone, such as `gh: Not Found
  (HTTP 404)`, or without a word, comes with the body of GitHub's answer on stdout,
  which gh api writes there also with --jq, so that x="$(gh api … || true)" holds JSON
  and not nothing. With --silent, there is none.
- `page`, the status of an answer that is the page of a gateway and no JSON, as GitHub
  gives in an outage: with --jq, gh api fails on its first character and names no status
  at all, and some other commands name it in words of their own.
- A list of `json` comes in the pages of the API, 30 items each or per_page of the
  address: without --paginate the first one alone, with it each through the filter of
  --jq on its own, so that a filter such as length answers once for each page. gh pr
  list and its like give as many items as --limit says, 30 without it.

tests/test_fake_gh.py compares it with the real gh, where that is installed.

It is the gh of the runners, which since v2.97.0 prints a raw answer of gh api, one
without --jq or --template, with terminal escape sequences, such as the colors of a
job's log, only with --allow-escape-sequences, and fails without it. With $FAKE_GH_CLI
set to an older version, such as 2.96.0, it knows no such option and prints the answer
as it is. gh help api tells which of the two it is.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

# The options whose value gh reads as a file, "-" for stdin, and the fields whose
# value after @ it reads so.
FILES = ("--body-file", "--input", "--notes-file", "-F", "--field")
# The gh of ubuntu-24.04 in November 2026, and the first version that guards gh api
# against terminal escape sequences (GHSA-3m3g-3wcr-px46).
RUNNER_GH = "2.103.3"
GUARDED_SINCE = (2, 97, 0)
ALLOW = "--allow-escape-sequences"
# The options of gh api that print through a filter, whose output gh guards on its
# own, rather than the raw answer.
FILTERS = ("--jq", "-q", "--template", "-t")
# The status that gh names in an error, and the names of the errors of GitHub.
STATUS = re.compile(r"\bHTTP (\d{3})\b")
NAMES = {
    401: "Bad credentials",
    403: "Forbidden",
    404: "Not Found",
    422: "Validation Failed",
    429: "Too Many Requests",
    500: "Internal Server Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
    504: "Gateway Timeout",
}
# The commands of gh that ask GraphQL with a client which has words of its own for an
# answer that is no JSON; every other names the status as "HTTP 502". The release of a
# tag is asked for both ways at once, and gh fails with the error that comes first: here
# always with the words that a step is more likely to miss.
OTHER_WORDS = re.compile(
    r"pr merge|release list|release (?:delete-asset|download|edit|upload|view) [^- ]"
)
# How many items the API and the lists of gh give when nothing says how many.
PAGE = 30
REFUSED = (
    "the response contains terminal escape sequences;"
    f" pass {ALLOW} to output it anyway\n"
)


def guarded() -> bool:
    """Whether this gh guards gh api against terminal escape sequences: the gh of the
    runners does, and so does the version in $FAKE_GH_CLI from v2.97.0 on."""
    version = os.environ.get("FAKE_GH_CLI") or RUNNER_GH
    return tuple(int(part) for part in version.split(".")) >= GUARDED_SINCE


def help_of_api() -> str:
    """What gh help api prints, as far as the steps read it: its options."""
    allow = f"      {ALLOW}   Allow printing terminal escape sequences\n"
    return (
        "USAGE\n  gh api <endpoint> [flags]\n\nFLAGS\n"
        + (allow if guarded() else "")
        + "  -H, --header key:value         Add a HTTP request header\n"
        + "  -q, --jq string                Query to select values from the response\n"
    )


def refused(arguments: list[str], out: str) -> bool:
    """Whether a guarded gh refuses to print this raw answer of gh api: it has terminal
    escape sequences, and the call neither filters it nor allows them."""
    return (
        guarded()
        and arguments[:1] == ["api"]
        and "\x1b" in out
        and ALLOW not in arguments
        and not any(word in FILTERS for word in arguments)
    )


def read(arguments: list[str]) -> dict[str, str]:
    """What gh reads for the call, by its option: the file of --body-file, --input and
    --notes-file, and the file of a field such as -F body=@file, by "-F body"."""
    found: dict[str, str] = {}
    for option, value in itertools.pairwise(arguments):
        if option not in FILES:
            continue
        name = option
        if option in ("-F", "--field"):
            key, at, value = value.partition("=@")
            if not at:
                continue
            name = f"{option} {key}"
        if value == "-":
            found[name] = sys.stdin.read()
        else:
            path = Path(value)
            found[name] = (
                path.read_text(encoding="utf-8") if path.is_file() else "<missing>"
            )
    return found


def body_of(status: int, message: str) -> str:
    """The body of an error of the API, which gh api writes to stdout as it is."""
    return json.dumps(
        {
            "message": message or NAMES.get(status, ""),
            "documentation_url": "https://docs.github.com/rest",
            "status": str(status),
        },
        separators=(",", ":"),
    )


def failed(arguments: list[str], out: str, err: str) -> tuple[str, str]:
    """What gh prints for a call that a test planned to fail: for one of gh api with a
    status that GitHub answered, the body of its answer as well, and for one without a
    word, that nothing is there, since gh api never fails without a word."""
    if arguments[:1] != ["api"] or out:
        return out, err
    err = err or "gh: Not Found (HTTP 404)\n"
    status = STATUS.search(err)
    if not status or "--silent" in arguments:
        return out, err
    message = STATUS.sub("", err.removeprefix("gh: ")).strip(" :()\n")
    return body_of(int(status[1]), message), err


def gateway(arguments: list[str], status: int) -> tuple[str, str]:
    """What gh prints when GitHub answers with the page of a gateway, which is no
    JSON."""
    named = f"{status} {NAMES[status]}"
    page = f"<html><body><h1>{named}</h1></body></html>\n"
    if arguments[:1] != ["api"]:
        if OTHER_WORDS.match(" ".join(arguments)):
            return "", f"non-200 OK status code: {named} body: {json.dumps(page)}\n"
        return "", f"HTTP {status}: {named} (https://api.github.com/graphql)\n"
    if any(word in FILTERS for word in arguments):
        return "", "invalid character '<' looking for beginning of value\n"
    return "" if "--silent" in arguments else page, f"gh: HTTP {status}\n"


def number_after(arguments: list[str], *options: str) -> int:
    """The number of the last of these options in a call, or PAGE without one."""
    found = [value for word, value in itertools.pairwise(arguments) if word in options]
    return int(found[-1]) if found else PAGE


def pages_of(answer: Any, arguments: list[str]) -> list[Any]:
    """The answer in the pages in which gh reads it: a list, or an object that holds
    one, such as the jobs of a run, by the size of a page of the API; and the one list
    of a command such as gh pr list, as long as its --limit."""
    if arguments[:1] != ["api"]:
        if arguments[1:2] == ["list"] and isinstance(answer, list):
            return [answer[: number_after(arguments, "--limit", "-L")]]
        return [answer]
    lists = [
        name
        for name, value in (answer.items() if isinstance(answer, dict) else ())
        if isinstance(value, list)
    ]
    # An object with a list is a page of a list only when nothing else is in it than
    # its count: a pull request or a comparison has lists too, and no pages.
    whole = isinstance(answer, list)
    paged = len(lists) == 1 and set(answer) <= {*lists, "total_count"}
    if "graphql" in arguments or not (whole or paged):
        return [answer]
    items = answer if whole else answer[lists[0]]
    # In the address, or as a field of a call with --method GET.
    asked = re.search(r"[?& ]per_page=(\d+)", " ".join(arguments))
    size = min(int(asked[1]) if asked else PAGE, 100)
    parts = [items[start : start + size] for start in range(0, len(items), size)]
    pages = parts if whole else [{**answer, lists[0]: part} for part in parts]
    return (pages if "--paginate" in arguments else pages[:1]) or [answer]


def printed(answer: Any, arguments: list[str]) -> tuple[str, str, int]:
    """The JSON of an answer as gh prints it, page after page: with --slurp in one list
    of the pages, and without a filter the lists of all pages as one."""
    pages = pages_of(answer, arguments)
    if "--slurp" in arguments:
        return json.dumps(pages) + "\n", "", 0
    if not any(word in ("--jq", "-q") for word in arguments):
        if isinstance(answer, list):
            return json.dumps([item for page in pages for item in page]) + "\n", "", 0
        return "".join(json.dumps(page) for page in pages) + "\n", "", 0
    out = ""
    for page in pages:
        shown_of_page, err, code = filtered(page, arguments)
        out += shown_of_page
        if code:
            return out, err, code
    return out, "", 0


def filtered(answer: Any, arguments: list[str]) -> tuple[str, str, int]:
    """One page of an answer through the filter of --jq: gh prints a string raw, null as
    an empty line and other values as compact JSON, one result on each line."""
    flags = [index for index, word in enumerate(arguments) if word in ("--jq", "-q")]
    # Only here: gh starts about 1600 times in a run of the tests, and most of its
    # calls need neither module, whose import takes a quarter of its start.
    import shutil
    import subprocess

    jq = shutil.which("jq")
    if jq is None:
        return "", "fake gh: an answer through --jq needs jq\n", 127
    done = subprocess.run(
        [jq, "-c", arguments[flags[-1] + 1]],
        input=json.dumps(answer).encode(),
        capture_output=True,
        check=False,
    )
    lines = "".join(
        f"{shown(json.loads(line))}\n"
        for line in done.stdout.decode().replace("\r\n", "\n").split("\n")
        if line
    )
    # gh fails with 1, whatever its filter met.
    return lines, done.stderr.decode(), 1 if done.returncode else 0


def shown(value: Any) -> str:
    """One result of --jq as gh, which is a program of Go, prints it: a string raw, null
    as nothing, a number without decimals or with two, and anything else as compact JSON
    with its keys in order and the characters of HTML escaped."""
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return f"{value:.0f}" if value == int(value) else f"{value:.2f}"
    text = json.dumps(
        whole(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )
    for character in "<>&\u2028\u2029":
        text = text.replace(character, f"\\u{ord(character):04x}")
    return text


def whole(value: Any) -> Any:
    """The value with each whole number without its decimals, as Go writes 1.0."""
    if isinstance(value, dict):
        return {name: whole(each) for name, each in value.items()}
    if isinstance(value, list):
        return [whole(each) for each in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["api"]:
        if arguments[1:3] != ["--header", os.environ["FAKE_GH_VERSION"]]:
            joined = " ".join(arguments)
            sys.stderr.write(f"fake gh: gh api asks for no version: gh {joined}\n")
            return 1
        arguments = arguments[:1] + arguments[3:]
    joined = " ".join(arguments)
    answers = json.loads(Path(os.environ["FAKE_GH_ANSWERS"]).read_text("utf-8"))
    used_file = Path(os.environ["FAKE_GH_USED"])
    used = set(used_file.read_text(encoding="utf-8").split())
    record = {"args": arguments, "read": read(arguments)}
    with Path(os.environ["FAKE_GH_LOG"]).open("a", encoding="utf-8") as log:
        log.write(json.dumps(record) + "\n")
    # What the version of gh decides, not the plan of the test.
    if arguments == ["help", "api"]:
        sys.stdout.write(help_of_api())
        return 0
    if arguments[:1] == ["api"] and ALLOW in arguments and not guarded():
        sys.stderr.write(
            f"unknown flag: {ALLOW}\n\nUsage:  gh api <endpoint> [flags]\n"
        )
        return 1
    for index, answer in enumerate(answers):
        if answer["once"] and str(index) in used:
            continue
        if not re.fullmatch(answer["args"], joined, re.DOTALL):
            continue
        if answer["once"]:
            with used_file.open("a", encoding="utf-8") as file:
                file.write(f"{index}\n")
        out, err, code = answer["out"], answer["err"], answer["code"]
        if answer["page"]:
            out, err = gateway(arguments, answer["page"])
            code = 1
        elif "json" in answer:
            out, said, failure = printed(answer["json"], arguments)
            err, code = err + said, failure or code
        elif refused(arguments, out):
            out, err, code = "", REFUSED, 1
        elif int(code):
            out, err = failed(arguments, out, err)
        # gh release download --output writes the asset into that file, as gh does,
        # when the answer is no error.
        target = downloaded_to(arguments)
        if target and not int(code):
            Path(target).write_bytes(out.encode())
            out = ""
        # Bytes, so that Python on Windows ends no line with CRLF, as gh doesn't.
        sys.stdout.buffer.write(out.encode())
        sys.stderr.buffer.write(err.encode())
        return int(code)
    sys.stderr.write(f"fake gh: no answer for: gh {joined}\n")
    return 1


def downloaded_to(arguments: list[str]) -> str:
    """The file of --output of gh release download, which gets the asset: empty for any
    other call, and for "-", which is stdout."""
    if arguments[:2] != ["release", "download"]:
        return ""
    for option, value in itertools.pairwise(arguments):
        if option in ("--output", "-O") and value != "-":
            return value
    return ""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
