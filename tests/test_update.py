"""Tests of the pull request of the blueprint bot against a simulated GitHub.

The checkout is a real Git repository, and the simulated GitHub keeps its objects in
it, as GitHub has those of main after a fetch: trees, modes and commits are Git's own.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

import blueprint.update
from blueprint import cli
from blueprint.github import Api, GitHubError
from blueprint.update import (
    ANSWERS,
    BODY_LENGTH,
    BODY_LIMIT,
    BRANCH,
    CUT,
    FILES,
    LABEL,
    NOTICE,
    PENDING,
    REGULAR,
    SOURCE,
    Change,
    Outdated,
    Release,
    Update,
    answered_release,
    curated,
    describe,
    leave_deleted,
    lost_modes,
    mode_command,
    releases_between,
    resolve_pins,
    settle_pins,
    update_pull_request,
    version_key,
)

REPO = "Dennis-Otto/demo"
APP = "release-app[bot]"
MAINTAINER = "Dennis-Otto"
CONFLICT = (
    "<<<<<<< before updating\n# Demo\n=======\n# Demo 2\n>>>>>>> after updating\n"
)
# GitHub's answer to a tree whose files it couldn't take in time (#931).
TREE_TIMEOUT = (
    "Sorry, your request timed out. It's likely that your input was too large to"
    " process. Consider building the tree incrementally, or building the commits you"
    " need in a local clone of the repository and then pushing them to GitHub."
)


@pytest.fixture(autouse=True)
def plain_git(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git without the configuration of the machine, which may sign every commit."""
    config = tmp_path_factory.mktemp("home") / "gitconfig"
    config.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # The command line writes into the summary of the job, which a test has its own.
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")


def git(
    root: Path, *arguments: str, data: bytes | None = None, index: Path | None = None
) -> str:
    environment = None
    if index is not None:
        environment = {**os.environ, "GIT_INDEX_FILE": str(index)}
    result = subprocess.run(
        ["git", *arguments],
        cwd=root,
        input=data,
        capture_output=True,
        check=True,
        env=environment,
    )
    return result.stdout.decode().strip()


def answers(release: str) -> str:
    return (
        "# The answers of the blueprint\n"
        f"_commit: {release}\n"
        "_src_path: https://github.com/Dennis-Otto/repo-blueprint.git\n"
    )


def write(root: Path, files: Mapping[str, str | bytes | None]) -> None:
    for name, content in files.items():
        path = root / name
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")


def rendered(root: Path) -> Path:
    """The folder with what the blueprint rendered for the version before, which the
    workflow makes with copier recopy next to the checkout."""
    return root.parent / "rendered"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """The checkout of main, at the blueprint's v1.0.0, as the blueprint rendered it."""
    root = tmp_path / "checkout"
    root.mkdir()
    git(root, "init", "--quiet", "--initial-branch=main")
    # The same modes and line endings on every system: the tests set the modes.
    git(root, "config", "core.autocrlf", "false")
    git(root, "config", "core.fileMode", "false")
    files = {
        ANSWERS: answers("v1.0.0"),
        "README.md": "# Demo\n",
        "scripts/check.sh": "#!/bin/sh\n",
        # Lines like a conflict that the project has on purpose.
        "docs/merging.md": "<<<<<<< ours\n",
        "old.txt": "old\n",
    }
    write(root, files)
    write(rendered(root), files)
    git(root, "add", "--all")
    git(root, "update-index", "--chmod=+x", "scripts/check.sh")
    git(root, "commit", "--quiet", "-m", "The start")
    return root


def stage(
    root: Path,
    release: str,
    files: dict[str, str | bytes | None] | None = None,
    *,
    executable: Sequence[str] = (),
    regular: Sequence[str] = (),
) -> None:
    """What `copier update` and `git add --all` of the workflow leave."""
    write(root, {ANSWERS: answers(release), **(files or {})})
    git(root, "add", "--all")
    for path in executable:
        git(root, "update-index", "--chmod=+x", path)
    for path in regular:
        git(root, "update-index", "--chmod=-x", path)


def tree(root: Path, commit: str) -> dict[str, str]:
    """The files of a commit with their modes."""
    lines = git(root, "ls-tree", "-r", commit).splitlines()
    return {line.split("\t")[1]: line.split(" ")[0] for line in lines}


