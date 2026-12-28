"""Tests of the template: documents."""

from __future__ import annotations

import configparser
import fnmatch
import glob
import itertools
import json
import os
import re
import shlex
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shell import BASH, in_bash
from workflow_steps import (
    condition_of,
    job_in,
    step_in,
)

from blueprint.best_practices import (
    anchors,
)
from test_template.rendering import (
    KINDS,
    ROOT,
    PullRequest,
    a_pull_request_on_a_newer_main,
    files_of,
    paths_of,
    render,
    runs_for,
    script_of,
    step_named,
    steps_using,
    values_of,
)


def remapper(project: Path) -> Callable[[str], str]:
    """The remaps of lychee.toml, as lychee applies them: the first rule whose regular
    expression matches a link changes it."""
    config = tomllib.loads((project / "lychee.toml").read_text(encoding="utf-8"))
    rules: list[tuple[re.Pattern[str], str]] = []
    for rule in config["remap"]:
        pattern, replacement = rule.split()
        # Lychee writes a group of the regular expression as $1, Python as \g<1>.
        rules.append((re.compile(pattern), re.sub(r"\$(\d)", r"\\g<\1>", replacement)))

    def remapped(url: str) -> str:
        for pattern, replacement in rules:
            if pattern.search(url):
                return pattern.sub(replacement, url)
        return url

    return remapped


def lychee_excludes(project: Path) -> list[str]:
    config = tomllib.loads((project / "lychee.toml").read_text(encoding="utf-8"))
    return [str(rule) for rule in config["exclude"]]


