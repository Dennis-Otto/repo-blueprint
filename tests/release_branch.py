"""The branch of a release pull request on a simulated GitHub, for the tests of the
commit that the release bot makes of it (decision 1482)."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from typing import Any

REPO = "Dennis-Otto/demo"
BRANCH = "release-please--branches--main"
BASE = "b" * 40


class FakeGit:
    """The branch of a release pull request on GitHub: its commits, oldest first, on a
    commit of main, and the objects of Git that the bot makes."""

    def __init__(self, *messages: str) -> None:
        self.commits: dict[str, dict[str, Any]] = {}
        parent = BASE
        for number, message in enumerate(messages):
            sha = f"{number + 1:x}" * 40
            self.commits[sha] = self.commit(message, "t" * 40, parent)
            parent = sha
        self.head = parent
        self.made: list[tuple[str, Any]] = []
        self.forced: list[bool] = []
        self.moves = ""
        self.gone = False

    @staticmethod
    def commit(message: str, tree: str, parent: str) -> dict[str, Any]:
        return {"message": message, "tree": {"sha": tree}, "parents": [parent]}

    def on_the_branch(self) -> list[str]:
        """The messages of the commits that a merge would squash."""
        found, sha = [], self.head
        while sha != BASE:
            found.append(str(self.commits[sha]["message"]))
            [sha] = self.commits[sha]["parents"]
        return found[::-1]

    def answer(self, method: str, path: str, body: Any) -> Any:
        # Whatever the repository, as the steps of a workflow run in o/r.
        path = re.sub(r"^repos/[^/]+/[^/]+", "", path)
        if method == "GET":
            if path == f"/git/ref/heads/{BRANCH}":
                return (
                    None if self.gone else {"object": {"sha": self.moves or self.head}}
                )
            if path.startswith("/git/commits/"):
                return self.commits.get(path.rpartition("/")[2])
            if path.startswith("/compare/main..."):
                messages = [{"commit": {"message": m}} for m in self.on_the_branch()]
                return {"merge_base_commit": {"sha": BASE}, "commits": messages}
            assert path == ""
            return {"default_branch": "main"}
        self.made.append((path, body))
        if method == "PATCH":
            assert path == f"/git/refs/heads/{BRANCH}"
            self.head = body["sha"]
            self.forced.append(body["force"])
            return {}
        sha = f"{len(self.made):040x}"
        if path == "/git/commits":
            [parent] = body["parents"]
            # GitHub signs only a commit that names no author.
            assert set(body) == {"message", "tree", "parents"}
            self.commits[sha] = self.commit(body["message"], body["tree"], parent)
        return {"sha": sha}

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        found = self.answer(
            arguments[3], arguments[4], json.loads(body) if body else None
        )
        code = 404 if found is None else 200
        text = f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n{json.dumps(found or {})}"
        return subprocess.CompletedProcess(arguments, 0 if found else 1, text, "")
