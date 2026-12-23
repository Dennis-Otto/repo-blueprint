#!/usr/bin/env python3
"""The weekly report of the public repositories of an owner.

    python3 weekly.py --owner Dennis-Otto --out report.md

For the last full calendar week in UTC, from Monday 00:00 to the next Monday 00:00,
it shows for every public repository that is no fork and not archived what it
released, how many pull requests it merged and how many of them were updates of
dependencies, how many issues were opened and closed, how many runs failed on main
and the median time of its CI. It prints the title of the report
and writes its text. It reports nothing that isn't public anyway: no finding of code
scanning and no alert of Dependabot. The Weekly report workflow posts it in the
discussions of the blueprint.
https://github.com/Dennis-Otto/repo-blueprint
"""

from __future__ import annotations

import argparse
import sys
import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from blueprint.dependency_release import DEPENDENCY
from blueprint.github import Api, GitHubError
from dashboard import ci_workflow, median_minutes, repositories, workflow_files

# The releases of one page, newest first.
PAGE = 100


@dataclass
class Week:
    """What one repository did in the week."""

    repo: str
    releases: list[tuple[str, str]] = field(default_factory=list)
    merged: int = 0
    updates: int = 0
    opened: int = 0
    closed: int = 0
    failed: int = 0
    ci_minutes: float | None = None


def count(api: Api, query: str) -> int:
    """How many issues and pull requests the search finds: its total, not the items
    of a page, which are 100 at most."""
    found = api.get(f"search/issues?q={urllib.parse.quote(query)}&per_page=1") or {}
    return int(found.get("total_count", 0))


def search(api: Api, query: str) -> list[dict[str, Any]]:
    """The issues and pull requests that the search finds, from all its pages."""
    return api.get_all(f"search/issues?q={urllib.parse.quote(query)}&per_page=100")


def runs_of_main(api: Api, path: str) -> list[dict[str, Any]]:
    """The runs of workflows on main, from all pages of the list at path: a pull request
    from the main of a fork runs on a branch of that name too, and is none of them."""
    return [
        run
        for run in api.get_all(f"{path}&exclude_pull_requests=true&per_page=100")
        if not str(run.get("event", "")).startswith("pull_request")
    ]


def when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def week_before(now: datetime) -> tuple[datetime, datetime]:
    """The last full calendar week in UTC at the moment now: from the Monday 00:00
    before to the last Monday 00:00 at or before now, which it leaves out. Whatever
    hour GitHub starts the run at, and on whatever day it runs by hand, the week is
    the same, and two reports in a row meet exactly."""
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    until = midnight - timedelta(days=midnight.weekday())
    return until - timedelta(days=7), until


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def collect(api: Api, repo: str, since: datetime, until: datetime) -> Week:
    """The week of repo from since to until, which it leaves out, so that a report
    counts no hour of the last and leaves none out between them."""
    week = Week(repo)
    page = 1
    while True:
        # A week with more releases than a page reads on, since the run may come days
        # after the end of the week; it stops at a page that reaches before since.
        releases = api.get(f"repos/{repo}/releases?per_page={PAGE}&page={page}") or []
        older = False
        for release in releases:
            published = release.get("published_at")
            if not published:
                continue
            if when(published) < since:
                older = True
            elif when(published) < until:
                week.releases.append((release["tag_name"], release["html_url"]))
        if older or len(releases) < PAGE:
            break
        page += 1
    # A range of the search takes both of its ends, so it ends a second before until.
    window = f"{stamp(since)}..{stamp(until - timedelta(seconds=1))}"
    # The search takes 30 requests a minute, for all repositories together, so the one
    # that reads the titles counts the pull requests as well.
    merged = search(api, f"repo:{repo} is:pr is:merged merged:{window}")
    week.merged = len(merged)
    week.updates = sum(1 for pull in merged if DEPENDENCY.match(pull["title"]))
    week.opened = count(api, f"repo:{repo} is:issue created:{window}")
    week.closed = count(api, f"repo:{repo} is:issue closed:{window}")
    created = urllib.parse.quote(window)
    actions = f"repos/{repo}/actions"
    failed = f"{actions}/runs?branch=main&status=failure&created={created}"
    week.failed = len(runs_of_main(api, failed))
    ci = ci_workflow(workflow_files(api, repo))
    # Of the pull requests, which wait for it: a push to main mostly repeats nothing
    # and ends in seconds (decision 1472).
    passed = (
        f"{actions}/workflows/{ci}/runs?event=pull_request&status=success"
        f"&created={created}&per_page=100"
    )
    week.ci_minutes = median_minutes(api.get_all(passed))
    return week


def render(weeks: list[Week], owner: str, since: datetime, until: datetime) -> str:
    def name(repo: str) -> str:
        return f"[{repo.split('/', 1)[1]}](https://github.com/{repo})"

    lines = [
        f"What the public repositories of {owner} released, merged and fixed in the "
        f"week from Monday {since:%Y-%m-%d}, 00:00 UTC, to Monday {until:%Y-%m-%d}, "
        "00:00 UTC, from public data alone.",
        "",
        "| Repository | Releases | Pull requests merged | Updates among them "
        "| Issues opened | Issues closed | Failed runs on main | CI, median |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for week in weeks:
        ci = "" if week.ci_minutes is None else f"{week.ci_minutes:.0f} min"
        lines.append(
            f"| {name(week.repo)} | {len(week.releases)} | {week.merged} "
            f"| {week.updates} | {week.opened} | {week.closed} | {week.failed} | {ci} |"
        )
    totals = [
        sum(len(week.releases) for week in weeks),
        sum(week.merged for week in weeks),
        sum(week.updates for week in weeks),
        sum(week.opened for week in weeks),
        sum(week.closed for week in weeks),
        sum(week.failed for week in weeks),
    ]
    lines.append("| **All** | " + " | ".join(str(total) for total in totals) + " | |")
    lines += ["", "### Releases", ""]
    releases = [
        f"- {name(week.repo)} [{tag}]({url})"
        for week in weeks
        for tag, url in week.releases
    ]
    lines += releases or ["No release this week."]
    lines += [
        "",
        "<sub>The Weekly report workflow of the blueprint writes this every Monday; "
        "the [dashboard](https://dennis-otto.github.io/repo-blueprint/dashboard/) "
        "shows the current state.</sub>",
    ]
    return "\n".join([*lines, ""])


def main(
    argv: Sequence[str] | None = None,
    api: Api | None = None,
    now: datetime | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="weekly.py", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--owner", required=True, help="the account of the repositories"
    )
    parser.add_argument("--out", type=Path, required=True, help="the report to write")
    arguments = parser.parse_args(argv)
    api = api or Api()
    since, until = week_before(now or datetime.now(UTC))
    try:
        weeks = [
            collect(api, repo, since, until)
            for repo in repositories(api, arguments.owner)
        ]
    except GitHubError as error:
        print(f"weekly.py: {error}", file=sys.stderr)
        return 2
    arguments.out.write_text(
        render(weeks, arguments.owner, since, until), encoding="utf-8"
    )
    print(f"The week of {since:%Y-%m-%d} to {until:%Y-%m-%d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