def test_the_link_check_leaves_out_the_website_that_a_new_repository_gets_later(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # The README links the website on GitHub Pages, which the Docs workflow publishes
    # only after a run on main: the first push would fail the link check without it.
    own = "^" + re.escape("https://dennis-otto.github.io/demo-project/")
    assert own in lychee_excludes(projects["generic"])
    assert re.search(own, "https://dennis-otto.github.io/demo-project/guide/")
    # The website of the owner, as the repository owner.github.io has it.
    site = render(
        tmp_path / "site",
        project_name="dennis-otto.github.io",
        project_slug="dennis-otto.github.io",
        description="A demo.",
        project_type="generic",
    )
    assert "^" + re.escape("https://dennis-otto.github.io/") in lychee_excludes(site)
    # Another website, or none, the check still checks: it is there from the start.
    for name, homepage in (("custom", "https://example.org/demo/"), ("none", "")):
        project = render(
            tmp_path / name,
            project_name="Demo Project",
            description="A demo.",
            project_type="generic",
            homepage=homepage,
        )
        # Everything else as the blueprint's own lychee.toml has it.
        assert (project / "lychee.toml").read_text(encoding="utf-8") == (
            ROOT / "lychee.toml"
        ).read_text(encoding="utf-8")


@pytest.mark.parametrize("kind", KINDS)
def test_the_link_check_leaves_out_only_the_cwe_that_refuses_the_ci(
    projects: dict[str, Path], kind: str
) -> None:
    # cwe.mitre.org gives the runners of GitHub no answer since 2026-10-23, so the
    # link to the CWE Top 25 of SECURITY.md failed the check on main of every
    # repository (#390).
    project = projects[kind]
    excludes = [re.compile(rule) for rule in lychee_excludes(project)]
    links = re.findall(
        r"\]\((https://cwe\.mitre\.org/[^)]*)\)",
        (project / "SECURITY.md").read_text(encoding="utf-8"),
    )
    assert links == ["https://cwe.mitre.org/top25/"]
    for url in (*links, "https://cwe.mitre.org/data/definitions/79.html"):
        assert any(rule.search(url) for rule in excludes), url
    # Only that site: a link to any other site that doesn't answer still fails, also
    # to one that looks like it, and the check accepts no timeout.
    for url in (
        "https://www.mitre.org/",
        "https://cve.mitre.org/",
        "https://example.org/https://cwe.mitre.org/top25/",
        "https://owasp.org/www-project-top-ten/",
    ):
        assert not any(rule.search(url) for rule in excludes), url
    config = tomllib.loads((project / "lychee.toml").read_text(encoding="utf-8"))
    assert config["accept"] == ["200..=299", "403", "429"]


def test_the_link_check_checks_the_anchors_that_it_can_see(
    projects: dict[str, Path],
) -> None:
    config = tomllib.loads(
        (projects["generic"] / "lychee.toml").read_text(encoding="utf-8")
    )
    # Every anchor of a link, also in the README of another repository.
    assert config["include_fragments"] == "anchor-only"
    remapped = remapper(projects["generic"])
    # GitHub draws #readme with a script; the check asks for the repository.
    assert remapped("https://github.com/owner/repo#readme") == (
        "https://github.com/owner/repo"
    )
    assert remapped("https://github.com/owner/repo/#readme") == (
        "https://github.com/owner/repo"
    )
    for url in (
        "https://github.com/owner/repo#start-a-repository",
        "https://github.com/owner/repo/tree/main#readme",
        "https://example.org/page#readme",
    ):
        assert remapped(url) == url
    # The anchors of the Markdown files of the repository, which --8<-- may put
    # together from others, are the build's to check; the file is still checked.
    assert remapped("file:///repo/docs/guide.md#kinds-of-projects") == (
        "file:///repo/docs/guide.md"
    )
    assert remapped("file:///repo/docs/page.html#part") == (
        "file:///repo/docs/page.html#part"
    )
    # A page of HTML of the repository is one of the built website, such as
    # cards.html of docs/cards.md, which the check docs checks there.
    excluded = [re.compile(pattern) for pattern in config["exclude"]]
    for url in (
        "file:///repo/docs/cards.html",
        "file:///repo/docs/cards.html#play",
        "file:///repo/docs/index.html?x=1",
    ):
        assert any(pattern.search(url) for pattern in excluded), url
    for url in (
        "file:///repo/docs/images/demo.png",
        "file:///repo/docs/cards.md",
        "https://example.org/page.html",
    ):
        assert not any(pattern.search(url) for pattern in excluded), url


def lychee_skips(project: Path) -> Callable[[str], bool]:
    """exclude_path of lychee.toml, as lychee 0.24 applies it: it leaves out a
    document when one of the regular expressions matches anywhere in its path, as the
    arguments of lychee name it, such as ./docs/guide.md for the pattern ./**/*.md."""
    config = tomllib.loads((project / "lychee.toml").read_text(encoding="utf-8"))
    rules = [re.compile(rule) for rule in config["exclude_path"]]
    return lambda path: any(rule.search(path) for rule in rules)


def test_the_link_check_leaves_out_only_the_folders_and_files_that_it_names(
    projects: dict[str, Path],
) -> None:
    read = (
        # A document whose name holds the name of a folder that the check leaves
        # out: a bare word of exclude_path left out every one of them (#749).
        "docs/decisions/0019-the-public-template.md",
        "docs/decisions/0000-template.md",
        ".github/pull_request_template.md",
        "templates/SUPPORT-notice.md",
        "docs/architecture/templates.md",
        "docs/decisions/0026-build-the-website-once.md",
        "docs/decisions/0004-prompts-without-a-vendor.md",
        "docs/distribution.md",
        "docs/decisions/0042-a-venv-for-each-python.md",
        "docs/keep-a-CHANGELOG.md",
        "docs/CHANGELOG.md.txt",
        # Only the blueprint's own template/, at the root of the repository.
        "docs/template/guide.md",
        "README.md",
    )
    left_out = (
        "CHANGELOG.md",
        "packages/app/CHANGELOG.md",
        "template/CLAUDE.md",
        "template/docs/decisions/0000-template.md",
        "LICENSES/MIT.md",
        "node_modules/package/README.md",
        "web/node_modules/package/README.md",
        "vendor/package/README.md",
        ".venv/lib/README.md",
        "build/guide.md",
        "docs/build/guide.md",
        "dist/README.md",
    )
    # The rules of the blueprint and of every kind, for each document as the pattern
    # ./**/*.md or the list of a pull request names it, and as one without ./ would.
    for project in (ROOT, *projects.values()):
        skips = lychee_skips(project)
        for path in read:
            assert not skips(path), (project, path)
            assert not skips(f"./{path}"), (project, path)
        for path in left_out:
            assert skips(path), (project, path)
            assert skips(f"./{path}"), (project, path)


# It asks Git for the files of the repository, which the copy of the mutation tests
# has none of.
@pytest.mark.mutation_unsafe
def test_the_link_check_reads_every_document_but_the_changelog_and_the_template(
    projects: dict[str, Path],
) -> None:
    # Every document of the blueprint and of a new repository of every kind, such as
    # docs/decisions/0000-template.md and the decisions with build in the name (#749).
    for project in (ROOT, *projects.values()):
        skips = lychee_skips(project)
        documents = [
            name
            for name in files_of(project)
            if name.endswith(".md") or re.fullmatch(r"docs/.+\.html", name)
        ]
        assert "docs/decisions/0000-template.md" in documents, project
        assert {name for name in documents if skips(f"./{name}")} == {
            name
            for name in documents
            if name == "CHANGELOG.md" or name.startswith("template/")
        }, project


BLUEPRINT_ANCHOR = re.compile(
    r"https://github\.com/Dennis-Otto/repo-blueprint"
    r"(?:/blob/main/(?P<path>[\w./-]+\.md))?#(?P<anchor>[\w-]+)"
)


# It asks Git for the files of the repository, which the copy of the mutation tests
# has none of.
@pytest.mark.mutation_unsafe
def test_every_link_to_a_heading_of_the_blueprint_finds_it() -> None:
    # A link to a heading of the README or another Markdown file of the blueprint,
    # in a file of the blueprint or of the template, such as the one at the top of
    # every .github/repository.toml, leads to that heading: GitHub drops an anchor
    # that it doesn't know without a word, and the link check reads no comment of a
    # TOML file. The released sections of the changelog stay as they were, and so do
    # the saved copies of the entries on bestpractices.dev, whose stale answers the
    # tests of its bot need.
    links: dict[tuple[str, str], str] = {}
    for name in files_of(ROOT):
        data = (ROOT / name).read_bytes()
        if (
            name == "CHANGELOG.md"
            or name.startswith("tests/data/bestpractices/")
            or b"Dennis-Otto/repo-blueprint" not in data
        ):
            continue
        for link in BLUEPRINT_ANCHOR.finditer(data.decode("utf-8")):
            links.setdefault((link["path"] or "README.md", link["anchor"]), name)
    assert ("docs/features/settings.md", "settings-as-code") in links
    assert ("SECURITY.md", "verify-a-release") in links
    # The roadmap leads each of its steps to its section of the changelog, whose
    # heading is a link: GitHub takes the anchor from the text that it shows.
    assert ("CHANGELOG.md", "100-2026-10-19") in links
    assert anchors(
        "## [1.0.0](https://github.com/o/r/compare/v0.13.3...v1.0.0) (2026-10-19)\n"
        "## Unreleased\n"
    ) == {"100-2026-10-19", "unreleased"}
    # GitHub draws #readme with a script, at the top of the README.
    broken = {
        f"{target}#{anchor}": name
        for (target, anchor), name in links.items()
        if anchor != "readme"
        and anchor not in anchors((ROOT / target).read_text(encoding="utf-8"))
    }
    assert not broken


def test_the_link_check_asks_for_a_file_of_github_where_github_answers(
    projects: dict[str, Path],
) -> None:
    # github.com answers the page of a file with 503 at times; raw.githubusercontent.com
    # has the same file, and answers 404 for a missing one as well.
    remapped = remapper(projects["generic"])

    raw = "https://raw.githubusercontent.com/owner/repo"
    blob = "https://github.com/owner/repo/blob"
    assert (
        remapped(f"{blob}/main/docs/guide.md#setup")
        == f"{raw}/main/docs/guide.md#setup"
    )
    assert remapped(f"{blob}/v1.0.0/LICENSE") == f"{raw}/v1.0.0/LICENSE"
    for url in (
        "https://github.com/owner/repo",
        "https://github.com/owner/repo/tree/main/docs",
        "https://github.com/owner/repo/issues/1",
    ):
        assert remapped(url) == url


def remaps_of_the_link_check(
    tmp_path: Path, event: str, base: str = "main"
) -> Callable[[str], str]:
    """Runs the step of the link check that calls lychee, for the event, with a
    stand-in for .github/lychee.sh that writes its arguments down, and returns the
    remaps that lychee applies then: those of its arguments before those of
    lychee.toml, of which the first rule that matches a link changes it."""
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/lychee.sh").write_text(
        'printf "%s\\n" "$@" > "$RUNNER_TEMP/arguments"\n',
        encoding="utf-8",
        newline="\n",
    )
    source = (ROOT / ".github/workflows/links.yml").read_text(encoding="utf-8")
    (tmp_path / "step.sh").write_text(
        script_of(source, "Check the links of the documentation"),
        encoding="utf-8",
        newline="\n",
    )
    assert BASH
    subprocess.run(
        [BASH, "-e", str(tmp_path / "step.sh")],
        cwd=tmp_path,
        env={
            **os.environ,
            "EVENT": event,
            "FILES": "'./README.md' ",
            "EVERY": "",
            "REPOSITORY": "Dennis-Otto/repo.blueprint",
            "SHA": "0123abcd",
            "BASE_REF": base if event == "pull_request" else "",
            "RUNNER_TEMP": tmp_path.as_posix(),
        },
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    arguments = (tmp_path / "arguments").read_text(encoding="utf-8").splitlines()
    report = arguments.index(f"{tmp_path.as_posix()}/links.md")
    assert arguments[report + 1 : report + 3] == ["--config", "lychee.toml"]
    assert arguments[-1] == "./README.md"
    rules = []
    for option, rule in itertools.pairwise(arguments):
        if option == "--remap":
            pattern, replacement = rule.split()
            rules.append(
                (re.compile(pattern), re.sub(r"\$(\d)", r"\\g<\1>", replacement))
            )
    configured = remapper(ROOT)

    def remapped(url: str) -> str:
        for pattern, replacement in rules:
            if pattern.search(url):
                return pattern.sub(replacement, url)
        return configured(url)

    return remapped


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_link_check_of_a_pull_request_reads_this_repository_at_its_merge_commit(
    tmp_path: Path,
) -> None:
    # A link to a file, a folder or a heading that the pull request adds is checked at
    # its merge commit, where it is, and not on main, where it is missing until the
    # merge (#1047): GitHub answered 404 for a workflow that the pull request added.
    # A link to a file that the pull request deletes is missing there as well.
    remapped = remaps_of_the_link_check(tmp_path, "pull_request")
    raw = "https://raw.githubusercontent.com/Dennis-Otto/repo.blueprint"
    github = "https://github.com/Dennis-Otto/repo.blueprint"
    for url, checked in (
        # Straight to raw.githubusercontent.com, as lychee.toml leads every file there.
        (
            f"{github}/blob/main/.github/workflows/quick-checks.yml",
            f"{raw}/0123abcd/.github/workflows/quick-checks.yml",
        ),
        (f"{github}/blob/main/docs/e2e.md#setup", f"{raw}/0123abcd/docs/e2e.md#setup"),
        (f"{raw}/main/docs/guide.md", f"{raw}/0123abcd/docs/guide.md"),
        (f"{github}/tree/main/demo#readme", f"{github}/tree/0123abcd/demo#readme"),
        (f"{github}/tree/main", f"{github}/tree/0123abcd"),
        (f"{github}/tree/main#readme", f"{github}/tree/0123abcd#readme"),
        # GitHub reads the name of the owner and of the repository in any case.
        (
            "https://github.com/dennis-otto/Repo.Blueprint/blob/main/README.md",
            f"{raw}/0123abcd/README.md",
        ),
    ):
        assert remapped(url) == checked, url
    # Another repository, branch or tag, as lychee.toml has it; the dot of the name is
    # no wildcard.
    other = "https://raw.githubusercontent.com/Dennis-Otto"
    for url, checked in (
        (
            "https://github.com/Dennis-Otto/other/blob/main/README.md",
            f"{other}/other/main/README.md",
        ),
        (
            "https://github.com/Dennis-Otto/repoXblueprint/blob/main/README.md",
            f"{other}/repoXblueprint/main/README.md",
        ),
        (
            f"{github}-extra/blob/main/README.md",
            f"{other}/repo.blueprint-extra/main/README.md",
        ),
        (f"{github}/blob/v1.0.0/LICENSE", f"{raw}/v1.0.0/LICENSE"),
        (f"{github}/blob/mainline/README.md", f"{raw}/mainline/README.md"),
        (f"{github}/tree/mainline", f"{github}/tree/mainline"),
        (f"{github}/tree/v1.0.0/docs", f"{github}/tree/v1.0.0/docs"),
        (f"{raw}/v1.0.0/README.md", f"{raw}/v1.0.0/README.md"),
        (f"{github}/issues/1", f"{github}/issues/1"),
        (f"{github}#readme", github),
    ):
        assert remapped(url) == checked, url


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_link_check_reads_the_base_branch_of_a_pull_request_at_its_merge_commit(
    tmp_path: Path,
) -> None:
    # A pull request into another branch checks the links to that branch at its merge
    # commit, and those to main as main has them.
    remapped = remaps_of_the_link_check(tmp_path, "pull_request", "release/1.x")
    raw = "https://raw.githubusercontent.com/Dennis-Otto/repo.blueprint"
    github = "https://github.com/Dennis-Otto/repo.blueprint"
    assert remapped(f"{github}/blob/release/1.x/README.md") == (
        f"{raw}/0123abcd/README.md"
    )
    assert remapped(f"{github}/blob/release/1x/README.md") == (
        f"{raw}/release/1x/README.md"
    )
    assert remapped(f"{github}/blob/main/README.md") == f"{raw}/main/README.md"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
def test_the_link_check_of_main_reads_this_repository_on_main(
    tmp_path: Path, event: str
) -> None:
    remapped = remaps_of_the_link_check(tmp_path, event)
    raw = "https://raw.githubusercontent.com/Dennis-Otto/repo.blueprint"
    github = "https://github.com/Dennis-Otto/repo.blueprint"
    assert remapped(f"{github}/blob/main/README.md") == f"{raw}/main/README.md"
    assert remapped(f"{raw}/main/README.md") == f"{raw}/main/README.md"
    assert remapped(f"{github}/tree/main/demo") == f"{github}/tree/main/demo"


def choose_the_documents_to_check(
    tmp_path: Path,
    changes: dict[str, str | None],
    event: str = "pull_request",
    workflow: str = "links.yml",
    step: str = "Choose the documents to check",
) -> tuple[dict[str, str], str]:
    """Runs the step of a workflow that chooses the documents, by default that of the
    link check, in a repository whose pull request makes the changes, as GitHub does,
    with tmp_path as its RUNNER_TEMP; returns its outputs and its summary."""
    source = (ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8")
    # The step gets the variables of its env: alone, each with the value of the event.
    values = {
        "EVENT": ("${{ github.event_name }}", event),
        "BASE_REF": ("${{ github.event.pull_request.base.ref }}", "main"),
    }
    variables = {}
    for name, expression in step_named(source, step)["env"].items():
        expected, variables[name] = values[name]
        assert expression == expected, name
    repository = a_pull_request_on_a_newer_main(tmp_path, changes, True).repository
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    output.touch()
    summary.touch()
    (tmp_path / "step.sh").write_text(
        script_of(source, step),
        encoding="utf-8",
        newline="\n",
    )
    assert BASH
    result = subprocess.run(
        [BASH, "-e", str(tmp_path / "step.sh")],
        cwd=repository,
        env={
            **os.environ,
            **variables,
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
            "RUNNER_TEMP": tmp_path.as_posix(),
        },
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    outputs = dict(
        line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines()
    )
    return outputs, summary.read_text(encoding="utf-8")


EVERY_DOCUMENT = {
    "files": "'./**/*.md' './.github/**/*.md' './docs/**/*.html'",
    "every": "true",
}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("changes", "event", "outputs"),
    [
        # The documents that the pull request adds or changes, by their paths, so that
        # none reads as an option.
        (
            {"docs/guide.md": "changed\n"},
            "pull_request",
            {"files": "'./docs/guide.md' "},
        ),
        (
            {"README.md": "changed\n", "docs/new.md": "new\n", "src/app.py": "\n"},
            "pull_request",
            {"files": "'./README.md' './docs/new.md' "},
        ),
        # A page of HTML of the website, such as one that leads to another address.
        (
            {"docs/dashboard/index.html": "<p>x</p>\n", "src/page.html": "\n"},
            "pull_request",
            {"files": "'./docs/dashboard/index.html' "},
        ),
        # The changelog alone is no document to check, and neither is code.
        ({"CHANGELOG.md": "changed\n", "src/app.py": "\n"}, "pull_request", {}),
        # Nor is a fragment of the changelog, which no document links to.
        ({"changelog.d/dark-mode.md": "### Features\n"}, "pull_request", {}),
        ({"changelog.d/old.md": None}, "pull_request", {}),
        (
            {"changelog.d/dark-mode.md": "x\n", "docs/guide.md": "changed\n"},
            "pull_request",
            {"files": "'./docs/guide.md' "},
        ),
        # New rules apply to every document.
        (
            {"lychee.toml": "max_retries = 5\n", "README.md": "x\n"},
            "pull_request",
            EVERY_DOCUMENT,
        ),
        # So does a new lychee, such as an update of its version by Renovate, which
        # changes no document.
        ({".github/lychee.sh": "# 0.25.0\n"}, "pull_request", EVERY_DOCUMENT),
        ({".github/download.sh": "# again\n"}, "pull_request", EVERY_DOCUMENT),
        # A document may link to a file that the pull request deletes or moves.
        ({"docs/guide.md": None}, "pull_request", EVERY_DOCUMENT),
        ({"docs/guide.md": "->docs/manual.md"}, "pull_request", EVERY_DOCUMENT),
        # lychee gets the names through a shell.
        ({"docs/it's $(here).md": "x\n"}, "pull_request", EVERY_DOCUMENT),
        # Main deleted and added a document since the base that the event names; that
        # is no change of the pull request.
        ({}, "pull_request", {}),
        # main and the weekly run check every document.
        ({"docs/guide.md": "changed\n"}, "push", EVERY_DOCUMENT),
        ({}, "schedule", EVERY_DOCUMENT),
    ],
)
def test_the_link_check_of_a_pull_request_reads_the_documents_it_changes(
    tmp_path: Path, changes: dict[str, str | None], event: str, outputs: dict[str, str]
) -> None:
    # A site that is down for a moment fails only the pull requests that link to it.
    chosen, summary = choose_the_documents_to_check(tmp_path, changes, event)

    assert chosen == outputs
    if not outputs:
        assert "changes no document" in summary


def documents_read_by(patterns: str, documents: list[str], folder: Path) -> set[str]:
    """The documents that the patterns of lychee read, as lychee 0.24 expands them: **
    and * pass over a hidden folder or file, whose name starts with a dot, unless the
    pattern names it, so ./**/*.md reads no .github/pull_request_template.md (lychee
    --dump-inputs). Python's glob does the same, in a folder of empty documents."""
    for name in documents:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).touch()
    return {
        Path(found).as_posix()
        for pattern in shlex.split(patterns)
        for found in glob.glob(pattern, root_dir=folder, recursive=True)
    }


# It asks Git for the files of the repository, which the copy of the mutation tests
# has none of.
@pytest.mark.mutation_unsafe
def test_the_full_link_check_reads_every_document_that_a_pull_request_checks(
    tmp_path: Path, projects: dict[str, Path]
) -> None:
    # main, the weekly run and a pull request that changes the rules read every
    # document that a pull request reads when it changes it, also those in .github/,
    # such as the template of a pull request: a link there that breaks later would
    # never show otherwise (#769). exclude_path leaves out the same ones of both.
    for index, project in enumerate((ROOT, *projects.values())):
        skips = lychee_skips(project)
        documents = [
            name
            for name in files_of(project)
            if (name.endswith(".md") or re.fullmatch(r"docs/.+\.html", name))
            and name != "CHANGELOG.md"
            and not name.startswith("changelog.d/")
            and not skips(f"./{name}")
        ]
        assert ".github/pull_request_template.md" in documents, project
        read = documents_read_by(
            EVERY_DOCUMENT["files"], documents, tmp_path / str(index)
        )
        assert set(documents) <= read, (project, sorted(set(documents) - read))


def test_the_checks_of_a_pull_request_compare_it_with_its_base_branch() -> None:
    # The base that the event of a pull request names can be older than the commit of
    # main that its branch starts on: the release bot builds its branch again on a
    # newer main, and the event keeps the old base. The base branch, which the checkout
    # fetches with the whole history, is current.
    lint = (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    links = (ROOT / ".github/workflows/links.yml").read_text(encoding="utf-8")
    for workflow, name in ((lint, "lint"), (links, "links")):
        job = job_in(workflow, name)
        assert "base.sha" not in values_of(job), name
        assert any(
            step.get("env", {}).get("BASE_REF")
            == "${{ github.event.pull_request.base.ref }}"
            for step in job["steps"]
        ), name
        depths = [
            str(step.get("with", {}).get("fetch-depth"))
            for step in steps_using(job, "actions/checkout")
        ]
        assert any(
            depth == "0" or "'pull_request' && '0' ||" in depth for depth in depths
        ), name


def check_the_sign_offs(
    tmp_path: Path,
    *signed_off: bool,
    author: str = "Dev <dev@example.com>",
    opened_by: str = "dev",
) -> tuple[PullRequest, subprocess.CompletedProcess[str]]:
    """Runs the DCO check, as GitHub does, on a pull request that the login opened_by
    opened and whose commits by the author each have a sign-off or not, on a newer main
    than the base that its event names."""
    lint = (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    step = step_in(job_in(lint, "lint"), "Check the sign-off of every commit")
    # The author of the pull request is who opened it, never who started the run, such
    # as a bot that runs the checks of a person's pull request again.
    assert step["env"] == {
        "BASE_REF": "${{ github.event.pull_request.base.ref }}",
        "HEAD_SHA": "${{ github.event.pull_request.head.sha }}",
        "PR_AUTHOR": "${{ github.event.pull_request.user.login }}",
    }
    pull_request = a_pull_request_on_a_newer_main(
        tmp_path, {}, *signed_off, author=author
    )
    (tmp_path / "step.sh").write_text(step["run"], encoding="utf-8", newline="\n")
    assert BASH
    return pull_request, subprocess.run(
        [BASH, "-e", str(tmp_path / "step.sh")],
        cwd=pull_request.repository,
        env={
            **os.environ,
            "BASE_REF": "main",
            "HEAD_SHA": pull_request.commits[-1],
            "PR_AUTHOR": opened_by,
        },
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("signed_off", [(True,), (True, True)])
def test_the_sign_off_check_passes_a_pull_request_on_a_newer_main(
    tmp_path: Path, signed_off: tuple[bool, ...]
) -> None:
    # The squash commit of main lacks the sign-off of its author, but it is no commit
    # of the pull request, though it came after the base that the event names.
    pull_request, result = check_the_sign_offs(tmp_path, *signed_off)

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"Checked the sign-off of {len(signed_off)} commit(s)." in result.stdout
    assert pull_request.squash not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("signed_off", [(False,), (True, False), (False, True)])
def test_the_sign_off_check_fails_a_commit_of_the_pull_request_without_one(
    tmp_path: Path, signed_off: tuple[bool, ...]
) -> None:
    pull_request, result = check_the_sign_offs(tmp_path, *signed_off)
    unsigned = pull_request.commits[signed_off.index(False)]

    assert result.returncode == 1
    assert (
        f"::error::Commit {unsigned} lacks the sign-off "
        "'Signed-off-by: Dev <dev@example.com>'. Commit with git commit -s."
    ) in result.stdout


BOT = "release-app[bot]"


BOT_AUTHOR = f"{BOT} <1+{BOT}@users.noreply.github.com>"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("signed_off", [(False,), (False, False)])
def test_the_sign_off_check_lets_a_bot_s_own_commits_through_in_its_pull_request(
    tmp_path: Path, signed_off: tuple[bool, ...]
) -> None:
    # A bot can't sign the certificate, which the answers of bestpractices.dev and
    # CONTRIBUTING.md say (issue 1092).
    pull_request, result = check_the_sign_offs(
        tmp_path, *signed_off, author=BOT_AUTHOR, opened_by=BOT
    )

    assert result.returncode == 0, result.stdout + result.stderr
    for commit in pull_request.commits:
        assert f"Accepted commit {commit} of {BOT} without a sign-off." in result.stdout
    assert f"Checked the sign-off of {len(signed_off)} commit(s)." in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("author", "opened_by", "lacking"),
    [
        # A person's commit in the pull request of a bot.
        ("Dev <dev@example.com>", BOT, "Dev <dev@example.com>"),
        # A commit in the name of the bot in a person's pull request.
        (BOT_AUTHOR, "dev", BOT_AUTHOR),
        # A commit in the name of another bot in the pull request of a bot.
        (BOT_AUTHOR, "other-app[bot]", BOT_AUTHOR),
    ],
)
def test_the_sign_off_check_lets_no_other_commit_through_without_one(
    tmp_path: Path, author: str, opened_by: str, lacking: str
) -> None:
    pull_request, result = check_the_sign_offs(
        tmp_path, False, author=author, opened_by=opened_by
    )

    assert result.returncode == 1
    assert (
        f"::error::Commit {pull_request.commits[0]} lacks the sign-off "
        f"'Signed-off-by: {lacking}'. Commit with git commit -s."
    ) in result.stdout
    assert "Accepted commit" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("changes", "documents"),
    [
        # Main deleted and added a document since the base that the event names.
        ({}, []),
        (
            {
                "docs/guide.md": "changed\n",
                "docs/a new guide.md": "new\n",
                "CHANGELOG.md": "x\n",
            },
            ["docs/a new guide.md", "docs/guide.md"],
        ),
    ],
)
def test_the_prose_hints_give_vale_the_documents_that_the_pull_request_changes(
    tmp_path: Path, changes: dict[str, str | None], documents: list[str]
) -> None:
    lint = (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    # The step before finds the documents; the hints run only when it found some.
    outputs, _ = choose_the_documents_to_check(
        tmp_path, changes, workflow="lint.yml", step="Find the changed documents"
    )
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    # npm installs nothing; docker writes down the documents that Vale gets, and cspell
    # those that it gets. Both answer as the tools do, each with a hint at a document
    # that the pull request changes.
    cspell = tmp_path / "repository/.github/prose/node_modules/.bin/cspell"
    cspell.parent.mkdir(parents=True)
    for tool, answer in {
        stubs / "npm": "",
        stubs
        / "docker": "docs/guide.md:3:9:write-good.Weasel:'very' is a weasel word!",
        cspell: "docs/a new guide.md:1:5 - Unknown word (teh)",
    }.items():
        tool.write_text(
            f'#!/usr/bin/env bash\necho "{tool.name} $*" >> "$CALLS"\n'
            + (f'echo "{answer}"\n' if answer else ""),
            encoding="utf-8",
            newline="\n",
        )
        tool.chmod(0o755)
    (tmp_path / "calls").touch()
    (tmp_path / "hints.sh").write_text(
        script_of(lint, "Hint at the spelling and the style of the changed documents"),
        encoding="utf-8",
        newline="\n",
    )
    annotations = ""
    if outputs.get("changed") == "true":
        result = subprocess.run(
            in_bash("-e", (tmp_path / "hints.sh").as_posix()),
            cwd=tmp_path / "repository",
            env={
                **os.environ,
                "STUBS": stubs.as_posix(),
                "CALLS": (tmp_path / "calls").as_posix(),
                "VALE": "vale",
                "GITHUB_STEP_SUMMARY": (tmp_path / "summary").as_posix(),
                "RUNNER_TEMP": tmp_path.as_posix(),
            },
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        assert result.returncode == 0, result.stderr
        annotations = result.stdout
    summary = (tmp_path / "summary").read_text(encoding="utf-8")
    calls = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()

    if documents:
        for name, before in (("docker", " sh "), ("cspell", " --no-must-find-files ")):
            [call] = [call for call in calls if call.startswith(f"{name} ")]
            assert call.endswith(before + " ".join(documents)), call
        # Each hint is an annotation at its line in the files of the pull request.
        assert annotations.splitlines() == [
            "::warning file=docs/a new guide.md,line=1,col=5,title=Spelling::"
            "Unknown word (teh)",
            "::warning file=docs/guide.md,line=3,col=9,title=write-good.Weasel::"
            "'very' is a weasel word!",
        ]
        assert (
            "\n1 hints at the spelling and 1 at the style,"
            f" in {len(documents)} changed document(s).\n"
        ) in summary
    else:
        assert calls == []
        assert "No document changes." in summary


def vale_styles(config: str, document: str) -> str:
    """The styles that Vale gives a document: those of the last section of .vale.ini
    whose pattern holds it, in which a star also stands for a folder."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(f"[vale]\n{config}")
    styles = ""
    for section in parser.sections():
        patterns = section.removeprefix("{").removesuffix("}").split(",")
        if any(fnmatch.fnmatchcase(document, pattern) for pattern in patterns):
            styles = parser[section]["BasedOnStyles"]
    return styles


def spelling_reads(config: dict[str, Any], document: str) -> bool:
    """Whether cspell reads a document: the last override whose pattern holds it
    decides, and it reads one that no override holds. It takes no pattern with an
    exclamation mark in ignorePaths."""
    assert not any(path.startswith("!") for path in config["ignorePaths"])
    enabled = True
    for override in config["overrides"]:
        if any(
            fnmatch.fnmatchcase(document, pattern.removeprefix("**/"))
            for pattern in override["filename"]
        ):
            enabled = override["enabled"]
    return bool(enabled)


@pytest.mark.parametrize("kind", KINDS)
def test_the_prose_hints_read_only_the_languages_they_know(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    vale = (project / ".vale.ini").read_text(encoding="utf-8")
    cspell = json.loads(
        (project / ".github/prose/cspell.json").read_text(encoding="utf-8")
    )
    english = (
        "README.md",
        "docs/guide.md",
        "docs/guide.en.md",
        # A dot in a name makes no language of it.
        "docs/upgrade-2.10.md",
        "docs/guide.draft.md",
    )
    german = ("README.de.md", "docs/guide.de.md", "docs/de/guide.md")
    further = (
        "README.nl.md",
        "docs/faq.nl.md",
        "docs/index.fr.md",
        "docs/games.es.md",
        "docs/guide.pt-BR.md",
        "docs/guide.zh_TW.md",
        "docs/guide.zh-Hans.md",
        "docs/guide.zh-Hans-CN.md",
    )

    assert cspell["language"] == "en,de"
    for document in english:
        assert vale_styles(vale, document) == "write-good, proselint", document
        assert spelling_reads(cspell, document), document
    for document in german:
        assert not vale_styles(vale, document), document
        assert spelling_reads(cspell, document), document
    for document in further:
        assert not vale_styles(vale, document), document
        assert not spelling_reads(cspell, document), document


def test_a_new_lychee_starts_the_link_check() -> None:
    # Renovate updates lychee in .github/lychee.sh and its sha256 in .github/pins.toml,
    # and changes no document: the link check runs all the same, so that a release of
    # lychee that breaks lychee.toml or an option fails here and never reaches the
    # repositories of the blueprint.
    links = (ROOT / ".github/workflows/links.yml").read_text(encoding="utf-8")
    for event in ("push", "pull_request"):
        patterns = paths_of(links, event)
        for path in (".github/lychee.sh", ".github/download.sh"):
            assert runs_for(patterns, [path]), (event, path)


def test_the_link_check_keeps_the_answers_of_the_sites_for_a_day() -> None:
    links = (ROOT / ".github/workflows/links.yml").read_text(encoding="utf-8")
    job = job_in(links, "links")
    cache = step_in(job, "Restore the answers of the sites")
    assert cache["uses"].startswith("actions/cache@")
    assert cache["with"] == {
        "path": ".lycheecache",
        "key": "lychee-${{ github.run_id }}",
        "restore-keys": "lychee-",
    }
    check = step_in(job, "Check the links of the documentation")
    # lychee of .github/lychee.sh, which downloads it through the API, in the folder
    # of the cache, with the documents that the step before chose.
    assert check["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "EVENT": "${{ github.event_name }}",
        "FILES": "${{ steps.documents.outputs.files }}",
        "EVERY": "${{ steps.documents.outputs.every }}",
        # The links of a pull request to this repository, at its merge commit.
        "REPOSITORY": "${{ github.repository }}",
        "SHA": "${{ github.sha }}",
        "BASE_REF": "${{ github.event.pull_request.base.ref }}",
    }
    assert "working-directory" not in check
    assert (
        'bash .github/lychee.sh "${options[@]}" "$RUNNER_TEMP/links.md" \\\n'
        '  --config lychee.toml "${remaps[@]}" --no-progress --cache'
        ' --max-cache-age 1d \\\n  "${documents[@]}"'
    ) in check["run"]
    # Without a document to check, neither runs; a changed document may have no link.
    for step in (cache, check):
        assert condition_of(step) == "steps.documents.outputs.files != ''"
    # A pull request compares its documents with its base.
    [checkout] = steps_using(job, "actions/checkout")
    assert checkout["with"]["fetch-depth"] == (
        "${{ github.event_name == 'pull_request' && '0' || '1' }}"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("event", "every", "options"),
    [
        # A document that a pull request changes may have no link at all.
        ("pull_request", "", ["--may-find-none"]),
        # Every document without a single link means that lychee read none of them.
        ("pull_request", "true", []),
        ("push", "true", []),
        ("workflow_dispatch", "true", []),
        # The weekly run keeps its issue of the broken links and doesn't fail.
        ("schedule", "true", ["--no-fail"]),
    ],
)
def test_the_link_check_fails_for_a_broken_link_but_in_the_weekly_run(
    tmp_path: Path, event: str, every: str, options: list[str]
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "links.yml",
        "links",
        "Check the links of the documentation",
        env={
            "EVENT": event,
            "EVERY": every,
            "FILES": EVERY_DOCUMENT["files"] if every else "'./docs/guide.md' ",
            "BASE_REF": "main" if event == "pull_request" else "",
        },
        files={".github/lychee.sh": 'printf "%s\\n" "$@" > "$RUNNER_TEMP/arguments"\n'},
    )

    assert done.returncode == 0, done.stdout + done.stderr
    arguments = (done.runner_temp / "arguments").read_text(encoding="utf-8").split()
    report = arguments.index(f"{done.runner_temp.as_posix()}/links.md")
    assert arguments[:report] == options


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("changes", "documents"),
    [
        (
            {
                "README.md": "A changed README.\n",
                "docs/a new guide.md": "A new guide.\n",
                "CHANGELOG.md": "The changelog, which the release bot writes.\n",
                "lychee.toml": "A file that isn't a document.\n",
            },
            ["README.md", "docs/a new guide.md"],
        ),
        ({"CHANGELOG.md": "Only the changelog.\n"}, []),
        ({"docs/guide.md": None}, []),
        ({}, []),
    ],
)
def test_the_prose_hints_read_the_documents_that_a_pull_request_changes(
    tmp_path: Path, changes: dict[str, str | None], documents: list[str]
) -> None:
    outputs, summary = choose_the_documents_to_check(
        tmp_path, changes, workflow="lint.yml", step="Find the changed documents"
    )

    if documents:
        assert outputs == {"changed": "true"}
        # One name after the other, each ended by a NUL, which no name holds.
        listed = (tmp_path / "documents").read_text(encoding="utf-8")
        assert listed.split("\0") == [*documents, ""]
        assert summary == ""
    else:
        assert outputs == {}
        assert summary == "No document changes.\n"


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_prose_hints_install_their_tools_from_the_cache_of_npm(
    projects: dict[str, Path], kind: str
) -> None:
    folder = ROOT if kind == "blueprint" else projects[kind]
    prose = job_in(
        (folder / ".github/workflows/lint.yml").read_text(encoding="utf-8"), "lint"
    )
    hints = step_in(
        prose, "Hint at the spelling and the style of the changed documents"
    )
    setup = prose["steps"][prose["steps"].index(hints) - 1]
    assert setup["uses"].startswith("actions/setup-node@")
    assert setup["with"]["cache"] == "npm"
    lock = setup["with"]["cache-dependency-path"]
    assert (folder / lock).is_file()
    install = re.search(r"^ *npm ci --prefix (\S+) ", hints["run"], re.M)
    assert install
    assert install[1] == Path(lock).parent.as_posix()
    # Node and the packages come only for changed documents, the runs that install
    # them, so that every run with npm's cache has one to save.
    changed = "${{ !cancelled() && steps.documents.outputs.changed == 'true' }}"
    assert condition_of(setup) == changed
    assert condition_of(hints) == changed
    # The names that the step before found, which may hold spaces.
    assert "mapfile -d '' -t files < \"$RUNNER_TEMP/documents\"\n" in hints["run"]