class FakeGitHub:
    """The parts of GitHub that the blueprint bot uses, on the objects of the checkout."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.index = root.parent / "github-index"
        self.refs = {"main": git(root, "rev-parse", "HEAD")}
        # The login of the author of each commit; a commit not in it has an author
        # without an account.
        self.authors: dict[str, str] = {}
        self.pulls: dict[int, dict[str, Any]] = {}
        self.comments: dict[int, list[dict[str, Any]]] = {}
        # The releases of each blueprint, the newest first, as GitHub lists them.
        self.releases: dict[str, list[dict[str, Any]]] = {}
        self.next_id = 1
        self.signed = True
        self.tree_differs = False
        # How many requests for a tree GitHub times out before it makes one, and the
        # bytes of files inline above which it times out each (#931).
        self.tree_timeouts = 0
        self.tree_bytes: int | None = None
        self.graphql_fails = False
        # How many calls of gh pr merge GitHub refuses before it takes one.
        self.merge_fails = 0
        self.fail: dict[tuple[str, str], int] = {}
        # Runs when the Git Data API made a commit, as a push of someone else would.
        self.on_commit: Callable[[], None] | None = None
        self.calls: list[tuple[str, str]] = []

    # ------------------------------------------------------------------ plumbing

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        if arguments[0] == "pr":
            self.calls.append(("gh", " ".join(arguments)))
            if self.merge_fails:
                self.merge_fails -= 1
                return subprocess.CompletedProcess(arguments, 1, "", "no auto-merge")
            pull = self.pulls[int(arguments[2])]
            enable = "--auto" in arguments
            pull["auto_merge"] = {"merge_method": "squash"} if enable else None
            return subprocess.CompletedProcess(arguments, 0, "", "")
        method, path = arguments[3], arguments[4]
        self.calls.append((method, path))
        payload = json.loads(body) if body else None
        local = path.removeprefix(f"repos/{REPO}/")
        status: int = self.fail.get((method, local), 0)
        data: Any = {"message": "Not Found"}
        if not status:
            status, data = self.route(method, local, payload)
        text = "" if data is None else json.dumps(data)
        return subprocess.CompletedProcess(
            arguments,
            0 if status < 400 else 1,
            f"HTTP/2.0 {status} X\r\nA: b\r\n\r\n{text}",
            "",
        )

    def route(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        for pattern, handler in (
            (r"pulls\?state=open&head=([^&]+)", self.list_pulls),
            (r"pulls(?:/(\d+))?", self.pull),
            (r"pulls/(\d+)/commits\?per_page=(\d+)&page=(\d+)", self.pull_commits),
            (r"git/commits(?:/(\w+))?", self.commit),
            (r"git/blobs", self.blob),
            (r"git/trees", self.tree),
            (r"git/ref/heads/(.+)", self.get_ref),
            (r"git/refs(?:/heads/(.+))?", self.ref),
            (r"contents/([^?]+)\?ref=(\w+)", self.contents),
            (r"issues/(\d+)/comments\?per_page=(\d+)&page=(\d+)", self.list_comments),
            (r"issues/(\d+)/comments", self.add_comment),
            (r"issues/comments/(\d+)", self.edit_comment),
            (r"issues/(\d+)/labels(?:/(.+))?", self.label),
            (r"graphql", self.graphql),
            (
                r"repos/([\w.-]+/[\w.-]+)/releases\?per_page=(\d+)&page=(\d+)",
                self.release,
            ),
        ):
            match = re.fullmatch(pattern, path)
            if match:
                result: tuple[int, Any] = handler(method, body, *match.groups())
                return result
        raise AssertionError(f"unexpected request {method} {path}")

    def git(self, *arguments: str, data: bytes | None = None) -> str:
        return git(self.root, *arguments, data=data, index=self.index)

    def page(self, items: list[Any], size: str, number: str) -> tuple[int, Any]:
        start = (int(number) - 1) * int(size)
        return 200, items[start : start + int(size)]

    def make_commit(self, tree: str, parents: Sequence[str], message: str) -> str:
        options = [option for parent in parents for option in ("-p", parent)]
        sha = self.git("commit-tree", tree, *options, "-m", message)
        self.authors[sha] = APP
        return sha

    def write_tree(self, base: str, changes: Callable[[], None]) -> str:
        self.git("read-tree", base)
        changes()
        return self.git("write-tree")

    def set_ref(self, name: str, sha: str | None) -> None:
        if sha is None:
            del self.refs[name]
        else:
            self.refs[name] = sha
        # GitHub closes a pull request whose branch is gone or has nothing over main.
        for pull in self.pulls.values():
            if pull["head"] == name and (
                sha is None
                or subprocess.run(
                    ["git", "merge-base", "--is-ancestor", sha, self.refs["main"]],
                    cwd=self.root,
                    check=False,
                ).returncode
                == 0
            ):
                pull["state"] = "closed"

    # ------------------------------------------------------------------ pull requests

    def pull_json(self, number: int) -> dict[str, Any]:
        pull = self.pulls[number]
        return {
            "number": number,
            "title": pull["title"],
            "state": pull["state"],
            "head": {"ref": pull["head"], "sha": self.refs.get(pull["head"])},
            "labels": [{"name": name} for name in pull["labels"]],
            "auto_merge": pull["auto_merge"],
            "body": pull["body"],
        }

    def list_pulls(self, method: str, body: Any, head: str) -> tuple[int, Any]:
        owner, branch = head.split(":", 1)
        assert owner == REPO.split("/")[0]
        return 200, [
            self.pull_json(number)
            for number, pull in self.pulls.items()
            if pull["head"] == branch and pull["state"] == "open"
        ]

    def pull(self, method: str, body: Any, number: str | None) -> tuple[int, Any]:
        if method == "POST":
            assert body["base"] == "main"
            created = self.next_id
            self.next_id += 1
            self.pulls[created] = {
                "title": body["title"],
                "body": body["body"],
                "head": body["head"],
                "state": "open",
                "labels": [],
                "auto_merge": None,
            }
            return 201, self.pull_json(created)
        if method == "GET":
            return 200, self.pull_json(int(number or 0))
        assert method == "PATCH"
        self.pulls[int(number or 0)].update(body)
        return 200, self.pull_json(int(number or 0))

    def pull_commits(
        self, method: str, body: Any, number: str, size: str, page: str
    ) -> tuple[int, Any]:
        head = self.refs[self.pulls[int(number)]["head"]]
        lines = self.git(
            "rev-list", "--reverse", "--parents", f"{self.refs['main']}..{head}"
        ).splitlines()
        commits = [
            {
                "sha": sha,
                "author": {"login": self.authors[sha]} if sha in self.authors else None,
                "parents": [{"sha": parent} for parent in parents],
                "commit": {"message": self.git("show", "-s", "--format=%B", sha)},
            }
            for sha, *parents in (line.split() for line in lines)
        ]
        return self.page(commits, size, page)

    # ------------------------------------------------------------------ git data

    def commit(self, method: str, body: Any, sha: str | None) -> tuple[int, Any]:
        if method == "GET":
            return 200, {
                "sha": sha,
                "tree": {"sha": self.git("rev-parse", f"{sha}^{{tree}}")},
            }
        created = self.make_commit(body["tree"], body["parents"], body["message"])
        if self.on_commit is not None:
            self.on_commit()
        verified = {
            "verified": self.signed,
            "reason": "valid" if self.signed else "unsigned",
        }
        return 201, {
            "sha": created,
            "tree": {"sha": body["tree"]},
            "verification": verified,
        }

    def blob(self, method: str, body: Any) -> tuple[int, Any]:
        assert body["encoding"] == "base64"
        content = base64.b64decode(body["content"])
        return 201, {"sha": self.git("hash-object", "-w", "--stdin", data=content)}

    def tree(self, method: str, body: Any) -> tuple[int, Any]:
        size = sum(len(entry.get("content", "").encode()) for entry in body["tree"])
        if self.tree_timeouts or (
            self.tree_bytes is not None and size > self.tree_bytes
        ):
            self.tree_timeouts = max(self.tree_timeouts - 1, 0)
            return 422, {"message": TREE_TIMEOUT}

        def apply() -> None:
            for entry in body["tree"]:
                assert entry["type"] == "blob"
                if "content" not in entry and entry["sha"] is None:
                    self.git("update-index", "--force-remove", "--", entry["path"])
                    continue
                sha = entry.get("sha") or self.git(
                    "hash-object", "-w", "--stdin", data=entry["content"].encode()
                )
                info = f"{entry['mode']},{sha},{entry['path']}"
                self.git("update-index", "--add", "--cacheinfo", info)

        made = self.write_tree(body["base_tree"], apply)
        return 201, {"sha": "0" * 40 if self.tree_differs else made}

    def get_ref(self, method: str, body: Any, name: str) -> tuple[int, Any]:
        if name not in self.refs:
            return 404, {"message": "Not Found"}
        return 200, {"ref": f"refs/heads/{name}", "object": {"sha": self.refs[name]}}

    def ref(self, method: str, body: Any, name: str | None) -> tuple[int, Any]:
        if method == "POST":
            name = body["ref"].removeprefix("refs/heads/")
            if name in self.refs:
                return 422, {"message": "Reference already exists"}
            self.set_ref(name, body["sha"])
            return 201, {"ref": body["ref"]}
        assert name is not None
        if method == "DELETE":
            self.set_ref(name, None)
            return 204, None
        assert body["force"] is True
        self.set_ref(name, body["sha"])
        return 200, {"ref": f"refs/heads/{name}"}

    def contents(self, method: str, body: Any, path: str, ref: str) -> tuple[int, Any]:
        text = self.git("show", f"{self.refs.get(ref, ref)}:{path}") + "\n"
        # GitHub breaks its Base64 into lines.
        encoded = base64.encodebytes(text.encode()).decode()
        return 200, {"content": encoded, "encoding": "base64"}

    def graphql(self, method: str, body: Any) -> tuple[int, Any]:
        assert "createCommitOnBranch" in body["query"]
        if self.graphql_fails:
            return 200, {"data": None, "errors": [{"message": "Something went wrong"}]}
        change = body["variables"]["input"]
        name = change["branch"]["branchName"]
        head = self.refs[name]
        assert change["expectedHeadOid"] == head
        modes = tree(self.root, head)

        def apply() -> None:
            # A changed file keeps its mode, and a new one gets 100644.
            for addition in change["fileChanges"]["additions"]:
                content = base64.b64decode(addition["contents"])
                sha = self.git("hash-object", "-w", "--stdin", data=content)
                mode = modes.get(addition["path"], "100644")
                info = f"{mode},{sha},{addition['path']}"
                self.git("update-index", "--add", "--cacheinfo", info)
            for deletion in change["fileChanges"]["deletions"]:
                self.git("update-index", "--force-remove", "--", deletion["path"])

        message = change["message"]
        created = self.make_commit(
            self.write_tree(head, apply),
            [head],
            f"{message['headline']}\n\n{message['body']}",
        )
        self.set_ref(name, created)
        return 200, {"data": {"createCommitOnBranch": {"commit": {"oid": created}}}}

    # ------------------------------------------------------------------ releases

    def release(
        self, method: str, body: Any, source: str, size: str, page: str
    ) -> tuple[int, Any]:
        return self.page(self.releases.get(source, []), size, page)

    # ------------------------------------------------------------------ issues

    def list_comments(
        self, method: str, body: Any, number: str, size: str, page: str
    ) -> tuple[int, Any]:
        return self.page(self.comments.get(int(number), []), size, page)

    def add_comment(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        comment = {"id": self.next_id, "body": body["body"]}
        self.next_id += 1
        self.comments.setdefault(int(number), []).append(comment)
        return 201, comment

    def edit_comment(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        for comments in self.comments.values():
            for comment in comments:
                if comment["id"] == int(number):
                    comment["body"] = body["body"]
                    return 200, comment
        return 404, {"message": "Not Found"}

    def label(
        self, method: str, body: Any, number: str, name: str | None
    ) -> tuple[int, Any]:
        labels = self.pulls[int(number)]["labels"]
        if method == "POST":
            labels.extend(body["labels"])
        else:
            labels.remove(urllib.parse.unquote(name or ""))
        return 200, [{"name": label} for label in labels]


@pytest.fixture
def github(root: Path) -> FakeGitHub:
    return FakeGitHub(root)


def run(
    github: FakeGitHub, *, automerge: bool = True, with_rendering: bool = True
) -> str:
    return update_pull_request(
        Api(github),
        REPO,
        github.root,
        app=APP,
        automerge=automerge,
        run_id="42",
        rendered=rendered(github.root) if with_rendering else None,
    )


def fresh_checkout(
    github: FakeGitHub, files: Mapping[str, str | bytes] | None = None
) -> None:
    """A new run checks out main, which may have moved on."""
    git(github.root, "reset", "--quiet", "--hard", github.refs["main"])
    if files:
        write(github.root, files)
        git(github.root, "add", "--all")
        git(github.root, "commit", "--quiet", "-m", "A change of the project")
        github.refs["main"] = git(github.root, "rev-parse", "HEAD")


def push(github: FakeGitHub, author: str | None, *, release: str = "") -> str:
    """A commit on the branch of the update, by the author's account or none."""
    head = github.refs[BRANCH]
    content = github.git("show", f"{head}:{ANSWERS}")
    if release:
        content = answers(release).rstrip("\n")
    sha = github.git("hash-object", "-w", "--stdin", data=(content + "\n").encode())

    def apply() -> None:
        github.git("update-index", "--add", "--cacheinfo", f"100644,{sha},{ANSWERS}")

    commit = github.git(
        "commit-tree", github.write_tree(head, apply), "-p", head, "-m", "By hand"
    )
    if author is not None:
        github.authors[commit] = author
    github.refs[BRANCH] = commit
    return commit


def merge_main(
    github: FakeGitHub, author: str, files: Mapping[str, str] | None = None
) -> str:
    """A merge of main into the branch of the update by the author's account, as the
    button *Update branch* makes one, with the files changed in the merge."""
    head = github.refs[BRANCH]
    main = github.refs["main"]
    # The tree that Git merges, with markers where the two conflict.
    merged = subprocess.run(
        ["git", "merge-tree", "--write-tree", head, main],
        cwd=github.root,
        capture_output=True,
        check=False,
    ).stdout.split()[0]

    def apply() -> None:
        for name, content in (files or {}).items():
            sha = github.git("hash-object", "-w", "--stdin", data=content.encode())
            github.git("update-index", "--add", "--cacheinfo", f"100644,{sha},{name}")

    tree = github.write_tree(merged.decode(), apply)
    commit = github.git(
        "commit-tree", tree, "-p", head, "-p", main, "-m", "Merge branch 'main'"
    )
    github.authors[commit] = author
    github.refs[BRANCH] = commit
    return commit


def requests(github: FakeGitHub, method: str, path: str) -> int:
    return github.calls.count((method, f"repos/{REPO}/{path}"))


def gh_calls(github: FakeGitHub) -> list[str]:
    return [call for kind, call in github.calls if kind == "gh"]


# --------------------------------------------------------------------------- one pull request


def test_an_update_opens_its_pull_request_as_the_release_app(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    assert run(github) == "Opened #1: the blueprint's v1.0.0 to v1.1.0."

    pull = github.pulls[1]
    assert pull["title"] == "chore: update to the blueprint v1.1.0"
    assert pull["body"].startswith(
        "Brings the repository from the blueprint's v1.0.0 to [v1.1.0]"
        "(https://github.com/Dennis-Otto/repo-blueprint/releases/tag/v1.1.0)"
        " with `copier update`.\n"
    )
    assert "conflicts" not in pull["body"]
    assert pull["auto_merge"] == {"merge_method": "squash"}
    # The commit is the release app's, on main, with the tree of the checkout.
    head = github.refs[BRANCH]
    assert github.authors[head] == APP
    assert git(github.root, "rev-parse", f"{head}^") == github.refs["main"]
    assert git(github.root, "rev-parse", f"{head}^{{tree}}") == git(
        github.root, "write-tree"
    )
    assert git(github.root, "log", "-1", "--format=%B", head).startswith(
        "chore: update to the blueprint v1.1.0\n\nThe changes of the blueprint from"
        " v1.0.0 to v1.1.0: https://github.com/Dennis-Otto/repo-blueprint/releases/tag/v1.1.0"
    )
    assert set(github.refs) == {"main", BRANCH}
    assert ("POST", "graphql") not in github.calls


def test_a_newer_release_moves_the_open_pull_request_on(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    first = github.refs[BRANCH]
    fresh_checkout(github, {"src.py": "print('new on main')\n"})
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    assert run(github) == "Moved on #1: the blueprint's v1.0.0 to v1.2.0."

    # The same pull request, open, with the new commit on the new main.
    assert list(github.pulls) == [1]
    pull = github.pulls[1]
    assert pull["state"] == "open"
    assert pull["title"] == "chore: update to the blueprint v1.2.0"
    head = github.refs[BRANCH]
    assert head != first
    assert git(github.root, "rev-parse", f"{head}^") == github.refs["main"]
    # Auto-merge stays on, without being switched on again.
    assert pull["auto_merge"] == {"merge_method": "squash"}
    assert [call for call in github.calls if call[0] == "gh"] == [
        ("gh", f"pr merge 1 --repo {REPO} --auto --squash")
    ]
    assert requests(github, "POST", "pulls") == 1


def test_the_same_update_again_leaves_the_branch_as_it_is(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    head = github.refs[BRANCH]
    fresh_checkout(github)
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    github.calls.clear()

    assert run(github) == "Kept #1: the blueprint's v1.0.0 to v1.1.0."

    assert github.refs[BRANCH] == head
    assert requests(github, "POST", "git/trees") == 0
    assert requests(github, "PATCH", f"git/refs/heads/{BRANCH}") == 0


def test_a_branch_left_without_a_pull_request_is_used_again(
    github: FakeGitHub,
) -> None:
    github.refs[BRANCH] = github.refs["main"]
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    assert run(github) == "Opened #1: the blueprint's v1.0.0 to v1.1.0."

    assert requests(github, "PATCH", f"git/refs/heads/{BRANCH}") == 1
    assert github.pulls[1]["state"] == "open"


def test_an_update_of_the_answers_alone_lands(github: FakeGitHub) -> None:
    # Without it, the repository would stay at the release before, and the
    # dashboard would count it as behind.
    stage(github.root, "v1.1.0")

    assert run(github) == "Opened #1: the blueprint's v1.0.0 to v1.1.0."

    head = github.refs[BRANCH]
    assert git(github.root, "diff", "--name-only", "main", head) == ANSWERS
    assert "changes no other file of this repository" in github.pulls[1]["body"]
    assert github.pulls[1]["auto_merge"] is not None


def test_an_update_that_changes_nothing(github: FakeGitHub) -> None:
    assert run(github) == "The blueprint's v1.0.0 changes nothing in this repository."
    assert github.calls == []


# --------------------------------------------------------------------------- the maintainer's commits


def test_commits_of_the_maintainer_are_never_overwritten(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One item per page, so that every list of GitHub takes several pages.
    monkeypatch.setattr(blueprint.update, "PAGE", 1)
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    mine = push(github, MAINTAINER)
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})
    github.calls.clear()

    assert run(github) == (
        "#1 has commits of its own; the bot leaves its branch as it is and says that"
        " v1.2.0 is out."
    )

    assert github.refs[BRANCH] == mine
    assert requests(github, "POST", "git/trees") == 0
    [comment] = github.comments[1]
    assert comment["body"].startswith(
        f"{NOTICE}\nThe blueprint's [v1.2.0]"
        "(https://github.com/Dennis-Otto/repo-blueprint/releases/tag/v1.2.0) is out."
    )
    assert "merge or close it, and the bot brings the rest" in comment["body"]

    # A newer release changes the one comment instead of adding another.
    fresh_checkout(github)
    stage(github.root, "v1.3.0", {"README.md": "# Demo, updated again\n"})
    run(github)
    fresh_checkout(github)
    stage(github.root, "v1.3.0", {"README.md": "# Demo, updated again\n"})
    run(github)

    [comment] = github.comments[1]
    assert "[v1.3.0]" in comment["body"]
    assert requests(github, "PATCH", f"issues/comments/{comment['id']}") == 1
    assert github.refs[BRANCH] == mine
    assert github.pulls[1]["title"] == "chore: update to the blueprint v1.1.0"


def test_a_commit_without_an_account_is_a_maintainers_too(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    mine = push(github, None)
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    run(github)

    assert github.refs[BRANCH] == mine
    assert len(github.comments[1]) == 1


def test_a_maintainer_who_brought_the_release_already_hears_nothing(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    push(github, MAINTAINER, release="v1.2.0")
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    assert run(github) == (
        "#1 brings v1.2.0 already, with commits of its own; the bot leaves it as it is."
    )
    assert 1 not in github.comments


def test_a_push_while_the_bot_works_is_kept(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})
    pushed: list[str] = []
    github.on_commit = lambda: pushed.append(push(github, MAINTAINER))

    assert run(github).startswith("#1 has commits of its own")

    assert github.refs[BRANCH] == pushed[0]
    assert len(github.comments[1]) == 1


def test_a_merge_of_the_branch_bot_while_the_bot_works_is_replaced(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    fresh_checkout(github, {"src.py": "print('new on main')\n"})
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    merged: list[str] = []

    def merge_main() -> None:
        head = github.refs[BRANCH]
        merged.append(
            github.make_commit(
                github.git("rev-parse", f"{head}^{{tree}}"),
                [head, github.refs["main"]],
                "Merge branch 'main' into blueprint/update",
            )
        )
        github.refs[BRANCH] = merged[0]

    github.on_commit = merge_main

    assert run(github) == "Moved on #1: the blueprint's v1.0.0 to v1.2.0."

    head = github.refs[BRANCH]
    assert head != merged[0]
    assert git(github.root, "rev-parse", f"{head}^") == github.refs["main"]
    assert 1 not in github.comments


def test_a_merge_of_main_by_the_maintainer_holds_nothing_to_keep(
    github: FakeGitHub,
) -> None:
    # With BLUEPRINT_AUTOMERGE set to off, the branch bot leaves the pull request
    # alone, and the maintainer brings it up to date with the button *Update branch*.
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github, automerge=False)
    fresh_checkout(github, {"src.py": "print('new on main')\n"})
    merged = merge_main(github, MAINTAINER)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    assert run(github, automerge=False) == (
        "Moved on #1: the blueprint's v1.0.0 to v1.2.0."
    )

    assert github.refs[BRANCH] != merged
    assert 1 not in github.comments


@pytest.mark.parametrize(
    ("main", "merge"),
    [
        # A change of its own in the merge.
        ({"src.py": "print('new on main')\n"}, {"src.py": "print('by hand')\n"}),
        # The resolution of a conflict with main.
        ({"README.md": "# Demo of main\n"}, {"README.md": "# Demo of main, updated\n"}),
    ],
)
def test_a_merge_with_changes_of_the_maintainer_is_theirs(
    github: FakeGitHub, main: dict[str, str], merge: dict[str, str]
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    fresh_checkout(github, main)
    merged = merge_main(github, MAINTAINER, merge)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    assert run(github).startswith("#1 has commits of its own")

    assert github.refs[BRANCH] == merged


def test_a_pull_request_that_merges_while_the_bot_works_stays_merged(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    def merge() -> None:
        # Auto-merge squashes the update before, and GitHub deletes its branch.
        head = github.refs[BRANCH]
        github.refs["main"] = github.make_commit(
            github.git("rev-parse", f"{head}^{{tree}}"),
            [github.refs["main"]],
            "chore: update to the blueprint v1.1.0 (#1)",
        )
        github.set_ref(BRANCH, None)

    github.on_commit = merge

    # The commit, made on the main before, would bring v1.1.0 a second time.
    with pytest.raises(Outdated) as stopped:
        run(github)

    assert str(stopped.value) == (
        "main moved from the blueprint's v1.0.0 to v1.1.0 while the bot worked; start"
        " it again to bring v1.2.0."
    )

    assert BRANCH not in github.refs
    assert github.pulls[1]["title"] == "chore: update to the blueprint v1.1.0"
    assert list(github.pulls) == [1]


def test_a_pull_request_closed_while_the_bot_works_stays_closed(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    first = github.refs[BRANCH]
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})
    github.on_commit = lambda: github.pulls[1].update(state="closed")

    with pytest.raises(Outdated, match="#1 closed while the bot worked"):
        run(github)

    assert github.refs[BRANCH] == first
    assert github.pulls[1]["title"] == "chore: update to the blueprint v1.1.0"


# --------------------------------------------------------------------------- conflicts


def test_conflicts_turn_auto_merge_off_and_label_the_pull_request(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    assert github.pulls[1]["auto_merge"] is not None
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": CONFLICT})

    assert run(github) == (
        "Moved on #1: the blueprint's v1.0.0 to v1.2.0, with conflicts in 1 file(s),"
        " auto-merge off."
    )

    pull = github.pulls[1]
    assert pull["auto_merge"] is None
    assert pull["labels"] == [LABEL]
    # Only the files of the update: the project's own lines like markers stay out.
    assert "\n### Conflicts\n" in pull["body"]
    assert "\n- [ ] `README.md`\n" in pull["body"]
    assert "docs/merging.md" not in pull["body"]
    assert "\nIt waits for you to merge it. " in pull["body"]
    assert "It merges itself" not in pull["body"]

    # Still conflicts with the next release: one label, and nothing to switch off.
    fresh_checkout(github)
    stage(github.root, "v1.3.0", {"README.md": CONFLICT})
    run(github)
    assert pull["labels"] == [LABEL]
    assert [call for call in github.calls if call[0] == "gh"] == [
        ("gh", f"pr merge 1 --repo {REPO} --auto --squash"),
        ("gh", f"pr merge 1 --repo {REPO} --disable-auto"),
    ]

    # A release without conflicts takes the label off and merges itself again.
    fresh_checkout(github)
    stage(github.root, "v1.4.0", {"README.md": "# Demo, resolved\n"})
    run(github)
    assert pull["labels"] == []
    assert pull["auto_merge"] is not None


def test_markers_left_in_the_pull_request_never_merge(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": CONFLICT})
    run(github)
    # Switched on again by hand, with the markers still in the files.
    github.pulls[1]["auto_merge"] = {"merge_method": "squash"}
    fresh_checkout(github)
    stage(github.root, "v1.1.0", {"README.md": CONFLICT})

    assert run(github).startswith("Kept #1")

    assert github.pulls[1]["auto_merge"] is None
    assert github.pulls[1]["labels"] == [LABEL]
    assert gh_calls(github) == [f"pr merge 1 --repo {REPO} --disable-auto"]


def test_a_new_pull_request_with_conflicts_waits(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": CONFLICT, "old.txt": None})

    run(github)

    assert github.pulls[1]["labels"] == [LABEL]
    assert github.pulls[1]["auto_merge"] is None
    assert not [call for call in github.calls if call[0] == "gh"]


def test_automerge_off_leaves_the_merge_to_the_maintainer(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    run(github, automerge=False)

    assert github.pulls[1]["auto_merge"] is None
    assert not [call for call in github.calls if call[0] == "gh"]
    assert (
        "It waits for you to merge it, as the repository variable"
        " `BLUEPRINT_AUTOMERGE` is `off`"
    ) in github.pulls[1]["body"]


def test_automerge_off_holds_the_open_pull_request_too(github: FakeGitHub) -> None:
    # Opened while BLUEPRINT_AUTOMERGE was on; the maintainer has set it to off since.
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})
    github.calls.clear()

    assert run(github, automerge=False) == (
        "Moved on #1: the blueprint's v1.0.0 to v1.2.0."
    )

    assert github.pulls[1]["auto_merge"] is None
    # Before the branch moves, so that the new changes can't merge on their own.
    assert github.calls.index(
        ("gh", f"pr merge 1 --repo {REPO} --disable-auto")
    ) < github.calls.index(("PATCH", f"repos/{REPO}/git/refs/heads/{BRANCH}"))

    # The weekly run with the same release leaves auto-merge to the maintainer, who
    # may switch it on for this update.
    github.pulls[1]["auto_merge"] = {"merge_method": "squash"}
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    assert run(github, automerge=False).startswith("Kept #1")

    assert github.pulls[1]["auto_merge"] is not None
    assert gh_calls(github) == [f"pr merge 1 --repo {REPO} --disable-auto"]
    # Its description says so, and how to stop it.
    assert (
        "Its auto-merge is on, so it merges itself once every check passes, although"
        " the repository variable `BLUEPRINT_AUTOMERGE` is `off`; turn its auto-merge"
        " off to review it."
    ) in github.pulls[1]["body"]


def test_auto_merge_that_the_maintainer_turned_off_stays_off(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    github.pulls[1]["auto_merge"] = None
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    assert run(github) == "Moved on #1: the blueprint's v1.0.0 to v1.2.0."

    assert github.pulls[1]["auto_merge"] is None
    assert gh_calls(github) == [f"pr merge 1 --repo {REPO} --auto --squash"]
    assert "Its auto-merge is off, so it waits for you" in github.pulls[1]["body"]


def test_conflicts_never_merge_when_the_bot_stops_after_the_move(
    github: FakeGitHub,
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": CONFLICT})
    github.fail[("PATCH", "pulls/1")] = 500

    with pytest.raises(GitHubError, match="GitHub answered 500"):
        run(github)

    # The markers are on the branch, but auto-merge went before them.
    assert git(github.root, "show", f"{github.refs[BRANCH]}:README.md") == (
        CONFLICT.rstrip("\n")
    )
    assert github.pulls[1]["auto_merge"] is None


def bot_commit(github: FakeGitHub, files: Mapping[str, str], message: str) -> str:
    """A commit of another bot of the release app on the branch of the update."""
    head = github.refs[BRANCH]

    def apply() -> None:
        for name, content in files.items():
            sha = github.git("hash-object", "-w", "--stdin", data=content.encode())
            github.git("update-index", "--add", "--cacheinfo", f"100644,{sha},{name}")

    commit = github.make_commit(github.write_tree(head, apply), [head], message)
    github.refs[BRANCH] = commit
    return commit


def test_a_later_run_keeps_the_commits_of_the_other_bots(github: FakeGitHub) -> None:
    # A release that waits for a person, on which the fix bot and the diagram bot
    # committed: the weekly run made it anew, the checks failed again, and the bots
    # committed once more.
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github, automerge=False)
    bot_commit(github, {"docs/merging.md": "Moved\n"}, "style: fix it")
    # Main moves on, and the branch bot brings it into the branch.
    fresh_checkout(github, {"src/app.py": "print(1)\n"})
    merge_main(github, APP)
    head = bot_commit(github, {"docs/a.svg": "<svg/>\n"}, "docs: draw the diagrams")
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    assert run(github, automerge=False) == (
        "Kept #1: the blueprint's v1.0.0 to v1.1.0."
    )

    assert github.refs[BRANCH] == head


@pytest.mark.parametrize(
    ("release", "files", "title"),
    [
        # A newer release.
        ("v1.2.0", {"README.md": "# Demo, updated\n"}, ""),
        # The same release with another change, as after one of main.
        (
            "v1.1.0",
            {"README.md": "# Demo, updated\n", "src/app.py": "print(1)\n"},
            "",
        ),
        # A branch that began with another commit.
        ("v1.1.0", {"README.md": "# Demo, updated\n"}, "style: fix it"),
    ],
)
def test_a_later_run_makes_any_other_update_anew(
    github: FakeGitHub, release: str, files: dict[str, str | bytes | None], title: str
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    if title:
        first = github.git("rev-parse", f"{github.refs[BRANCH]}^{{tree}}")
        github.refs[BRANCH] = github.make_commit(first, [github.refs["main"]], title)
    head = bot_commit(github, {"docs/merging.md": "Moved\n"}, "style: fix it")
    fresh_checkout(github)
    stage(github.root, release, files)

    assert run(github).startswith("Moved on #1: ")

    assert github.refs[BRANCH] != head
    assert (
        github.git("show", f"{github.refs[BRANCH]}:docs/merging.md") == "<<<<<<< ours"
    )


def test_a_commit_of_a_bot_that_the_checkout_lacks_makes_the_update_anew(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    bot_commit(github, {"docs/merging.md": "Moved\n"}, "style: fix it")
    fresh_checkout(github)
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    def lacks(root: Path, before: str, after: str) -> set[str]:
        raise OSError(f"git diff-tree: bad object {after}")

    monkeypatch.setattr(blueprint.update, "changed_paths", lacks)

    assert run(github).startswith("Moved on #1: ")


# --------------------------------------------------------------------------- deleted files


def test_a_file_that_the_repository_deleted_stays_deleted(github: FakeGitHub) -> None:
    # A sample of the template with a name that Git could take for a pattern, which
    # the project deleted: copier update writes a file of _skip_if_exists anew.
    sample = {"src/greet.ts": "greet\n", "src/[a].ts": "a\n"}
    write(rendered(github.root), sample)
    stage(github.root, "v1.1.0", {**sample, "src/new.ts": "new\n"})

    assert run(github) == (
        "Opened #1: the blueprint's v1.0.0 to v1.1.0.\n"
        "The update left these files of the project away, which this repository had"
        " deleted:\n- `src/[a].ts`\n- `src/greet.ts`"
    )

    files = tree(github.root, github.refs[BRANCH])
    assert "src/new.ts" in files
    assert not files.keys() & sample.keys()
    assert "greet.ts" not in github.pulls[1]["body"]
    assert not (github.root / "src/greet.ts").exists()


def test_without_the_rendering_a_new_file_comes(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"src/greet.ts": "greet\n"})

    assert run(github, with_rendering=False).endswith("v1.0.0 to v1.1.0.")

    assert "src/greet.ts" in tree(github.root, github.refs[BRANCH])


# --------------------------------------------------------------------------- dropped changes

LOGO = b"\x89PNG\r\n\x1a\n\x00\x01"
DROPPED = "\n### Changes of this repository that the update drops\n"


def test_an_update_that_drops_changes_of_the_repository_waits(
    github: FakeGitHub,
) -> None:
    # The blueprint made these files, and this repository changed each of them since.
    write(rendered(github.root), {"logo.png": LOGO, "gone.txt": "gone\n"})
    fresh_checkout(
        github,
        {"logo.png": LOGO + b"ours", "gone.txt": "gone, ours\n", "old.txt": "ours\n"},
    )
    # The release replaces the logo, deletes gone.txt and renames old.txt, and copier
    # update takes each from the release as it is, without a marker.
    stage(
        github.root,
        "v1.1.0",
        {
            "logo.png": LOGO + b"theirs",
            "gone.txt": None,
            "old.txt": None,
            "new.txt": "old\n",
        },
    )

    assert run(github) == (
        "Opened #1: the blueprint's v1.0.0 to v1.1.0, dropping changes of this"
        " repository in 3 file(s), auto-merge off."
    )

    pull = github.pulls[1]
    assert pull["auto_merge"] is None
    assert pull["labels"] == [LABEL]
    assert not gh_calls(github)
    body = pull["body"]
    assert "### Conflicts" not in body
    assert (
        f"{DROPPED}\nThe release removes or replaces these files, which this"
        " repository had changed."
    ) in body
    assert (
        "\n- [ ] `gone.txt` (deleted)\n- [ ] `logo.png` (replaced)\n"
        "- [ ] `old.txt` (deleted)\n"
    ) in body
    # The new name of the renamed file is the blueprint's, not a dropped change.
    assert "- [ ] `new.txt`" not in body
    assert "\nIt waits for you to merge it. " in body


def test_an_update_of_files_as_the_blueprint_made_them_merges_itself(
    github: FakeGitHub,
) -> None:
    write(rendered(github.root), {"logo.png": LOGO, "gone.txt": "gone\n"})
    fresh_checkout(github, {"logo.png": LOGO, "gone.txt": "gone\n"})
    stage(
        github.root,
        "v1.1.0",
        {
            "logo.png": LOGO + b"theirs",
            "gone.txt": None,
            "old.txt": None,
            "new.txt": "old\n",
        },
    )

    assert run(github) == "Opened #1: the blueprint's v1.0.0 to v1.1.0."

    pull = github.pulls[1]
    assert pull["auto_merge"] == {"merge_method": "squash"}
    assert pull["labels"] == []
    assert DROPPED not in pull["body"]


def test_without_the_rendering_every_deleted_or_binary_file_waits(
    github: FakeGitHub,
) -> None:
    # A new binary file and a text file that copier merged line by line drop nothing.
    stage(
        github.root,
        "v1.1.0",
        {"old.txt": None, "README.md": "# Demo 2\n", "logo.png": LOGO},
    )

    assert run(github, with_rendering=False).endswith(
        ", dropping changes of this repository in 1 file(s), auto-merge off."
    )

    assert "\n- [ ] `old.txt` (deleted)\n" in github.pulls[1]["body"]
    assert "- [ ] `README.md`" not in github.pulls[1]["body"]


def test_a_file_that_the_blueprint_did_not_render_before_waits(
    github: FakeGitHub,
) -> None:
    (rendered(github.root) / "old.txt").unlink()
    stage(github.root, "v1.1.0", {"old.txt": None})

    run(github)

    assert "\n- [ ] `old.txt` (deleted)\n" in github.pulls[1]["body"]


def test_an_update_with_conflicts_and_dropped_changes_names_both(
    github: FakeGitHub,
) -> None:
    fresh_checkout(github, {"old.txt": "ours\n"})
    stage(github.root, "v1.1.0", {"README.md": CONFLICT, "old.txt": None})

    assert run(github) == (
        "Opened #1: the blueprint's v1.0.0 to v1.1.0, with conflicts in 1 file(s),"
        " dropping changes of this repository in 1 file(s), auto-merge off."
    )

    body = github.pulls[1]["body"]
    assert body.index("### Conflicts") < body.index(DROPPED)


def test_dropped_changes_hold_the_open_pull_request(github: FakeGitHub) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    assert github.pulls[1]["auto_merge"] is not None
    fresh_checkout(github, {"old.txt": "ours\n"})
    stage(github.root, "v1.2.0", {"old.txt": None})

    assert run(github).startswith("Moved on #1")

    assert github.pulls[1]["auto_merge"] is None
    assert github.pulls[1]["labels"] == [LABEL]
    # Before the branch moves, so that the dropped change can't merge on its own.
    assert github.calls.index(
        ("gh", f"pr merge 1 --repo {REPO} --disable-auto")
    ) < github.calls.index(("PATCH", f"repos/{REPO}/git/refs/heads/{BRANCH}"))


# --------------------------------------------------------------------------- pins

# Two commits and two digests, as the blueprint and Renovate pin them.
SHA_OURS, SHA_THEIRS = "a" * 40, "b" * 40
DIGEST_OURS, DIGEST_THEIRS = "c" * 64, "d" * 64


def hunk(ours: str, theirs: str) -> str:
    """A conflict of one line on each side, as `copier update --conflict inline`
    writes it: this repository's line first, the blueprint's after the divider."""
    return (
        f"<<<<<<< before updating\n{ours}\n=======\n{theirs}\n>>>>>>> after updating\n"
    )


def action(name: str, sha: str, version: str, indent: str = "      ") -> str:
    return f"{indent}- uses: {name}@{sha} # {version}"


@pytest.mark.parametrize(
    ("ours", "theirs", "name", "kept"),
    [
        # The night of v1.33.0: each repository's Renovate had moved past the release.
        (
            action("github/codeql-action/init", SHA_OURS, "v4.39.7"),
            action("github/codeql-action/init", SHA_THEIRS, "v4.39.6"),
            "github/codeql-action/init",
            "ours",
        ),
        # The blueprint is ahead.
        (
            action("googleapis/release-please-action", SHA_OURS, "v5.0.2"),
            action("googleapis/release-please-action", SHA_THEIRS, "v5.0.3"),
            "googleapis/release-please-action",
            "theirs",
        ),
        # Versions compare as numbers, not as text.
        (
            action("actions/checkout", SHA_OURS, "v4.39.9"),
            action("actions/checkout", SHA_THEIRS, "v4.39.10"),
            "actions/checkout",
            "theirs",
        ),
        (
            action("actions/checkout", SHA_OURS, "v5"),
            action("actions/checkout", SHA_THEIRS, "v4.9.9"),
            "actions/checkout",
            "ours",
        ),
        # A version without its v, as shivammathur/setup-php writes it.
        (
            action("shivammathur/setup-php", SHA_OURS, "2.40.0"),
            action("shivammathur/setup-php", SHA_THEIRS, "2.41.0"),
            "shivammathur/setup-php",
            "theirs",
        ),
        # An image pinned to its digest, with its version as its tag.
        (
            f"          ACTIONLINT: rhysd/actionlint:1.7.13@sha256:{DIGEST_OURS}",
            f"          ACTIONLINT: rhysd/actionlint:1.7.12@sha256:{DIGEST_THEIRS}",
            "rhysd/actionlint",
            "ours",
        ),
        (
            f"            ghcr.io/hadolint/hadolint:v2.17.0@sha256:{DIGEST_OURS} \\",
            f"            ghcr.io/hadolint/hadolint:v2.18.0@sha256:{DIGEST_THEIRS} \\",
            "ghcr.io/hadolint/hadolint",
            "theirs",
        ),
        (
            f'nextcloud="docker.io/library/nextcloud:35.0.5-apache@sha256:{DIGEST_OURS}"',
            f'nextcloud="docker.io/library/nextcloud:35.0.4-apache@sha256:{DIGEST_THEIRS}"',
            "docker.io/library/nextcloud",
            "ours",
        ),
        # The version of an image alone, behind its key.
        (
            f"          renovate-version: 45.47.0@sha256:{DIGEST_OURS}",
            f"          renovate-version: 45.48.1@sha256:{DIGEST_THEIRS}",
            "renovate-version",
            "theirs",
        ),
    ],
)
def test_a_conflict_of_a_pin_keeps_the_higher_version(
    ours: str, theirs: str, name: str, kept: str
) -> None:
    content = f"jobs:\n{hunk(ours, theirs)}end\n".encode()

    settled, pins = settle_pins(".github/workflows/ci.yml", content)

    line = ours if kept == "ours" else theirs
    assert settled == f"jobs:\n{line}\nend\n".encode()
    [pin] = pins
    assert pin.path == ".github/workflows/ci.yml"
    assert pin.name == name
    assert pin.ours_kept is (kept == "ours")
    assert pin.kept == (pin.ours if kept == "ours" else pin.theirs)


@pytest.mark.parametrize(
    ("ours", "theirs"),
    [
        # The same version at two commits: which one is right, only a person knows.
        (
            action("github/codeql-action/init", SHA_OURS, "v4.39.7"),
            action("github/codeql-action/init", SHA_THEIRS, "v4.39.7"),
        ),
        (
            action("actions/checkout", SHA_OURS, "v4"),
            action("actions/checkout", SHA_THEIRS, "v4.0.0"),
        ),
        (
            f"          IMAGE: alpine:3.25@sha256:{DIGEST_OURS}",
            f"          IMAGE: alpine:3.25@sha256:{DIGEST_THEIRS}",
        ),
        # Another action, another indentation, another way to write the version.
        (
            action("github/codeql-action/init", SHA_OURS, "v4.39.7"),
            action("github/codeql-action/analyze", SHA_THEIRS, "v4.39.6"),
        ),
        (
            action("actions/checkout", SHA_OURS, "v7.0.2"),
            action("actions/checkout", SHA_THEIRS, "v7.0.1", indent="        "),
        ),
        (
            action("actions/checkout", SHA_OURS, "v7.0.2"),
            action("actions/checkout", SHA_THEIRS, "7.0.1"),
        ),
        # More than the pin on the line, or no version to read.
        (
            action("actions/checkout", SHA_OURS, "v7.0.2") + " (ours)",
            action("actions/checkout", SHA_THEIRS, "v7.0.1"),
        ),
        (
            action("actions/checkout", SHA_OURS, "main"),
            action("actions/checkout", SHA_THEIRS, "v7.0.1"),
        ),
        (
            "FROM mcr.microsoft.com/devcontainers/base:ubuntu-26.04"
            f"@sha256:{DIGEST_OURS}",
            "FROM mcr.microsoft.com/devcontainers/base:ubuntu-24.04"
            f"@sha256:{DIGEST_THEIRS}",
        ),
        (
            f"nextcloud=docker.io/library/nextcloud:35.0.5-fpm@sha256:{DIGEST_OURS}",
            f"nextcloud=docker.io/library/nextcloud:35.0.4-apache@sha256:{DIGEST_THEIRS}",
        ),
        # Lines that pin nothing.
        ("# Demo", "# Demo 2"),
    ],
)
def test_any_other_conflict_of_one_line_stays(ours: str, theirs: str) -> None:
    content = hunk(ours, theirs).encode()

    assert settle_pins("ci.yml", content) == (content, [])


def test_a_conflict_of_more_lines_or_of_bytes_that_are_no_text_stays() -> None:
    ours = action("actions/checkout", SHA_OURS, "v7.0.2")
    theirs = action("actions/checkout", SHA_THEIRS, "v7.0.1")
    longer = (
        f"<<<<<<< before updating\n{ours}\n{ours}\n=======\n{theirs}\n"
        ">>>>>>> after updating\n"
    ).encode()
    binary = hunk("\udcff", theirs).encode("utf-8", "surrogateescape")
    # A pin beside a line that differs in more, and two sides without a pin.
    beside = (
        f"<<<<<<< before updating\n{ours}\n  name: ours\n=======\n{theirs}\n"
        "  name: theirs\n>>>>>>> after updating\n"
    ).encode()
    alike = hunk(ours, ours).encode()
    # Markers of another merge, and markers that end no conflict.
    other = f"<<<<<<< ours\n{ours}\n=======\n{theirs}\n>>>>>>> theirs\n".encode()
    cut = hunk(ours, theirs).encode()[:-24]
    turned = (
        f"<<<<<<< before updating\n{ours}\n>>>>>>> after updating\n{theirs}\n=======\n"
    ).encode()

    for content in (longer, binary, beside, alike, other, cut, turned):
        assert settle_pins("ci.yml", content) == (content, [])


def test_a_conflict_that_git_joined_resolves_when_only_pins_differ() -> None:
    # Git joins two conflicts fewer than three lines apart, as the pins of
    # Harden-Runner and of the checkout at the start of every job.
    harden = "step-security/harden-runner"
    checkout = "actions/checkout"
    ours = [
        action(harden, SHA_OURS, "v2.24.1", indent="      "),
        "        with:",
        "          egress-policy: audit",
        action(checkout, SHA_OURS, "v7.0.1"),
    ]
    theirs = [
        action(harden, SHA_THEIRS, "v2.24.0", indent="      "),
        "        with:",
        "          egress-policy: audit",
        action(checkout, SHA_THEIRS, "v7.0.2"),
    ]
    content = hunk("\n".join(ours), "\n".join(theirs)).encode()

    settled, pins = settle_pins("ci.yml", content)

    assert settled.decode() == "\n".join([ours[0], *ours[1:3], theirs[3]]) + "\n"
    assert [(pin.name, pin.kept) for pin in pins] == [
        (harden, "v2.24.1"),
        (checkout, "v7.0.2"),
    ]


def test_a_file_keeps_the_conflicts_that_are_no_pins_and_its_line_endings() -> None:
    pinned = hunk(
        action("github/codeql-action/init", SHA_OURS, "v4.39.7"),
        action("github/codeql-action/init", SHA_THEIRS, "v4.39.6"),
    )
    text = hunk("  name: ours", "  name: theirs")
    content = f"a\n{pinned}b\n{text}c\n".replace("\n", "\r\n").encode()

    settled, pins = settle_pins("ci.yml", content)

    assert (
        settled
        == (
            "a\r\n" + action("github/codeql-action/init", SHA_OURS, "v4.39.7") + "\r\n"
            "b\r\n" + text.replace("\n", "\r\n") + "c\r\n"
        ).encode()
    )
    assert [pin.describe() for pin in pins] == [
        "`ci.yml`: `github/codeql-action/init` v4.39.7 (repository) vs v4.39.6"
        " (blueprint) -> kept v4.39.7"
    ]


CODEQL = ".github/workflows/codeql.yml"


def codeql(init: str, analyze: str, between: int = 4) -> str:
    """A workflow with two pins and as many lines between them."""
    settings = [
        "          languages: python",
        "          queries: security-extended",
        "          build-mode: none",
        "          config-file: .github/codeql.yml",
    ]
    lines = ["jobs:", "  analyze:", "    steps:", init, "        with:"]
    return "\n".join([*lines, *settings[: between - 1], analyze]) + "\n"


def test_an_update_that_conflicts_only_in_pins_merges_itself(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init = "github/codeql-action/init"
    analyze = "github/codeql-action/analyze"
    resolved = codeql(
        action(init, SHA_OURS, "v4.39.7"), action(analyze, SHA_THEIRS, "v4.39.8")
    )
    stage(
        github.root,
        "v1.1.0",
        {
            CODEQL: codeql(
                hunk(
                    action(init, SHA_OURS, "v4.39.7"),
                    action(init, SHA_THEIRS, "v4.39.6"),
                ).rstrip("\n"),
                hunk(
                    action(analyze, SHA_OURS, "v4.39.7"),
                    action(analyze, SHA_THEIRS, "v4.39.8"),
                ).rstrip("\n"),
            )
        },
    )
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    arguments = ["--repo", REPO, "update-commit", "--app", APP]
    arguments += ["--rendered", str(rendered(github.root))]

    assert cli.main(arguments, api=Api(github), root=github.root) == 0

    done = (
        "Opened #1: the blueprint's v1.0.0 to v1.1.0.\n"
        "The update kept the higher version of each pin that this repository and the"
        " blueprint had moved apart:\n"
        f"- `{CODEQL}`: `{init}` v4.39.7 (repository) vs v4.39.6 (blueprint) -> kept"
        " v4.39.7\n"
        f"- `{CODEQL}`: `{analyze}` v4.39.7 (repository) vs v4.39.8 (blueprint) -> kept"
        " v4.39.8"
    )
    assert summary.read_text(encoding="utf-8") == done + "\n"
    pull = github.pulls[1]
    assert pull["auto_merge"] is not None
    assert pull["labels"] == []
    assert "### Conflicts" not in pull["body"]
    assert (
        "\n### Pins kept at the higher version\n\nThis repository moved these pins as"
        " well, such as by its own Renovate, so the update conflicted only in their"
        " versions: the bot kept the higher version of each, and the checks of this"
        " pull request check it like every other change.\n\n"
        + "\n".join(done.splitlines()[2:])
        + "\n"
    ) in pull["body"]
    # The commit and the checkout hold the resolved file.
    assert git(github.root, "show", f"{github.refs[BRANCH]}:{CODEQL}") + "\n" == (
        resolved
    )
    assert (github.root / CODEQL).read_text(encoding="utf-8") == resolved


def test_a_conflict_beside_a_pin_still_waits(github: FakeGitHub) -> None:
    init = "github/codeql-action/init"
    stage(
        github.root,
        "v1.1.0",
        {
            CODEQL: hunk(
                action(init, SHA_OURS, "v4.39.7"), action(init, SHA_THEIRS, "v4.39.6")
            )
            + hunk("  name: ours", "  name: theirs"),
            "README.md": CONFLICT,
        },
    )

    assert run(github) == (
        "Opened #1: the blueprint's v1.0.0 to v1.1.0, with conflicts in 2 file(s),"
        " auto-merge off.\n"
        "The update kept the higher version of each pin that this repository and the"
        " blueprint had moved apart:\n"
        f"- `{CODEQL}`: `{init}` v4.39.7 (repository) vs v4.39.6 (blueprint) -> kept"
        " v4.39.7"
    )
    body = github.pulls[1]["body"]
    assert f"\n- [ ] `{CODEQL}`\n- [ ] `README.md`\n" in body
    assert body.index("### Conflicts") < body.index("### Pins kept")
    assert github.pulls[1]["auto_merge"] is None


def test_the_pins_of_files_without_markers_stay_as_they_are(root: Path) -> None:
    # The project's own lines like markers, in a file that the update doesn't touch,
    # and a deleted file.
    stage(root, "v1.1.0", {"old.txt": None})

    assert resolve_pins(root) == ()


def copier(cwd: Path, *arguments: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "copier", *arguments, "--defaults", "--quiet"],
        cwd=cwd,
        capture_output=True,
        check=True,
    )


@pytest.mark.parametrize("changed", [True, False])
def test_copier_takes_these_files_from_the_release_and_the_bot_tells(
    tmp_path: Path, changed: bool
) -> None:
    # A template whose v2.0.0 changes a line, a binary file, renames a file and
    # deletes one, with the version of Copier that the workflow runs.
    template = tmp_path / "template"
    git(template.parent, "init", "--quiet", "--initial-branch=main", template.name)
    write(
        template,
        {
            "copier.yml": "_answers_file: .copier-answers.yml\n",
            "{{ _copier_conf.answers_file }}.jinja": (
                "{{ _copier_answers|to_nice_yaml }}"
            ),
            "both.txt": "a\nb\n",
            "old_name.txt": "x\ny\n",
            "deleted.txt": "d\ne\n",
            "logo.png": LOGO,
        },
    )
    git(template, "add", "--all")
    git(template, "commit", "--quiet", "-m", "1")
    git(template, "tag", "v1.0.0")
    git(template, "mv", "old_name.txt", "new_name.txt")
    write(template, {"both.txt": "a2\nb\n", "deleted.txt": None, "logo.png": LOGO * 2})
    git(template, "add", "--all")
    git(template, "commit", "--quiet", "-m", "2")
    git(template, "tag", "v2.0.0")
    project = tmp_path / "project"
    copier(tmp_path, "copy", "--vcs-ref", "v1.0.0", template.as_posix(), project.name)
    git(project, "init", "--quiet", "--initial-branch=main")
    git(project, "add", "--all")
    git(project, "commit", "--quiet", "-m", "The start")
    if changed:
        write(
            project,
            {
                "both.txt": "a3\nb\n",
                "old_name.txt": "x\ny\nz\n",
                "deleted.txt": "d\ne\nf\n",
                "logo.png": LOGO + b"ours",
            },
        )
        git(project, "commit", "--quiet", "--all", "-m", "Changes of the project")
    # The steps of the workflow.
    before = tmp_path / "rendered"
    before.mkdir()
    (before / ANSWERS).write_bytes((project / ANSWERS).read_bytes())
    copier(before, "recopy", "--overwrite", "--vcs-ref", "v1.0.0", ".")
    copier(project, "update", "--conflict", "inline", "--vcs-ref", "v2.0.0", ".")
    git(project, "add", "--all")

    update = Update.read(project, rendered=before)

    if changed:
        assert update.conflicts == ("both.txt",)
        assert update.dropped == ("deleted.txt", "logo.png", "old_name.txt")
    else:
        assert update.conflicts == ()
        assert update.dropped == ()
    assert update.waits is changed


def test_copier_writes_a_deleted_file_of_the_project_anew_and_the_bot_takes_it_out(
    tmp_path: Path,
) -> None:
    # As the update to v1.33.0 brought back the sample code that a project had
    # deleted, with the version of Copier that the workflow runs.
    template = tmp_path / "template"
    git(template.parent, "init", "--quiet", "--initial-branch=main", template.name)
    write(
        template,
        {
            "copier.yml": (
                "_answers_file: .copier-answers.yml\n_skip_if_exists: [/src]\n"
            ),
            "{{ _copier_conf.answers_file }}.jinja": (
                "{{ _copier_answers|to_nice_yaml }}"
            ),
            "both.txt": "a\n",
            "blueprint.txt": "b\n",
            "src/greet.ts": "greet\n",
        },
    )
    git(template, "add", "--all")
    git(template, "commit", "--quiet", "-m", "1")
    git(template, "tag", "v1.0.0")
    write(template, {"both.txt": "a2\n", "src/new.ts": "new\n"})
    git(template, "add", "--all")
    git(template, "commit", "--quiet", "-m", "2")
    git(template, "tag", "v2.0.0")
    project = tmp_path / "project"
    copier(tmp_path, "copy", "--vcs-ref", "v1.0.0", template.as_posix(), project.name)
    git(project, "init", "--quiet", "--initial-branch=main")
    write(project, {"src/greet.ts": None, "blueprint.txt": None})
    git(project, "add", "--all")
    git(project, "commit", "--quiet", "-m", "The start, without the sample")
    before = tmp_path / "rendered"
    before.mkdir()
    (before / ANSWERS).write_bytes((project / ANSWERS).read_bytes())
    copier(before, "recopy", "--overwrite", "--vcs-ref", "v1.0.0", ".")
    copier(project, "update", "--conflict", "inline", "--vcs-ref", "v2.0.0", ".")
    git(project, "add", "--all")
    brought = {change.path for change in Update.read(project, rendered=before).changes}
    assert brought == {ANSWERS, "both.txt", "src/greet.ts", "src/new.ts"}

    assert leave_deleted(project, before) == ("src/greet.ts",)

    update = Update.read(project, rendered=before)
    assert {change.path for change in update.changes} == brought - {"src/greet.ts"}


@pytest.mark.parametrize("between", [4, 2])
def test_copier_leaves_a_conflict_of_a_pin_that_the_bot_resolves(
    tmp_path: Path, between: int
) -> None:
    # The template moves two actions, and the project's Renovate moved them further,
    # with the version of Copier that the workflow runs. Its git merge-file joins two
    # conflicts fewer than three lines apart into one, which resolves as well.
    init = "github/codeql-action/init"
    analyze = "github/codeql-action/analyze"
    template = tmp_path / "template"
    git(template.parent, "init", "--quiet", "--initial-branch=main", template.name)
    start = codeql(
        action(init, "1" * 40, "v4.39.5"),
        action(analyze, "1" * 40, "v4.39.5"),
        between,
    )
    write(
        template,
        {
            "copier.yml": "_answers_file: .copier-answers.yml\n",
            "{{ _copier_conf.answers_file }}.jinja": (
                "{{ _copier_answers|to_nice_yaml }}"
            ),
            CODEQL: start,
            "README.md": "# Demo\n",
        },
    )
    git(template, "add", "--all")
    git(template, "commit", "--quiet", "-m", "1")
    git(template, "tag", "v1.0.0")
    write(
        template,
        {
            CODEQL: codeql(
                action(init, SHA_THEIRS, "v4.39.6"),
                action(analyze, SHA_THEIRS, "v4.39.6"),
                between,
            ),
            "README.md": "# Demo of the blueprint\n",
        },
    )
    git(template, "commit", "--quiet", "--all", "-m", "2")
    git(template, "tag", "v2.0.0")
    project = tmp_path / "project"
    copier(tmp_path, "copy", "--vcs-ref", "v1.0.0", template.as_posix(), project.name)
    git(project, "init", "--quiet", "--initial-branch=main")
    git(project, "add", "--all")
    git(project, "commit", "--quiet", "-m", "The start")
    ours = codeql(
        action(init, SHA_OURS, "v4.39.7"), action(analyze, SHA_OURS, "v4.39.7"), between
    )
    write(project, {CODEQL: ours, "README.md": "# Demo of the project\n"})
    git(project, "commit", "--quiet", "--all", "-m", "Renovate")
    copier(project, "update", "--conflict", "inline", "--vcs-ref", "v2.0.0", ".")
    git(project, "add", "--all")

    pins = resolve_pins(project)
    update = Update.read(project, pins=pins)

    assert [pin.describe() for pin in pins] == [
        f"`{CODEQL}`: `{init}` v4.39.7 (repository) vs v4.39.6 (blueprint) -> kept"
        " v4.39.7",
        f"`{CODEQL}`: `{analyze}` v4.39.7 (repository) vs v4.39.6 (blueprint) -> kept"
        " v4.39.7",
    ]
    assert update.pins == pins
    # The page conflicts as before, the workflow no longer.
    assert update.conflicts == ("README.md",)
    assert (project / CODEQL).read_text(encoding="utf-8") == ours
    assert git(project, "diff", "--cached", "--name-only", "HEAD", "--", CODEQL) == ""


# --------------------------------------------------------------------------- modes


def stage_modes(github: FakeGitHub) -> None:
    stage(
        github.root,
        "v1.1.0",
        {
            "README.md": "# Demo, updated\n",
            "scripts/new.sh": "#!/bin/sh\n",
            "scripts/check.sh": "#!/bin/sh\nexit 0\n",
            "img/logo.png": b"\x89PNG\r\n\x1a\n\x00\xff\xfe",
            "old.txt": None,
        },
        executable=["scripts/new.sh"],
        regular=["scripts/check.sh"],
    )
    target = git(github.root, "hash-object", "-w", "--stdin", data=b"README.md")
    git(github.root, "update-index", "--add", "--cacheinfo", f"120000,{target},link")


def test_the_modes_of_the_files_reach_the_repository(github: FakeGitHub) -> None:
    stage_modes(github)

    run(github)

    head = github.refs[BRANCH]
    assert git(github.root, "rev-parse", f"{head}^{{tree}}") == git(
        github.root, "write-tree"
    )
    files = tree(github.root, head)
    assert files["scripts/new.sh"] == "100755"
    assert files["scripts/check.sh"] == "100644"
    assert files["link"] == "120000"
    assert "old.txt" not in files
    # Only what isn't text goes as a blob of its own.
    assert requests(github, "POST", "git/blobs") == 1
    assert "mode" not in github.pulls[1]["body"]


def test_without_a_signed_commit_the_lost_modes_are_listed(
    github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.signed = False
    stage_modes(github)

    run(github)

    assert "::warning::GitHub didn't sign the commit" in capsys.readouterr().out
    # The commit of createCommitOnBranch, on a branch of its own that is gone again.
    assert github.calls.count(("POST", "graphql")) == 1
    assert set(github.refs) == {"main", BRANCH}
    assert requests(github, "DELETE", f"git/refs/heads/{BRANCH}-42") == 1
    head = github.refs[BRANCH]
    files = tree(github.root, head)
    assert files["scripts/new.sh"] == "100644"
    assert files["scripts/check.sh"] == "100755"
    assert git(github.root, "rev-parse", f"{head}:img/logo.png") == git(
        github.root, "rev-parse", ":img/logo.png"
    )
    body = github.pulls[1]["body"]
    assert (
        "```sh\n"
        "# link needs the mode 120000\n"
        "git update-index --chmod=-x -- scripts/check.sh\n"
        "git update-index --chmod=+x -- scripts/new.sh\n"
        "```\n"
    ) in body


def test_a_tree_unlike_the_checkout_is_not_committed(
    github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.tree_differs = True
    stage_modes(github)

    run(github)

    assert "::warning::GitHub made the tree" in capsys.readouterr().out
    assert requests(github, "POST", "git/commits") == 0
    assert github.calls.count(("POST", "graphql")) == 1


def test_a_failed_commit_takes_its_branch_away(github: FakeGitHub) -> None:
    github.signed = False
    github.graphql_fails = True
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    with pytest.raises(GitHubError, match="Something went wrong"):
        run(github)

    assert set(github.refs) == {"main"}
    assert github.pulls == {}


def test_a_large_update_makes_its_tree_in_steps(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    # GitHub times out a tree with more files inline than a step of the bot takes
    # (#931); a file too large for a step goes as a blob of its own.
    monkeypatch.setattr(blueprint.update, "TREE_BYTES", 40)
    github.tree_bytes = 40
    stage(
        github.root,
        "v1.1.0",
        {
            "docs/a.md": "a" * 30,
            "docs/b.md": "b" * 30,
            "docs/large.md": "l" * 50,
            "scripts/new.sh": "#!/bin/sh\n" * 3,
            "old.txt": None,
        },
        executable=["scripts/new.sh"],
    )

    run(github)

    assert requests(github, "POST", "git/trees") >= 3
    assert github.calls.count(("POST", "graphql")) == 0
    assert waits == []
    head = github.refs[BRANCH]
    assert git(github.root, "rev-parse", f"{head}^{{tree}}") == git(
        github.root, "write-tree"
    )
    files = tree(github.root, head)
    assert files["scripts/new.sh"] == "100755"
    assert "old.txt" not in files
    # The large file and the answers, which are larger than a step here.
    assert requests(github, "POST", "git/blobs") == 2


def test_a_tree_that_timed_out_is_asked_again(
    github: FakeGitHub, capsys: pytest.CaptureFixture[str], waits: list[float]
) -> None:
    github.tree_timeouts = 1
    stage_modes(github)

    run(github)

    assert (
        "::warning::GitHub timed out on a tree of the update" in capsys.readouterr().out
    )
    assert waits == [10]
    assert requests(github, "POST", "git/trees") == 2
    # The second try made the tree, with the modes of the files.
    assert github.calls.count(("POST", "graphql")) == 0
    assert tree(github.root, github.refs[BRANCH])["scripts/new.sh"] == "100755"


@pytest.mark.parametrize(
    ("fail", "tries", "waited"),
    [
        # GitHub times out every try of the tree.
        ({}, 3, [10, 30]),
        # Another error of GitHub isn't asked again.
        ({("POST", "git/trees"): 500}, 1, []),
        ({("POST", "git/commits"): 502}, 1, []),
    ],
)
def test_when_the_git_data_api_fails_create_commit_on_branch_commits_the_update(
    github: FakeGitHub,
    capsys: pytest.CaptureFixture[str],
    waits: list[float],
    fail: dict[tuple[str, str], int],
    tries: int,
    waited: list[float],
) -> None:
    github.tree_timeouts = 0 if fail else 10
    github.fail.update(fail)
    stage_modes(github)

    assert run(github) == "Opened #1: the blueprint's v1.0.0 to v1.1.0."

    assert "::warning::The Git Data API failed on the commit of the update" in (
        capsys.readouterr().out
    )
    assert requests(github, "POST", "git/trees") == tries
    assert waits == waited
    assert github.calls.count(("POST", "graphql")) == 1
    assert set(github.refs) == {"main", BRANCH}
    head = github.refs[BRANCH]
    files = tree(github.root, head)
    assert files["scripts/new.sh"] == "100644"
    assert "old.txt" not in files
    assert "git update-index --chmod=+x -- scripts/new.sh" in github.pulls[1]["body"]


def test_the_modes_that_create_commit_on_branch_loses() -> None:
    changes = [
        Change("new.sh", "000000", "100755", "a"),
        Change("new.txt", "000000", "100644", "b"),
        Change("same.sh", "100755", "100755", "c"),
        Change("check.sh", "100755", "100644", "d"),
        Change("gone.sh", "100755", "000000", "0"),
    ]

    assert [change.path for change in lost_modes(changes)] == ["new.sh", "check.sh"]
    assert mode_command(Change("a b", "000000", "100755", "a")) == (
        "git update-index --chmod=+x -- 'a b'"
    )


def test_the_release_of_answers_without_one() -> None:
    assert answered_release("project_name: Demo\n") == ""


# --------------------------------------------------------------------------- the description


def published(tag: str, notes: str = "", **fields: Any) -> dict[str, Any]:
    """A release of the blueprint as GitHub lists it."""
    return {
        "tag_name": tag,
        "html_url": f"https://github.com/{SOURCE}/releases/tag/{tag}",
        "published_at": "2026-10-14T06:40:52Z",
        "body": notes,
        "draft": False,
        "prerelease": False,
        **fields,
    }


# The notes of a release of the blueprint: the text of its changelog, then the list of
# every pull request that release-please wrote.
WRITTEN = (
    "### Features\n"
    "\n"
    "- **Dark mode:** every page follows the system (#183), thanks to @someone.\n"
    "  Run `gh pr view #7 --repo @x` to see it.\n"
    "\n"
    "```sh\n"
    "# Turn it on\n"
    "blueprint.py dark #9 @nobody\n"
    "```\n"
    "\n"
    "## Every pull request of this release\n"
    "\n"
    "### Features\n"
    "\n"
    "- dark mode (#183)\n"
)
# The notes of a release that release-please wrote alone.
GENERATED = (
    f"## [1.2.0](https://github.com/{SOURCE}/compare/v1.1.0...v1.2.0) (2026-10-13)\n"
    "\n"
    "\n"
    "### Bug fixes\n"
    "\n"
    f"* keep the branch ([#12](https://github.com/{SOURCE}/issues/12))\n"
)


def test_the_description_shows_the_notes_of_every_release_it_brings(
    github: FakeGitHub,
) -> None:
    github.releases[SOURCE] = [
        published("v1.4.0", "Not yet.", draft=True),
        published("v1.3.0", WRITTEN),
        published("v1.3.0-beta.1", "A beta.", prerelease=True),
        published("nightly", "No version."),
        published("v1.2.0", GENERATED, published_at="2026-10-13T10:00:00Z"),
        # A release without notes, a date or a page.
        {"tag_name": "v1.1.0", "draft": False, "prerelease": False},
        published("v1.0.0", "The release that the repository has."),
        published("v0.9.0", "Older still."),
    ]
    stage(
        github.root,
        "v1.3.0",
        {"README.md": "# Demo, updated\n", "new.txt": "new\n", "old.txt": None},
    )

    run(github)

    release = f"https://github.com/{SOURCE}/releases/tag"
    assert github.pulls[1]["body"] == (
        f"Brings the repository from the blueprint's v1.0.0 to [v1.3.0]({release}/v1.3.0)"
        " with `copier update`.\n"
        "\n"
        "[Every change of the blueprint from v1.0.0 to v1.3.0]"
        f"(https://github.com/{SOURCE}/compare/v1.0.0...v1.3.0)\n"
        "\n"
        "### What the blueprint brings\n"
        "\n"
        "The notes of the 3 releases since v1.0.0, the newest first:\n"
        "\n"
        "<details>\n"
        "<summary>v1.3.0 · 2026-10-14</summary>\n"
        "\n"
        # A level below the headings of the description; the references name the
        # blueprint's issues, and nobody hears of every update; code stays as it is.
        "#### Features\n"
        "\n"
        f"- **Dark mode:** every page follows the system ({SOURCE}#183), thanks to"
        " @&#8203;someone.\n"
        "  Run `gh pr view #7 --repo @x` to see it.\n"
        "\n"
        "```sh\n"
        "# Turn it on\n"
        "blueprint.py dark #9 @nobody\n"
        "```\n"
        "\n"
        f"[The release v1.3.0]({release}/v1.3.0)\n"
        "\n"
        "</details>\n"
        "\n"
        "<details>\n"
        "<summary>v1.2.0 · 2026-10-13</summary>\n"
        "\n"
        "#### Bug fixes\n"
        "\n"
        f"* keep the branch ([#12](https://github.com/{SOURCE}/issues/12))\n"
        "\n"
        f"[The release v1.2.0]({release}/v1.2.0)\n"
        "\n"
        "</details>\n"
        "\n"
        "<details>\n"
        "<summary>v1.1.0</summary>\n"
        "\n"
        "The release has no notes.\n"
        "\n"
        f"[The release v1.1.0]({release}/v1.1.0)\n"
        "\n"
        "</details>\n"
        "\n"
        "### The files it changes\n"
        "\n"
        "<details>\n"
        "<summary>4 files</summary>\n"
        "\n"
        "- `.copier-answers.yml`\n"
        "- `README.md`\n"
        "- `new.txt` (new)\n"
        "- `old.txt` (deleted)\n"
        "\n"
        "</details>\n"
        "\n"
        "---\n"
        "\n"
        "It merges itself once every check passes. To review every update before it"
        " merges, set the repository variable `BLUEPRINT_AUTOMERGE` to `off`. A newer"
        " release of the blueprint moves this pull request on. Once you commit to its"
        " branch, the bot leaves it to you.\n"
    )
    assert (
        github.calls.count(("GET", f"repos/{SOURCE}/releases?per_page=100&page=1")) == 1
    )


def test_a_newer_release_brings_its_notes_to_the_open_pull_request(
    github: FakeGitHub,
) -> None:
    github.releases[SOURCE] = [published("v1.1.0", "### Features\n\n- One.\n")]
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    run(github)
    assert "The notes of v1.1.0:\n" in github.pulls[1]["body"]
    github.releases[SOURCE].insert(0, published("v1.2.0", "### Features\n\n- Two.\n"))
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    run(github)

    body = github.pulls[1]["body"]
    assert "The notes of the 2 releases since v1.0.0, the newest first:" in body
    assert body.index("- Two.") < body.index("- One.")


def test_an_update_from_past_a_release_compares_from_its_commit(
    github: FakeGitHub,
) -> None:
    # Copier names a version past a tag as git describe does.
    fresh_checkout(github, {ANSWERS: answers("v1.0.0-2-g1234abc")})
    github.releases[SOURCE] = [
        published("v1.1.0", "- One."),
        published("v1.0.0", "- Had."),
    ]
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    run(github)

    body = github.pulls[1]["body"]
    assert f"(https://github.com/{SOURCE}/compare/1234abc...v1.1.0)" in body
    assert "The notes of v1.1.0:" in body
    assert "- Had." not in body


def test_an_update_from_no_version_shows_the_notes_of_its_release(
    github: FakeGitHub,
) -> None:
    fresh_checkout(github, {ANSWERS: answers("1234abc")})
    github.releases[SOURCE] = [
        published("v1.1.0", "- One."),
        published("v1.0.0", "- Older."),
    ]
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    run(github)

    body = github.pulls[1]["body"]
    assert "The notes of v1.1.0:\n\n<details>" in body
    assert "- Older." not in body


def test_an_update_to_the_release_it_has_shows_no_notes(github: FakeGitHub) -> None:
    github.releases[SOURCE] = [published("v1.0.0", "- Had.")]
    stage(github.root, "v1.0.0", {"README.md": "# Demo, again\n"})

    run(github)

    body = github.pulls[1]["body"]
    assert "Every change of the blueprint" not in body
    assert "What the blueprint brings" not in body


def test_releases_that_github_doesnt_list_leave_a_link(
    github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.fail[("GET", f"repos/{SOURCE}/releases?per_page=100&page=1")] = 403
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    assert run(github) == "Opened #1: the blueprint's v1.0.0 to v1.1.0."

    assert f"::warning::GitHub didn't list the releases of {SOURCE}" in (
        capsys.readouterr().out
    )
    assert (
        f"GitHub didn't list the releases of {SOURCE} to the bot, so their notes are"
        f" missing here: [its releases](https://github.com/{SOURCE}/releases)"
    ) in github.pulls[1]["body"]


def test_versions_and_what_names_none(github: FakeGitHub) -> None:
    assert version_key("v1.2.3") == (1, 2, 3, 1)
    assert version_key("1.2.3") == (1, 2, 3, 1)
    # A prerelease comes before its release.
    assert version_key("v1.2.3-beta.1") == (1, 2, 3, 0)
    assert version_key("main") is None
    # An update to a branch brings no release whose notes it could show.
    assert releases_between(Api(github), SOURCE, "v1.0.0", "main") == []
    assert github.calls == []


def an_update(changes: int = 1, conflicts: Sequence[str] = ()) -> Update:
    """An update from v1.0.0 to v1.2.0 that changes so many files."""
    return Update(
        source=SOURCE,
        base="a" * 40,
        base_tree="b" * 40,
        tree="c" * 40,
        before="v1.0.0",
        after="v1.2.0",
        changes=tuple(
            Change(f"file-{number}.txt", REGULAR, REGULAR, "d" * 40)
            for number in range(changes)
        ),
        conflicts=tuple(conflicts),
    )


def a_release(tag: str, notes: str) -> Release:
    return Release(tag, f"https://github.com/{SOURCE}/releases/tag/{tag}", "", notes)


def test_the_notes_of_a_release_keep_no_workflow_of_a_repository_from_starting() -> (
    None
):
    # They stand in the description of the update, the message of its commit on main, for
    # which GitHub would start neither the checks nor the release.
    notes = "- The words `[skip ci]`, [No CI] and\n\n```\n[actions skip]\n```\n"

    assert curated(notes, SOURCE) == (
        "- The words `skip ci`, No CI and\n\n```\nactions skip\n```"
    )


def test_a_block_of_code_in_the_notes_ends_at_its_own_fence() -> None:
    notes = (
        "````md\n```sh\n# One, for @someone\n```\n````\n\n"
        "~~~\n```\n# Two\n~~~ sh\n# Three\n~~~~\n# Four\n```a``` #5\n"
    )

    # What stands outside of the blocks moves a level down, and code stays as it is.
    assert curated(notes, SOURCE) == notes.rstrip("\n").replace(
        "# Four", "## Four"
    ).replace("#5", f"{SOURCE}#5")


def test_notes_too_long_for_the_description_become_links() -> None:
    releases = [a_release("v1.2.0", "a" * 40000), a_release("v1.1.0", "b" * 40000)]

    body = describe(an_update(), [], releases)

    assert len(body) <= BODY_LENGTH
    assert "<summary>v1.2.0</summary>" in body
    assert "<summary>v1.1.0</summary>" not in body
    assert (
        "These releases have more notes than the description of a pull request holds;"
        " their pages show them:\n"
        "\n"
        f"- [v1.1.0](https://github.com/{SOURCE}/releases/tag/v1.1.0)\n"
    ) in body


def test_a_description_longer_than_github_takes_is_cut() -> None:
    many = [f"{'deep/' * 20}file-{number}.txt" for number in range(1000)]

    body = describe(an_update(FILES + 5, conflicts=many), [])

    assert len(body) == BODY_LIMIT
    assert body.endswith(CUT)
    assert "### The files it changes" not in body


def test_the_files_beyond_the_list_are_counted() -> None:
    body = describe(an_update(FILES + 5), [])

    assert f"<summary>{FILES + 5} files</summary>" in body
    assert (
        f"- `file-{FILES - 1}.txt`\n- and 5 more, in the tab *Files changed*\n" in body
    )
    assert f"file-{FILES}.txt" not in body


def test_one_file_is_no_files() -> None:
    assert "<summary>1 file</summary>" in describe(an_update(), [])


# --------------------------------------------------------------------------- errors and the command line


def test_a_refused_request_stops_the_bot(github: FakeGitHub) -> None:
    github.fail[("POST", "pulls")] = 404
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    with pytest.raises(GitHubError, match="no answer to POST"):
        run(github)


def test_auto_merge_that_github_refuses_stops_the_bot(
    github: FakeGitHub, waits: list[float]
) -> None:
    github.merge_fails = 3
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    with pytest.raises(GitHubError, match="no auto-merge"):
        run(github)

    # The bot asked three times, with a wait before each try again, and the mark of
    # the auto-merge that it didn't get to stays for its next run.
    assert gh_calls(github) == [f"pr merge 1 --repo {REPO} --auto --squash"] * 3
    assert waits == [5, 15]
    assert github.pulls[1]["body"].startswith(f"{PENDING}\n")


def test_auto_merge_that_github_refuses_for_a_moment_turns_on(
    github: FakeGitHub, waits: list[float]
) -> None:
    github.merge_fails = 2
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    assert run(github) == "Opened #1: the blueprint's v1.0.0 to v1.1.0."

    assert github.pulls[1]["auto_merge"] == {"merge_method": "squash"}
    assert waits == [5, 15]
    # Once auto-merge is on, the mark goes, and the description says that it merges.
    body = github.pulls[1]["body"]
    assert PENDING not in body
    assert body.startswith("Brings the repository")
    assert "It merges itself once every check passes." in body


def test_a_later_run_turns_on_the_auto_merge_that_the_bot_never_got_to(
    github: FakeGitHub,
) -> None:
    github.merge_fails = 3
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    with pytest.raises(GitHubError, match="no auto-merge"):
        run(github)
    fresh_checkout(github)
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})

    # The run again finds the pull request without auto-merge and without a label,
    # but with the mark of its own unfinished run: nobody decided to turn it off.
    assert run(github) == "Kept #1: the blueprint's v1.0.0 to v1.1.0."

    assert github.pulls[1]["auto_merge"] == {"merge_method": "squash"}
    assert gh_calls(github)[-1] == f"pr merge 1 --repo {REPO} --auto --squash"
    assert PENDING not in github.pulls[1]["body"]
    assert "It merges itself once every check passes." in github.pulls[1]["body"]


def test_a_new_release_turns_on_the_auto_merge_that_the_bot_never_got_to(
    github: FakeGitHub,
) -> None:
    github.merge_fails = 3
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    with pytest.raises(GitHubError, match="no auto-merge"):
        run(github)
    fresh_checkout(github)
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated again\n"})

    assert run(github) == "Moved on #1: the blueprint's v1.0.0 to v1.2.0."

    assert github.pulls[1]["auto_merge"] == {"merge_method": "squash"}
    assert PENDING not in github.pulls[1]["body"]


def test_the_command_line(
    github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    stage(github.root, "v1.1.0", {"README.md": "# Demo, updated\n"})
    arguments = ["--repo", REPO, "update-commit", "--app", APP, "--automerge", "off"]
    # A repository made from a fork of the blueprint links the fork's release.
    arguments += ["--source", "Someone/blueprint"]
    arguments += ["--rendered", str(rendered(github.root))]

    assert cli.main(arguments, api=Api(github), root=github.root) == 0

    assert capsys.readouterr().out == "Opened #1: the blueprint's v1.0.0 to v1.1.0.\n"
    assert github.pulls[1]["auto_merge"] is None
    assert (
        "[v1.1.0](https://github.com/Someone/blueprint/releases/tag/v1.1.0)"
        in github.pulls[1]["body"]
    )


def test_an_update_of_main_meanwhile_needs_a_new_run(
    github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    stage(github.root, "v1.2.0", {"README.md": "# Demo, updated\n"})

    def update_by_hand() -> None:
        main = github.refs["main"]
        sha = github.git(
            "hash-object", "-w", "--stdin", data=answers("v1.1.0").encode()
        )

        def apply() -> None:
            github.git(
                "update-index", "--add", "--cacheinfo", f"100644,{sha},{ANSWERS}"
            )

        github.refs["main"] = github.make_commit(
            github.write_tree(main, apply), [main], "Update by hand"
        )

    github.on_commit = update_by_hand
    arguments = ["--repo", REPO, "update-commit", "--app", APP]

    assert cli.main(arguments, api=Api(github), root=github.root) == 2

    assert capsys.readouterr().err == (
        "blueprint.py: main moved from the blueprint's v1.0.0 to v1.1.0 while the bot"
        " worked; start it again to bring v1.2.0.\n"
    )
    assert BRANCH not in github.refs
    assert github.pulls == {}


def test_the_command_line_names_what_failed(
    tmp_path: Path,
    github: FakeGitHub,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A folder outside of every repository.
    folder = tmp_path / "folder"
    folder.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    arguments = ["--repo", REPO, "update-commit", "--app", APP]

    assert cli.main(arguments, api=Api(github), root=folder) == 2

    error = capsys.readouterr().err
    assert error.startswith("blueprint.py: git diff-index: ")
    assert "not a git repository" in error
