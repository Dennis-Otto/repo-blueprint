"""Tests of the template: releases."""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import warnings
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from copier import run_update
from shared import (
    load_yaml,
)
from shell import BASH
from workflow_steps import (
    Answer,
    condition_of,
    exact,
    job_in,
    parse,
    step_in,
)

import downstream
from blueprint import (
    ownership,
)
from blueprint.coach import Catalog
from test_template.rendering import (
    KINDS,
    NPM,
    PYTHON3,
    ROOT,
    WITH_JQ,
    GuideReleases,
    allowed_hosts,
    archive,
    files_of,
    job_with,
    names_of,
    names_of_jobs,
    privileged,
    render,
    run_workflow_step,
    script_of,
    section_of,
    step_named,
    steps_using,
    values_of,
    workflows,
)


def test_a_release_is_built_in_isolation() -> None:
    workflows_dir = ROOT / ".github/workflows"
    release = (workflows_dir / "release.yml").read_text(encoding="utf-8")
    build = (workflows_dir / "build-release.yml").read_text(encoding="utf-8")
    assets = job_in(release, "assets")
    assert assets["uses"] == "./.github/workflows/build-release.yml"
    # The build gets the tag, its commit and the version as inputs, nothing else of
    # the caller: a job of the build reads only the results of its own jobs, as the
    # job assets reads that of project-assets (decision 1364).
    own = set(parse(build)["jobs"])
    assert set(re.findall(r"\bneeds\.([\w-]+)", build)) <= own
    assert "needs.release-please" not in build
    assert assets["with"] == {
        **{
            name: f"${{{{ needs.release-please.outputs.{name} }}}}"
            for name in ("tag", "sha", "version")
        },
        # The job of the project's own assets, for which the release would wait for a
        # runner, only where the commit has their script, or GitHub didn't say.
        "project-assets": "${{ needs.release-please.outputs.project-assets != 'false' }}",
    }
    # Nothing else starts the build: a run by hand would sign files with the provenance
    # that the verification demands, outside every release.
    assert list(parse(build)["on"]) == ["workflow_call"]
    verify = (workflows_dir / "verify-release.yml").read_text(encoding="utf-8")
    assert 'build="$GH_REPO/.github/workflows/build-release.yml"' in verify
    # The blueprint publishes no package, so its build holds no secret at all.
    assert "secrets" not in assets
    assert "environment" not in job_in(build, "assets")


def test_a_container_image_is_built_in_isolation() -> None:
    # The image has an isolated build of its own, as the other assets have, so that
    # its provenance names that build alone, as SLSA Build Level 3 asks (#531).
    workflows_dir = ROOT / ".github/workflows"
    release = (workflows_dir / "release.yml").read_text(encoding="utf-8")
    build = (workflows_dir / "build-image.yml").read_text(encoding="utf-8")
    ghcr = job_in(release, "ghcr")
    assert ghcr["uses"] == "./.github/workflows/build-image.yml"
    # Where PUBLISH_TO is ghcr, once the release is public, so that no image of a
    # release that never went public has the tags of its version.
    assert ghcr["if"] == "vars.PUBLISH_TO == 'ghcr'"
    assert ghcr["needs"] == ["release-please", "publish"]
    # The tag, its commit and the version as inputs, nothing else of the caller, and
    # no secret: the token of the job alone pushes the image.
    assert "needs." not in build
    assert ghcr["with"] == {
        name: f"${{{{ needs.release-please.outputs.{name} }}}}"
        for name in ("tag", "sha", "version")
    }
    assert "secrets" not in ghcr
    parsed = parse(build)
    assert list(parsed["on"]) == ["workflow_call"]
    assert "secrets" not in parsed["on"]["workflow_call"]
    assert parsed["permissions"] == {}
    assert set(re.findall(r"secrets\.(\w+)", build)) == {"GITHUB_TOKEN"}
    # A called job gets no permission that its caller lacks: the job of the release
    # grants exactly what the build needs.
    (job,) = parsed["jobs"].values()
    assert (
        job["permissions"]
        == ghcr["permissions"]
        == {
            "attestations": "write",
            "contents": "read",
            "id-token": "write",
            "packages": "write",
        }
    )
    assert "environment" not in job
    # It builds, pushes and attests in the same job, from the digest that it pushed.
    order = [
        "Verify the tag before building",
        "Build and push the image with SBOM and provenance",
        "Attest the provenance of the image",
    ]
    names = names_of(job)
    assert [names.index(name) for name in order] == sorted(
        names.index(name) for name in order
    )
    # The version, which the verification asks for, and the minor and the major version,
    # which the action leaves out for a beta, as it does the tag latest: nothing here
    # sets that one, whatever the version.
    [meta] = steps_using(job, "docker/metadata-action")
    assert meta["id"] == "meta"
    assert meta["with"] == {
        "images": "${{ env.IMAGE }}",
        "tags": "".join(
            f"type=semver,pattern={pattern},value=${{{{ inputs.version }}}}\n"
            for pattern in ("{{version}}", "{{major}}.{{minor}}", "{{major}}")
        ),
    }
    push = step_named(job, "Build and push the image with SBOM and provenance")
    assert push["with"]["tags"] == "${{ steps.meta.outputs.tags }}"
    assert push["uses"].startswith("docker/build-push-action@")
    assert push["with"]["platforms"] == "linux/amd64,linux/arm64"
    assert push["with"]["push"] is True
    assert push["with"]["sbom"] is True
    attest = step_named(job, "Attest the provenance of the image")
    assert attest["uses"].startswith("actions/attest-build-provenance@")
    assert attest["with"] == {
        "subject-name": "${{ env.IMAGE }}",
        "subject-digest": "${{ steps.push.outputs.digest }}",
        "push-to-registry": True,
    }
    # The release workflow itself no longer builds nor attests an image.
    assert "docker/build-push-action" not in release
    assert "push-to-registry" not in release
    # The verification demands the provenance of that build for the image.
    verify = (workflows_dir / "verify-release.yml").read_text(encoding="utf-8")
    assert 'attested "$GH_REPO/.github/workflows/build-image.yml"' in verify


@pytest.mark.parametrize("kind", KINDS)
def test_a_release_is_built_without_the_secrets_of_the_release(
    projects: dict[str, Path], kind: str
) -> None:
    # The build runs actions of others, such as those that write the SBOMs or set up
    # PHP, Node and Python. Only the build of a Nextcloud app, which signs the app with
    # the key of the environment signing, enters an environment, which holds that key
    # alone, and gets that one secret passed, as a called workflow sees no other; every
    # other build holds only the token of its job, never the private key of the
    # release app or the token of the App Store.
    project = projects[kind]
    release = (project / ".github/workflows/release.yml").read_text(encoding="utf-8")
    build = (project / ".github/workflows/build-release.yml").read_text(
        encoding="utf-8"
    )
    signs = kind == "nextcloud-app"
    assert job_in(release, "assets").get("secrets") == (
        {"APP_PRIVATE_KEY": "${{ secrets.APP_PRIVATE_KEY }}"} if signs else None
    )
    # The build of the image, which every repository has as release.yml calls it,
    # gets no secret and enters no environment, in a Nextcloud app too.
    image = (project / ".github/workflows/build-image.yml").read_text(encoding="utf-8")
    assert job_in(release, "ghcr")["uses"] == "./.github/workflows/build-image.yml"
    assert "secrets" not in job_in(release, "ghcr")
    assert "environment" not in job_in(image, "image")
    assert image == (ROOT / ".github/workflows/build-image.yml").read_text(
        encoding="utf-8"
    )
    assert job_in(build, "assets").get("environment") == (
        {"name": "signing", "deployment": False} if signs else None
    )
    # The build takes the key only when the caller passes it, and doesn't demand it:
    # the step that signs fails without it, so no app is signed by nothing.
    assert parse(build)["on"]["workflow_call"]["secrets"] == {
        "APP_PRIVATE_KEY": {
            "description": "The key that signs a Nextcloud app",
            "required": False,
        }
    }
    # No build inherits every secret of the release, so zizmor accepts no such thing,
    # neither at a line nor for every workflow of the name release.yml.
    zizmor = load_yaml((project / ".github/zizmor.yml").read_text(encoding="utf-8"))
    assert "secrets-inherit" not in zizmor["rules"]
    assert "secrets: inherit" not in release
    assert "secrets-inherit" not in release
    # The one secret that the build reads is the key of a Nextcloud app; the other
    # is the token of its job, which every called workflow gets.
    assert set(re.findall(r"secrets\.(\w+)", build)) == {
        "APP_PRIVATE_KEY",
        "GITHUB_TOKEN",
    }


HOOK = "hashFiles('scripts/release-assets.sh') != ''"
# When the job that attests builds: once the assets of the project are built, or without
# their job, which a project without the script leaves out.
BUILDS_ON = (
    '${{ !cancelled() && contains(fromJSON(\'["success", "skipped"]\'), '
    "needs.project-assets.result) }}"
)


def test_the_assets_of_a_project_are_built_in_a_job_that_may_write_nothing() -> None:
    # The code of the project and its npm packages run in a job with a token that
    # may only read, no secret and no OIDC token, not in the job that attests and
    # writes the release (decision 0084).
    parsed = parse(workflows(ROOT)["build-release.yml"])
    job = parsed["jobs"]["project-assets"]
    assert job["if"] == "inputs.project-assets"
    assert parsed["on"]["workflow_call"]["inputs"]["project-assets"]["default"] is True
    assert job["permissions"] == {"contents": "read"}
    assert "environment" not in job
    assert "secrets." not in json.dumps(job)
    assert not privileged(job, parsed.get("permissions"))
    # It blocks every host but those of GitHub, Node.js and npm.
    policy = job["steps"][0]["with"]
    assert policy["egress-policy"] == "block"
    assert policy["disable-sudo-and-containers"] is True
    hosts = allowed_hosts(policy["allowed-endpoints"], "none")
    assert {"github.com", "nodejs.org", "registry.npmjs.org"} <= hosts
    # The commit of the release, whose signed tag the job assets checks before it
    # attests anything.
    (checkout,) = steps_using(job, "actions/checkout")
    assert checkout["with"] == {
        "ref": "${{ inputs.tag }}",
        "persist-credentials": False,
    }
    check = step_named(job, "Check that the tag stands at the commit of the release")
    assert check["env"]["SHA"] == "${{ inputs.sha }}"
    (node,) = steps_using(job, "actions/setup-node")
    assert node["with"]["package-manager-cache"] is False
    assert node["if"] == f"{HOOK} && hashFiles('package.json') != ''"
    # The Node of .nvmrc, which only the node stack renders, or that of the runner.
    assert node["with"]["node-version-file"] == (
        "${{ hashFiles('.nvmrc') != '' && '.nvmrc' || '' }}"
    )
    # Without the hook, the job only makes sure that Harden-Runner blocks, waits for
    # its hosts and checks out; after these steps come the explanation of a failure of
    # the script and the wait for Docker.
    for step in job["steps"][4:-2]:
        assert HOOK in step["if"], step
    (upload,) = steps_using(job, "actions/upload-artifact")
    assert upload["with"]["if-no-files-found"] == "error"
    # Long enough to re-run only the failed job assets after a weekend.
    assert upload["with"]["retention-days"] == 7

    # The job of the release takes what it built, after it checked the tag, and adds
    # it after its own assets, before it attests them all.
    assets = parsed["jobs"]["assets"]
    assert assets["needs"] == ["project-assets", "installers"]
    assert assets["if"] == BUILDS_ON
    # The installers of an Electron app come with a download of their own. Of the assets
    # of the project, the files of the tag decide, not whether the job ran: where the
    # script is there and the job was left out, the release stops at the download.
    download, installers = steps_using(assets, "actions/download-artifact")
    assert download["if"] == HOOK
    assert download["with"] == {name: upload["with"][name] for name in ("name", "path")}
    assert installers["if"] == "env.PUBLISH_TO == 'installers'"
    assert installers["with"]["pattern"] == "installers-*"
    assert step_named(assets, "Add the assets of the project")["if"] == HOOK
    assert step_named(assets, "Add the assets of the project")["id"] == (
        "add-project-assets"
    )
    assert step_named(job, "Build the assets of the project")["id"] == (
        "build-project-assets"
    )
    order = [
        "Verify the tag before building",
        "Take the assets of the project",
        "Unpack what the release ships",
        "Write the licenses of the third-party components",
        "Add the assets of the project",
        "Attest the provenance of every asset",
    ]
    names = names_of(assets)
    assert [names.index(name) for name in order] == sorted(
        names.index(name) for name in order
    )
    # The job that attests reaches no host of npm for them.
    endpoints = assets["steps"][0]["with"]["allowed-endpoints"]
    assert allowed_hosts(endpoints, "none").isdisjoint(
        {"nodejs.org", "registry.npmjs.org"}
    )


def build_the_assets_of_the_project(
    tmp_path: Path,
    hook: str,
    files: Mapping[str, str] | None = None,
    root: Path = ROOT,
    workspace: Path | None = None,
) -> workflow_steps.StepResult:
    """Runs *Build the assets of the project* of build-release.yml for the version
    1.2.3, with hook as scripts/release-assets.sh and npm as a stand-in."""
    return workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        "project-assets",
        "Build the assets of the project",
        env={"VERSION": "1.2.3"},
        stubs={"npm": workflow_steps.recording("npm")},
        files={"scripts/release-assets.sh": hook, **(files or {})},
        root=root,
        workspace=workspace,
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(("commit", "passes"), [("abc", True), ("moved", False)])
def test_the_hook_runs_only_at_the_commit_of_the_release(
    tmp_path: Path, commit: str, passes: bool
) -> None:
    step = workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        "project-assets",
        "Check that the tag stands at the commit of the release",
        env={"SHA": "abc"},
        stubs={"git": f"echo {commit}\n"},
    )

    assert (step.returncode == 0) is passes, step.stdout + step.stderr
    assert ("::error::The tag stands at moved" in step.stdout) is not passes


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("node", [True, False])
def test_the_hook_of_a_project_builds_its_assets(tmp_path: Path, node: bool) -> None:
    hook = (
        'printf "%s\\n" "$2" > "$1/demo-extension-$2.zip"\n'
        'printf "x" > "$1/demo-extension-$2.crx"\n'
    )
    files = {"package.json": "{}\n"} if node else {}

    step = build_the_assets_of_the_project(tmp_path, hook, files)

    assert step.returncode == 0, step.stdout + step.stderr
    built = step.runner_temp / "project-assets"
    assert sorted(path.name for path in built.iterdir()) == [
        "demo-extension-1.2.3.crx",
        "demo-extension-1.2.3.zip",
    ]
    assert (built / "demo-extension-1.2.3.zip").read_text(encoding="utf-8") == "1.2.3\n"
    # The packages of the lock file without their scripts, where the project has them.
    assert step.stubbed == (["npm ci --ignore-scripts"] if node else [])
    assert "- demo-extension-1.2.3.zip\n" in step.summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("hook", "error"),
    [
        ("true\n", "scripts/release-assets.sh wrote no asset into the folder"),
        ('mkdir "$1/folder"\n', "folder is no file; scripts/release-assets.sh writes"),
        (
            'touch "$1/demo extension.zip"\n',
            "GitHub would rename the asset demo extension.zip:",
        ),
        ('touch "$1/.demo.zip"\n', "GitHub would rename the asset .demo.zip:"),
        ('touch "$1/demo.zip."\n', "GitHub would rename the asset demo.zip.:"),
        ('touch "$1/demo.zip"\nexit 3\n', None),
    ],
)
def test_the_build_stops_at_assets_that_the_release_cannot_ship(
    tmp_path: Path, hook: str, error: str | None
) -> None:
    step = build_the_assets_of_the_project(tmp_path, hook)

    assert step.returncode != 0
    if error:
        assert f"::error::{error}" in step.stdout, step.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("job", "name", "condition"),
    [
        # The script, the packages before it or a wrong asset; the other steps of the
        # job, such as the check of a tag that moved, are no fault of the script, and
        # without the script this step is skipped, so nothing of it can fail.
        (
            "project-assets",
            "Explain a failure of the script",
            "failure() && steps.build-project-assets.outcome == 'failure'",
        ),
        # A name that the release keeps for itself; the other failures of this job
        # are no fault of the script.
        (
            "assets",
            "Explain a refused asset of the project",
            "failure() && steps.add-project-assets.outcome == 'failure'",
        ),
    ],
)
def test_the_assets_of_a_project_explain_their_failure(
    projects: dict[str, Path], tmp_path: Path, job: str, name: str, condition: str
) -> None:
    # The PR coach of a check that no pull request runs: the summary of the run and an
    # annotation say what failed and how to fix it, from the catalog of a real project.
    rendered = projects["node-package"]
    workspace = tmp_path / "checkout"
    shutil.copytree(rendered, workspace, ignore=shutil.ignore_patterns(".git"))
    settings = workflow_steps.step("build-release.yml", job, name, rendered)
    assert settings["if"] == condition
    assert settings["env"] == {"CHECK": "assets of the project"}

    step = workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        job,
        name,
        env={**settings["env"], "GITHUB_ACTIONS": "true"},
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        files={"scripts/release-assets.sh": "exit 3\n"},
        root=rendered,
        workspace=workspace,
    )

    assert step.returncode == 0, step.stdout + step.stderr
    assert (
        "::error title=PR coach%3A The assets of the project::`scripts/release-assets.sh`"
        in step.stdout
    )
    assert "The assets of the project" in step.summary
    assert "scripts/release-assets.sh" in step.summary
    assert 'bash scripts/release-assets.sh "$(mktemp -d)" 1.2.3' in step.summary


def test_the_coach_explains_a_failure_of_the_assets_of_a_project() -> None:
    entry = Catalog.load(ROOT).check("assets of the project")
    assert entry is not None
    # What the steps of the two jobs refuse, and what the job can't reach.
    for text in ("wrote no asset", "npm ci", "the release keeps for"):
        assert text in entry.problem
    assert "stays a draft" in entry.why
    for text in (
        "re-run the failed jobs",
        "`fix:` title",
        "only GitHub, Node.js and npm",
        "next release",
        "gh release delete vX.Y.Z --yes",
    ):
        assert text in entry.fix
    assert entry.docs == "CONTRIBUTING.md#releases"
    assert entry.manual
    assert not entry.autofix


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("publish_to", "name", "added"),
    [
        ("none", "demo-extension-1.2.3.zip", True),
        ("", "docs-1.2.3.tar.gz", True),
        ("pypi", "demo-extension-1.2.3.zip", True),
        # An asset of the release, and the provenance that the release attaches after.
        ("none", "r.spdx.json", False),
        ("none", "provenance.sigstore.json", False),
        # Names that verify-release reads as files of the release itself.
        ("none", "demo.intoto.jsonl", False),
        ("none", "demo.spdx.json", False),
        ("none", "demo.cdx.json", False),
        ("none", "demo.openvex.json", False),
        ("none", "THIRD_PARTY_NOTICES.md", False),
        # Names that the registry jobs of release.yml download by pattern and publish.
        ("pypi", "docs-1.2.3.tar.gz", False),
        ("pypi", "extra-1.2.3-py3-none-any.whl", False),
        ("npm", "extra-1.2.3.tgz", False),
        ("chrome-web-store", "extra-1.2.3.zip", False),
        ("nextcloud-appstore", "demo.tar.gz", False),
        # Names that verify-release and an installed Electron app take for its installers
        # and for the news of the release.
        ("installers", "extra-1.2.3.exe", False),
        ("installers", "extra-1.2.3.dmg", False),
        ("installers", "extra-1.2.3.zip", False),
        ("installers", "extra-1.2.3.AppImage", False),
        ("installers", "extra-1.2.3.exe.blockmap", False),
        ("installers", "latest-linux-arm64.yml", False),
        ("installers", "docs-1.2.3.tar.gz", True),
        # A Worker reaches Cloudflare from its sources, and no registry takes a file.
        ("cloudflare-workers", "demo-extension-1.2.3.zip", True),
    ],
)
def test_the_assets_of_the_project_replace_none_of_the_release(
    tmp_path: Path, publish_to: str, name: str, added: bool
) -> None:
    assets = tmp_path / "runner/assets"

    step = workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Add the assets of the project",
        env={"ASSETS": assets.as_posix(), "PUBLISH_TO": publish_to},
        files={
            "$RUNNER_TEMP/assets/r.spdx.json": "{}\n",
            f"$RUNNER_TEMP/project-assets/{name}": "built\n",
        },
    )

    assert (step.returncode == 0) is added, step.stdout + step.stderr
    assert (assets / "r.spdx.json").read_text(encoding="utf-8") == "{}\n"
    if added:
        assert (assets / name).read_text(encoding="utf-8") == "built\n"
    else:
        assert f"::error::The asset {name} of scripts/release-assets.sh" in step.stdout
        assert [path.name for path in assets.iterdir()] == ["r.spdx.json"]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_node_package_ships_the_assets_of_its_own_hook(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # A node package, such as a browser extension that a store delivers, with a hook
    # of its own: its build-release.yml is the blueprint's, and builds the assets
    # after the packages of its lock file.
    rendered = projects["node-package"]
    workspace = tmp_path / "checkout"
    shutil.copytree(rendered, workspace, ignore=shutil.ignore_patterns(".git"))
    build = ".github/workflows/build-release.yml"
    assert (rendered / build).read_bytes() == (ROOT / build).read_bytes()
    hook = 'tar --create --gzip --file - package.json > "$1/demo-$2.tar.gz"\n'

    step = build_the_assets_of_the_project(
        tmp_path, hook, root=rendered, workspace=workspace
    )

    assert step.returncode == 0, step.stdout + step.stderr
    assert step.stubbed == ["npm ci --ignore-scripts"]
    with tarfile.open(step.runner_temp / "project-assets/demo-1.2.3.tar.gz") as built:
        assert built.getnames() == ["package.json"]


@pytest.mark.parametrize("kind", KINDS)
def test_contributing_explains_the_assets_that_a_project_builds_itself(
    projects: dict[str, Path], kind: str
) -> None:
    text = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "`bash scripts/release-assets.sh FOLDER VERSION`" in text
    assert "the verification of the release fails for an asset without" in text
    # When it fails, the run says why, from the catalog of each kind.
    assert "the job explains in the summary of its run what failed" in text
    assert "re-run the failed jobs of that run" in text
    assert Catalog.load(projects[kind]).check("assets of the project") is not None


def releases_of(guide: str) -> str:
    """The section of the contributing guide about releases."""
    return guide.split("\n## Releases\n", 1)[1]


@pytest.mark.parametrize("kind", KINDS)
def test_the_guide_leaves_a_project_a_part_of_its_section_about_releases(
    projects: dict[str, Path], kind: str
) -> None:
    # Two marked lines, right under each other and empty in a new project, with a line
    # of their own on each side: an update merges line by line, so the lines around
    # the text of a project must be ones that no change of a sentence touches.
    guide = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    marks = f"\n\n{ownership.RELEASES_START}\n{ownership.RELEASES_END}\n\n"
    assert guide.count(marks) == 1
    assert marks in releases_of(guide)
    # The step that gives a pull request its notice reads the same lines.
    template = (ROOT / "template/CONTRIBUTING.md.jinja").read_text(encoding="utf-8")
    assert marks in template


def checks_section_of(guide: str) -> str:
    """The section of the contributing guide about the checks."""
    return guide.split("\n## Checks\n", 1)[1].split("\n## ", 1)[0]


@pytest.mark.parametrize("kind", KINDS)
def test_the_guide_leaves_a_project_a_part_of_its_section_about_checks(
    projects: dict[str, Path], kind: str
) -> None:
    # As in the section about releases, between two paragraphs that no repository
    # wrote around: the update that brings the marks merges line by line, and lines
    # added where a repository added its own conflict. Both Paperless apps have theirs
    # right after the code block of the section, issue-assistant after the paragraph
    # about the dev container, so the marks come right before that paragraph.
    guide = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    marks = f"\n\n{ownership.CHECKS_START}\n{ownership.CHECKS_END}\n\n"
    assert guide.count(marks) == 1
    hook = "`git update-index --chmod=+x .githooks/pre-push` and a commit make it"
    assert f"{hook} executable.{marks}The dev container in `.devcontainer/`" in guide
    assert marks in checks_section_of(guide)
    template = (ROOT / "template/CONTRIBUTING.md.jinja").read_text(encoding="utf-8")
    assert marks in template
    # Every part, in the order of PARTS, each pair of marks once.
    places = ownership.places_of_the_parts(ownership.CONTRIBUTING, guide)
    assert len(places) == len(ownership.PARTS[ownership.CONTRIBUTING])
    assert all(start + 1 == end for start, end in places)
    assert places == sorted(places)


# Each part of the project, by the section that holds it and the line of the blueprint
# right before its blank line and right after the one below it, in every kind.
PARTS_IN_THEIR_SECTIONS = {
    ownership.REQUIREMENTS_START: (
        "Requirements for changes",
        "- Name the issue that a pull request fixes with `Fixes #123` in its"
        " description.",
        "## ",
    ),
    ownership.CHECKS_START: ("Checks", "", "The dev container in `.devcontainer/`"),
    ownership.WEBSITE_START: (
        "Website",
        "One page the website writes by itself: *Automation*,",
        "## Pages in one column",
    ),
    ownership.RELEASES_START: ("Releases", "", ""),
    ownership.SUPPORT_START: (
        "",
        "Never post tokens, keys, passwords or other personal data.",
        "## What happens with your issue",
    ),
    ownership.ISSUES_START: (
        "What happens with your issue",
        "Within a few minutes, the issue assistant labels a new issue",
        "- **Questions** mark the issue as waiting for you.",
    ),
    ownership.SECURITY_START: (
        "Reporting a vulnerability",
        "Include the affected release, the set-up, reproduction steps",
        "## What happens next",
    ),
    ownership.MAINTAINERS_START: (
        "Maintainers and access",
        "| [@",
        "Nobody gets access on their own.",
    ),
    ownership.DECISIONS_START: (
        "Decisions",
        "Decisions are discussed in public issues and pull requests",
        "## Reviews",
    ),
    ownership.IGNORED_START: ("", "/.cache/", "# The bytecode of Python"),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", list(ownership.PARTS))
def test_each_part_of_the_project_is_empty_in_its_section_between_blank_lines(
    projects: dict[str, Path], kind: str, name: str
) -> None:
    # The lines of a project stay in a part through every update, which merges line by
    # line: a blank line on each side keeps a change of the line of the blueprint next
    # to it apart from the part.
    text = (projects[kind] / name).read_text(encoding="utf-8")
    lines = text.split("\n")
    for start, end in ownership.PARTS[name]:
        assert text.count(f"\n\n{start}\n{end}\n\n") == 1, start
        section, before, after = PARTS_IN_THEIR_SECTIONS[start]
        if section:
            assert f"\n{start}\n" in section_of(text, f"## {section}"), start
        elif name != ownership.IGNORED:
            assert text.index(start) < text.index("\n## ")
        place = lines.index(start)
        assert lines[place - 2].startswith(before), start
        assert lines[place + 3].startswith(after), start
    places = ownership.places_of_the_parts(name, text)
    assert len(places) == len(ownership.PARTS[name])
    assert places == sorted(places)


def test_every_part_of_the_template_has_its_notice() -> None:
    # A new part that the notice of a pull request doesn't know gets the notice for a
    # change of the project's own lines.
    found: dict[str, list[tuple[str, str]]] = {}
    for path in sorted((ROOT / "template").rglob("*")):
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
        starts = [line for line in lines if "and every update of the blueprint" in line]
        for start in starts:
            closes = " -->" if start.startswith("<!-- ") else ""
            end = f"{start.split(' starts below ')[0]} ends above this line.{closes}"
            assert end in lines, start
            name = path.relative_to(ROOT / "template").as_posix().removesuffix(".jinja")
            found.setdefault(name, []).append((start, end))
    assert {name: tuple(parts) for name, parts in found.items()} == ownership.PARTS


SUPPORT_BUGS = {
    "nextcloud-app": "the app version, the Nextcloud version, relevant sanitized logs,"
    " the expected behavior and the steps to reproduce",
    "github-action": "the release, the workflow run and the steps to reproduce",
    "home-assistant": "the integration version, the Home Assistant version and the"
    " steps to reproduce",
    "chrome-extension": "the release, the browser and its version and the steps to"
    " reproduce",
    "electron-app": "the release, the system and its version and the steps to reproduce",
}


@pytest.mark.parametrize("kind", KINDS)
def test_the_support_page_asks_for_what_a_bug_of_the_kind_needs(
    projects: dict[str, Path], kind: str
) -> None:
    support = (projects[kind] / "SUPPORT.md").read_text(encoding="utf-8")
    bugs = SUPPORT_BUGS.get(kind, "the release, the set-up and the steps to reproduce")
    assert f" For bugs, include {bugs}.\n" in support
    # The release of a Nextcloud app uploads it to the App Store.
    store = "until a release ships the fix to the Nextcloud App Store, and then closes"
    assert (store in support) is (kind == "nextcloud-app")
    assert "until a release ships the fix" in support
    assert "closes it at once" in support


# What a repository writes into each part: a list and a paragraph.
OWN_PART = ["- One of ours.", "- Two of ours.", "", "A paragraph of ours."]


def with_the_parts_written(name: str, text: str) -> str:
    """The file name of a project whose every part holds OWN_PART."""
    for start, end in ownership.PARTS[name]:
        text = text.replace(f"{start}\n{end}\n", "\n".join([start, *OWN_PART, end, ""]))
    return text


def changed_around_the_parts(name: str, text: str) -> str:
    """The file name after a release that changes the line of the blueprint right above
    each part and right below it, and adds a line next to each, as #1240 did."""
    lines = text.split("\n")
    above, below = set(), set()
    for start, end in ownership.PARTS[name]:
        place = lines.index(start)
        above.add(max(n for n in range(place) if lines[n]))
        place = lines.index(end)
        below.add(min(n for n in range(place + 1, len(lines)) if lines[n]))
    changed = []
    for number, line in enumerate(lines):
        if number in below:
            changed += ["A new line of the blueprint.", f"{line} Changed."]
        elif number in above:
            new = "- A new bullet." if line.startswith("- ") else "A new sentence."
            changed += [f"{line} Changed.", new]
        else:
            changed.append(line)
    return "\n".join(changed)


def merged(folder: Path, project: str, old: str, new: str) -> tuple[int, str]:
    """The project's file after an update from the rendering old to new, as Copier
    merges it for --conflict inline, and the number of conflicts."""
    paths = []
    for label, text in (("project", project), ("old", old), ("new", new)):
        path = folder / f"{label}.md"
        path.write_text(text, encoding="utf-8", newline="\n")
        paths.append(str(path))
    result = subprocess.run(
        ["git", "merge-file", "-p", *paths],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return result.returncode, result.stdout


@pytest.mark.parametrize(
    "answers",
    sorted((ROOT / "tests/answers").glob("*.yml")),
    ids=lambda path: path.stem,
)
def test_a_real_update_merges_around_every_part_of_each_repository(
    tmp_path: Path, answers: Path
) -> None:
    # The update of #1240 stopped at a conflict in five repositories, at lines of their
    # own right next to a line of the blueprint that it changed. Lines in a part don't.
    data = load_yaml(answers.read_text(encoding="utf-8"))
    project = render(tmp_path / "project", only=list(ownership.PARTS), **data)
    for name in ownership.PARTS:
        old = (project / name).read_text(encoding="utf-8")
        own = with_the_parts_written(name, old)
        new = changed_around_the_parts(name, old)
        assert new.count(" Changed.") == 2 * len(ownership.PARTS[name])
        conflicts, text = merged(tmp_path, own, old, new)
        assert conflicts == 0, name
        assert "<<<<<<<" not in text
        assert text == with_the_parts_written(name, new)
        for start, end in ownership.PARTS[name]:
            assert "\n".join([start, *OWN_PART, end]) in text
    # The same lines right after the last bullet of the requirements, outside the part,
    # as issue-assistant had them, conflict: the test can fail.
    old = (project / ownership.CONTRIBUTING).read_text(encoding="utf-8")
    last = PARTS_IN_THEIR_SECTIONS[ownership.REQUIREMENTS_START][1]
    [line] = [line for line in old.split("\n") if line.startswith(last)]
    outside = old.replace(f"{line}\n", "\n".join([line, *OWN_PART[:2], ""]))
    new = changed_around_the_parts(ownership.CONTRIBUTING, old)
    conflicts, text = merged(tmp_path, outside, old, new)
    assert conflicts == 1
    assert "<<<<<<<" in text


# What the guide said of composer.json until the update, which never writes the
# composer.json of an existing app: true only in a new one.
COMPOSER_JSON_SENTENCE = (
    "`composer.json` requires the PHP extensions that Nextcloud requires of every"
    " server, and `composer install` stops while one of them is missing. Linux and the"
    " dev container of `.devcontainer/`, below, have them. A PHP for Windows loads"
    " curl, fileinfo, mbstring and openssl only once its `php.ini` turns them on with"
    " a line `extension=<name>` each, or run the checks in the dev container."
)


EXTENSIONS_SENTENCE = (
    "`composer install` stops while the PHP lacks an extension that `composer.json` or"
    " a package in `composer.lock` requires"
)


@pytest.mark.parametrize("kind", KINDS)
def test_the_guide_says_what_stops_composer_in_every_app(
    projects: dict[str, Path], kind: str
) -> None:
    guide = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "requires the PHP extensions that Nextcloud requires" not in guide
    if kind != "nextcloud-app":
        assert "check-platform-reqs" not in guide
        return
    # One line right after the code block of the section, the place of the paragraph
    # that each app's update merges with: a rewording into two lines, or lines added
    # right after it, would conflict in both apps again.
    block = "```sh\ncomposer install\nbash scripts/check.sh\n```\n\n"
    after = checks_section_of(guide).split(block, 1)[1]
    line, rest = after.split("\n", 1)
    assert line.startswith(EXTENSIONS_SENTENCE)
    assert "`composer check-platform-reqs --lock` lists each of them" in line
    assert line.endswith("or run the checks in the dev container.")
    assert rest.startswith("\n")
    assert not rest.startswith("\n\n")
    # The template has the same line at the same place, so that a test of a real update
    # below takes it.
    template = (ROOT / "template/CONTRIBUTING.md.jinja").read_text(encoding="utf-8")
    assert f"```\n[% if stack == 'php' %]\n{line}\n[% endif %]" in template


# The kinds with the pyproject.toml of the blueprint.
PYTHON_KINDS = ("home-assistant", "github-action", "python-package")


# The sentences that a file of the project decides name that file, in each kind that
# has them, and AGENTS.md as well where it says the same.
NAMED_FILES = {
    "nextcloud-app": [
        (
            "CONTRIBUTING.md",
            "parses `appinfo/`, `lib/` and `templates/` with the PHP of `min-version` in"
            " `appinfo/info.xml`",
        ),
    ],
    "home-assistant": [
        (name, "`requirements-test.txt`, as the blueprint compiles it for Linux,")
        for name in ("CONTRIBUTING.md", "AGENTS.md")
    ],
    **{
        kind: [
            (
                name,
                "`scripts/check.sh` fails when a line or a branch of the code runs in no"
                " test, by `branch = true` and `fail_under = 100` in the"
                " `[tool.coverage]` tables of `pyproject.toml`.",
            )
            for name in ("CONTRIBUTING.md", "AGENTS.md")
        ]
        + [
            (
                "CONTRIBUTING.md",
                "which mypy checks in its strict mode, as `strict = true` of"
                " `[tool.mypy]` in `pyproject.toml` sets it.",
            ),
            (
                "AGENTS.md",
                "the types, in the strict mode of mypy, as `strict = true` of"
                " `[tool.mypy]` in `pyproject.toml` sets it.",
            ),
        ]
        for kind in PYTHON_KINDS
    },
}


@pytest.mark.parametrize("kind", KINDS)
def test_a_sentence_that_a_file_of_the_project_decides_names_the_file(
    projects: dict[str, Path], kind: str
) -> None:
    sentences = {pair for pairs in NAMED_FILES.values() for pair in pairs}
    for name, said in sorted(sentences):
        text = (projects[kind] / name).read_text(encoding="utf-8")
        wanted = (name, said) in NAMED_FILES.get(kind, [])
        assert (said in text) == wanted, (name, said)
    # The settings that the sentences name are those of the file that a new project gets.
    if kind in PYTHON_KINDS:
        pyproject = tomllib.loads(
            (projects[kind] / "pyproject.toml").read_text(encoding="utf-8")
        )
        assert pyproject["tool"]["coverage"]["run"]["branch"] is True
        assert pyproject["tool"]["coverage"]["report"]["fail_under"] == 100
        assert pyproject["tool"]["mypy"]["strict"] is True


@pytest.mark.parametrize("kind", KINDS)
def test_only_the_guide_of_an_action_names_the_pull_request_of_its_users(
    projects: dict[str, Path], kind: str
) -> None:
    guide = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    said = "Repositories that use the action receive the release as a Dependabot"
    assert (said in releases_of(guide)) == (kind == "github-action")


# Where a new dependency goes, by the kind of project: what a first user has to know
# before the first line of code that needs a package.
NEW_DEPENDENCIES = {
    "python-package": "into `dependencies` of `pyproject.toml`",
    "github-action": "a step of `action.yml` has to install first",
    "home-assistant": "into `requirements` of `custom_components/demo_project/manifest",
    "nextcloud-app": "`composer require vendor/package`",
    "node-package": "`npm install --ignore-scripts <name>`",
    "electron-app": "`npm install --ignore-scripts <name>`",
    "cloudflare-worker": "`npm install --ignore-scripts <name>`",
    "chrome-extension": "Chrome finds no package of `node_modules`",
}


@pytest.mark.parametrize("kind", KINDS)
def test_the_guide_says_how_a_dependency_comes_in(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    guide = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    heading = "\n## A new dependency\n"
    assert (heading in guide) == (kind in NEW_DEPENDENCIES)
    # Each kind says what its shell on Windows is, but for the one that has none there.
    windows = "in Git Bash, which comes with Git, not with the `bash` of PowerShell"
    assert (windows in guide) == (kind != "home-assistant")
    if kind not in NEW_DEPENDENCIES:
        return
    section = guide.split(heading, 1)[1].split("\n## ", 1)[0]
    assert NEW_DEPENDENCIES[kind] in section
    assert "[%" not in section
    assert "\n\n\n" not in guide
    for name in ("requirements-dev", "requirements-test"):
        there = (project / f"{name}.txt").is_file()
        assert (f"--require-hashes -r {name}.txt\n```" in section) == there
        assert (f"`{name}.in`" in section) == there


def test_the_tools_of_a_python_project_install_on_windows(
    projects: dict[str, Path],
) -> None:
    # build, click and pytest need colorama on Windows alone. The lock file, compiled
    # on Linux, lacks what no source asks for, and pip --require-hashes then refuses
    # every package there.
    for kind in ("github-action", "python-package"):
        lock = (projects[kind] / "requirements-dev.txt").read_text(encoding="utf-8")
        assert re.search(r"^colorama==\S+ \\\n    --hash=sha256:", lock, re.MULTILINE)


@pytest.mark.parametrize("kind", KINDS)
def test_the_rules_for_agents_name_the_part_of_the_guide(
    projects: dict[str, Path], kind: str
) -> None:
    agents = (projects[kind] / "AGENTS.md").read_text(encoding="utf-8")
    assert (
        "Text of this project about its requirements for changes, its checks, its"
        " website and its releases goes between the two marked lines of its part in"
        " `CONTRIBUTING.md`" in agents
    )
    # As many as the notice of a pull request knows.
    assert "These ten parts are the only lines of the five files that belong" in agents
    assert (sum(map(len, ownership.PARTS.values())), len(ownership.PARTS)) == (10, 5)
    for name in ownership.PARTS:
        assert f"`{name}`" in agents, name
    assert "`# zizmor: ignore[<audit>]` and the reason" in agents
    assert "the only lines of that file that belong to the project" not in agents


VULNERABILITY = "or at once when it fixes a vulnerability."


def test_a_repository_made_from_the_sample_answers_no_later_and_keeps_its_own_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As docs/faq.md says: the update takes each file of the sample for the template's,
    # which the new answer no longer renders, and deletes it, also where the code of the
    # repository replaced it. So player-switch-for-autodarts brought them back.
    releases = GuideReleases(tmp_path, monkeypatch)
    sample = releases.blueprint / "template/[% if sample_code %]sample.md[% endif %]"
    sample.write_text("The sample.\n", encoding="utf-8", newline="\n")
    releases.release("v1.0.0", releases.current)
    releases.copy("v1.0.0", "chrome-extension", sample_code=True)
    own = releases.project / "sample.md"
    own.write_text("The code of the repository.\n", encoding="utf-8", newline="\n")
    releases.commit(releases.project)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # The release that it is on, as --vcs-ref=:current: of the command line says.
        run_update(
            releases.project,
            vcs_ref="v1.0.0",
            data={"sample_code": False},
            defaults=True,
            overwrite=True,
            quiet=True,
        )
    assert not own.exists()
    deleted = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=D", "-z"],
        cwd=releases.project,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    assert deleted == "sample.md\0"
    releases.git(releases.project, "restore", "--", *deleted.split("\0")[:-1])
    releases.commit(releases.project)
    stored = downstream.read(releases.project / ".copier-answers.yml")
    assert stored["sample_code"] is False
    assert own.read_text(encoding="utf-8") == "The code of the repository.\n"

    # From now on, no update touches it, whatever the sample becomes.
    sample.write_text("Another sample.\n", encoding="utf-8", newline="\n")
    releases.release("v2.0.0", releases.current)
    releases.update("v2.0.0")
    assert own.read_text(encoding="utf-8") == "The code of the repository.\n"


def test_a_real_update_brings_the_sentence_of_an_action_and_merges_around_the_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The reason for the part: a repository that wrote in the paragraphs of `## Releases`
    # conflicted with every update that changed them, as issue-assistant did.
    releases = GuideReleases(tmp_path, monkeypatch)
    current = releases.current
    sentence = (
        " Repositories that use the action receive the release as a Dependabot"
        " pull request."
    )
    kept = f"[% if publish_to == 'github-action' %]{sentence}[% endif %]"
    assert kept in current
    # A release from before the part and the sentence of the kind of project, and a
    # repository that writes the sentence into the paragraph.
    releases.release("v1.0.0", current.replace(kept, "").replace(releases.MARKS, ""))
    releases.copy("v1.0.0", "github-action")
    releases.write_guide(VULNERABILITY, f"{VULNERABILITY}{sentence}")

    # The release that brings them both merges without a conflict, and the sentence is
    # then the blueprint's. A part right after the paragraph would conflict here: a
    # merge marks lines added right after a line that both sides changed.
    releases.release("v2.0.0", current)
    guide = releases.update("v2.0.0")
    assert guide.count(sentence) == 1
    assert f"\n\n{releases.MARKS}" in guide

    # The repository writes its text into the part. A release that changes the
    # paragraphs on both sides of the part keeps the text and brings the new sentences,
    # without a conflict.
    own = "The [release guide](docs/releases.md) describes every step."
    releases.write_guide(ownership.RELEASES_END, f"{own}\n{ownership.RELEASES_END}")
    changes = {
        "The release bot keeps a pull request": "The release bot holds a pull request",
        "A file that the release ships beside": "A file that a release ships beside",
        "By contributing, you agree": "By contributing, you accept",
    }
    next_guide = current
    for old, new in changes.items():
        assert old in next_guide
        next_guide = next_guide.replace(old, new)
    releases.release("v3.0.0", next_guide)
    guide = releases.update("v3.0.0")
    assert f"\n{ownership.RELEASES_START}\n{own}\n{ownership.RELEASES_END}\n" in guide
    for old, new in changes.items():
        assert new in guide
        assert old not in guide


def test_a_real_update_brings_the_part_to_a_repository_with_its_own_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As homedarts-for-autodarts and player-switch-for-autodarts wrote it: a sentence
    # that the blueprint doesn't have stays until the repository moves it, and stops no
    # update.
    releases = GuideReleases(tmp_path, monkeypatch)
    releases.release("v1.0.0", releases.current.replace(releases.MARKS, ""))
    releases.copy("v1.0.0", "home-assistant")
    own = "The [release guide](docs/releases.md) describes every step."
    releases.write_guide(", and delivers it to HACS.", f"; {own}")
    releases.release("v2.0.0", releases.current)
    guide = releases.update("v2.0.0")
    assert f"; {own}" in guide
    assert ", and delivers it to HACS." not in guide
    assert f"\n\n{releases.MARKS}" in guide


# The paragraphs of an app about its end-to-end tests, as both Paperless apps have them
# one blank line after the paragraph of the blueprint about the extensions.
OWN_CHECKS = (
    "The end-to-end tests run the app in Docker against every supported Nextcloud"
    " version; `bash tests/e2e/run.sh` runs them against one version:\n"
    "\n"
    "```sh\n"
    "bash tests/e2e/run-all.sh\n"
    "```\n"
)


def a_nextcloud_app_with_its_own_checks(releases: GuideReleases) -> str:
    """A Nextcloud app made from the guide before the part of the checks, with its own
    paragraphs after the paragraph of the blueprint about the extensions, and the line
    of the current guide that took that paragraph's place."""
    current = releases.current
    [line] = [
        line for line in current.split("\n") if line.startswith(EXTENSIONS_SENTENCE)
    ]
    marks = f"{ownership.CHECKS_START}\n{ownership.CHECKS_END}\n\n"
    assert current.count(marks) == 1
    releases.release(
        "v1.0.0", current.replace(line, COMPOSER_JSON_SENTENCE).replace(marks, "")
    )
    releases.copy("v1.0.0", "nextcloud-app")
    releases.write_guide(
        f"{COMPOSER_JSON_SENTENCE}\n", f"{COMPOSER_JSON_SENTENCE}\n\n{OWN_CHECKS}"
    )
    return line


def test_a_real_update_rewords_the_paragraph_of_an_app_with_its_own_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The update that both Paperless apps take: the paragraph changes as one line, and
    # the marks come before the paragraph about the dev container, so neither touches
    # the lines that the app added right after the paragraph.
    releases = GuideReleases(tmp_path, monkeypatch)
    line = a_nextcloud_app_with_its_own_checks(releases)
    releases.release("v2.0.0", releases.current)
    guide = releases.update("v2.0.0")
    assert COMPOSER_JSON_SENTENCE not in guide
    assert f"```\n\n{line}\n\n{OWN_CHECKS}\n" in guide
    marks = f"{ownership.CHECKS_START}\n{ownership.CHECKS_END}\n"
    assert f"\n\n{marks}\nThe dev container in `.devcontainer/`" in guide


def test_a_real_update_brings_the_part_of_the_checks_above_text_at_their_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # issue-assistant wrote its own paragraphs at the end of the section, after those
    # about the dev container and the tools: marks there would conflict with them.
    releases = GuideReleases(tmp_path, monkeypatch)
    marks = f"{ownership.CHECKS_START}\n{ownership.CHECKS_END}\n\n"
    releases.release("v1.0.0", releases.current.replace(marks, ""))
    releases.copy("v1.0.0", "github-action")
    own = "Update `requirements-dev.txt` with `pip-compile`."
    end = "and `.venv/Scripts/` in place of `.venv/bin/`.\n"
    releases.write_guide(end, f"{end}\n{own}\n")
    releases.release("v2.0.0", releases.current)
    guide = releases.update("v2.0.0")
    assert f"\n\n{marks}The dev container in `.devcontainer/`" in guide
    assert f"{end}\n{own}\n\n## A new dependency\n" in guide


def test_a_real_update_keeps_the_part_of_the_checks_and_changes_what_is_around_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    releases = GuideReleases(tmp_path, monkeypatch)
    line = a_nextcloud_app_with_its_own_checks(releases)
    releases.release("v2.0.0", releases.current)
    releases.update("v2.0.0")
    # The app moves its paragraphs into the part, in a pull request of its own.
    releases.write_guide(f"{line}\n\n{OWN_CHECKS}\n", f"{line}\n\n")
    releases.write_guide(ownership.CHECKS_END, f"{OWN_CHECKS}{ownership.CHECKS_END}")
    # A release that changes the paragraph about the extensions again and those on
    # both sides of the part keeps the text of the app and brings the new sentences.
    changes = {
        line: line.replace("lists each of them", "names each of them"),
        "The dev container in `.devcontainer/` has all of this set up": (
            "The dev container in `.devcontainer/` has all of this ready"
        ),
        "A check that fails explains itself.": "A failing check explains itself.",
    }
    next_guide = releases.current
    for old, new in changes.items():
        assert next_guide.count(old) == 1, old
        next_guide = next_guide.replace(old, new)
    releases.release("v3.0.0", next_guide)
    guide = releases.update("v3.0.0")
    part = f"\n{ownership.CHECKS_START}\n{OWN_CHECKS}{ownership.CHECKS_END}\n"
    assert part in guide
    assert guide.count(OWN_CHECKS) == 1
    for old, new in changes.items():
        assert new in guide
        assert old not in guide


def test_a_node_package_that_no_registry_takes_says_so_everywhere(
    tmp_path: Path, projects: dict[str, Path]
) -> None:
    published = projects["node-package"]
    private = render(
        tmp_path,
        project_name="Demo Project",
        description="A package that stays off npm.",
        project_type="node-package",
        publish_package=False,
    )
    settings = private / ".github/repository.toml"
    for name, said in (
        ("CONTRIBUTING.md", "delivers it to npm"),
        ("CONTRIBUTING.md", "`*.tgz` for what it publishes on npm"),
        (".github/repository.toml", 'PUBLISH_TO = "npm"'),
        (".github/repository.toml", "[environments.npm]"),
        ("SECURITY.md", "gh attestation verify ./*.tgz"),
        (".bestpractices.json", "and from npm"),
        ("README.md", "npm install"),
    ):
        assert said in (published / name).read_text(encoding="utf-8"), said
        assert said not in (private / name).read_text(encoding="utf-8"), said
    assert 'PUBLISH_TO = "none"' in settings.read_text(encoding="utf-8")
    manifest = (private / "package.json").read_text(encoding="utf-8")
    assert json.loads(manifest)["private"] is True
    assert "private" not in json.loads(
        (published / "package.json").read_text(encoding="utf-8")
    )
    answers = (private / ".copier-answers.yml").read_text(encoding="utf-8")
    assert "publish_package: false\n" in answers


def test_a_release_left_as_a_draft_is_finished_by_hand_or_by_a_second_try() -> None:
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    job = job_in(release, "release-please")
    step = step_in(job, "resume")
    # A job that hung after it created the release gets a second try, in which
    # release-please has nothing left to create; without this it would end green.
    assert condition_of(step) == (
        "(github.event_name == 'workflow_dispatch' || github.run_attempt > 1)"
        " && steps.release.outputs.release_created != 'true'"
    )
    assert "--json isDraft" in step["run"]
    for output in ("created", "tag", "sha", "version", "major"):
        assert "steps.resume.outputs." in job["outputs"][output], output


def test_no_merge_takes_the_place_of_a_waiting_release() -> None:
    # GitHub keeps one waiting run for each group without a queue: a merge during the
    # release of homedarts-for-autodarts on 2026-12-21 cancelled its daily run, and it
    # would cancel one that a person started to release at once.
    for name, group in (
        ("release.yml", "release"),
        ("publish-store.yml", "chrome-web-store"),
    ):
        assert workflow_steps.workflow(name)["concurrency"] == {
            "group": group,
            "cancel-in-progress": False,
            "queue": "max",
        }, name


TAKE_UP_THE_DRAFT = "Take up a release that an earlier run left as a draft"


IS_DRAFT = r"release view v1\.2\.3 --repo o/r --json isDraft --jq \.isDraft"


def take_up_the_draft(tmp_path: Path, *answers: Answer) -> workflow_steps.StepResult:
    return workflow_steps.run_step(
        tmp_path,
        "release.yml",
        "release-please",
        TAKE_UP_THE_DRAFT,
        answers=[
            *answers,
            Answer(r"api repos/o/r/commits\?path=.+ --jq .+", "abc1234def\n"),
        ],
        env={"GITHUB_SHA": "fed4321cba"},
        # The version in the manifest, as jq reads it, also on a machine without jq.
        stubs={"jq": "echo 1.2.3", "sleep": workflow_steps.recording("sleep")},
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "answer",
    [
        Answer(IS_DRAFT, "false\n"),
        Answer(IS_DRAFT, err="release not found\n", code=1),
    ],
)
def test_a_run_without_a_draft_has_none_to_finish(
    tmp_path: Path, answer: Answer
) -> None:
    done = take_up_the_draft(tmp_path, answer)

    assert done.returncode == 0, done.stderr
    assert done.stdout == "No draft of v1.2.3 to finish.\n"
    assert done.outputs == {}
    assert len(done.calls) == 1


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_an_outage_leaves_no_draft_behind_a_green_run(tmp_path: Path) -> None:
    # A second try runs when GitHub failed the first, often in the same outage: it took
    # an error of GitHub for no draft and ended green, and the release stayed a draft.
    down = "gh: Bad Gateway (HTTP 502)\n"
    again = take_up_the_draft(
        tmp_path / "again",
        Answer(IS_DRAFT, err=down, code=1, once=True),
        Answer(IS_DRAFT, "true\n"),
    )
    assert again.returncode == 0, again.stderr
    assert again.outputs["tag"] == "v1.2.3"
    assert again.stubbed == ["sleep 10"]

    gone = take_up_the_draft(tmp_path / "gone", Answer(IS_DRAFT, err=down, code=1))
    assert gone.returncode == 1
    assert gone.outputs == {}
    assert "::error::GitHub didn't say whether v1.2.3 is still a draft" in gone.stdout
    assert gone.stubbed == ["sleep 10", "sleep 20"]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_second_try_of_a_release_takes_up_its_draft(tmp_path: Path) -> None:
    done = take_up_the_draft(tmp_path, Answer(IS_DRAFT, "true\n"))

    assert done.returncode == 0, done.stderr
    assert done.outputs["tag"] == "v1.2.3"
    assert done.outputs["sha"] == "abc1234def"
    assert done.outputs["version"] == "1.2.3"
    assert done.outputs["major"] == "1"


# What each kind of release ships, which its SBOMs describe: the files of its package,
# as an archive in the assets, and what lies beside it that the SBOMs leave out.
PACKAGES: dict[str, dict[str, dict[str, str] | None]] = {
    "hacs": {"demo.zip": {"manifest.json": "{}\n", "sensor.py": ""}},
    "pypi": {
        "demo-1.2.3-py3-none-any.whl": {
            "demo/__init__.py": "",
            "demo-1.2.3.dist-info/METADATA": "Name: demo\nVersion: 1.2.3\n",
        },
        # The sources, which build the same files as the wheel.
        "demo-1.2.3.tar.gz": {"demo-1.2.3/PKG-INFO": ""},
    },
    "npm": {"demo-1.2.3.tgz": {"package/package.json": "{}\n"}},
    "nextcloud-appstore": {
        "demo.tar.gz": {"demo/appinfo/info.xml": "<info/>\n"},
        "demo.tar.gz.sig": None,
    },
    "chrome-web-store": {"demo-1.2.3.zip": {"manifest.json": "{}\n", "lib/sw.js": ""}},
}


SHIPPED = {
    "hacs": ["manifest.json", "sensor.py"],
    "pypi": ["demo-1.2.3.dist-info/METADATA", "demo/__init__.py"],
    "npm": ["package/package.json"],
    "nextcloud-appstore": ["demo/appinfo/info.xml"],
    "chrome-web-store": ["lib/sw.js", "manifest.json"],
}


# The tree of the tag of a project that ships its sources, with what only checks,
# tests and documents it, the tools of the blueprint among them.
SOURCES = {
    "action.yml": "runs: {}\n",
    "demo.py": "",
    "requirements.txt": "requests==2.32.5\n",
    "requirements-dev.txt": "pytest==9.0.0\n",
    "requirements-fuzz.txt": "atheris==2.3.0\n",
    "requirements-test.in": "pytest\n",
    "requirements-images.txt": "playwright==1.55.0\n",
    "stacks/docs/requirements-docs.txt": "mkdocs==1.6.1\n",
    ".devcontainer/devcontainer.json": "{}\n",
    ".githooks/pre-push": "",
    ".github/workflows/ci.yml": "on: push\n",
    ".github/docs-requirements.txt": "mkdocs==1.6.1\n",
    "changelog.d/x.md": "",
    "docs/index.md": "",
    "fuzz/fuzz_demo.py": "",
    "scripts/check.sh": "",
    "test/demo.test.ts": "",
    "tests/test_demo.py": "",
}


def unpack_what_the_release_ships(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    publish_to: str,
    project: Mapping[str, dict[str, str] | None] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Runs *Unpack what the release ships* of build-release.yml in the checkout of a
    tag of SOURCES, with the package of PUBLISH_TO among the assets and the archives
    of project as those that scripts/release-assets.sh built; the folder of the
    package is tmp_path/temp/package."""
    build = (ROOT / ".github/workflows/build-release.yml").read_text(encoding="utf-8")
    # The checkout of the tag, with a file that the tag doesn't have.
    checkout = tmp_path / "checkout"
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name, text in SOURCES.items():
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        (checkout / name).write_text(text, encoding="utf-8", newline="\n")
    for arguments in (
        ["init", "--quiet"],
        ["add", "--all"],
        ["-c", "user.name=A", "-c", "user.email=a@example.com", "commit", "-qm", "v"],
    ):
        subprocess.run(["git", *arguments], cwd=checkout, check=True)
    (checkout / "build").mkdir()
    (checkout / "build/demo.tar.gz").write_bytes(b"not a release\n")
    assets = tmp_path / "assets"
    assets.mkdir()
    for name, files in PACKAGES.get(publish_to, {}).items():
        archive(assets / name, files)
    built = tmp_path / "temp/project-assets"
    built.mkdir(parents=True)
    for name, files in (project or {}).items():
        archive(built / name, files)

    # The paths relative to the checkout, which the tar of Git for Windows takes, where
    # it reads the C: of an absolute path as the name of a host.
    result, _ = run_workflow_step(
        tmp_path,
        script_of(build, "Unpack what the release ships"),
        checkout,
        {"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        RUNNER_TEMP="../temp",
        ASSETS="../assets",
        PUBLISH_TO=publish_to,
    )
    return result


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "publish_to",
    [
        *PACKAGES,
        *("github-action", "ghcr", "installers", "cloudflare-workers", "none", ""),
    ],
)
def test_the_sboms_describe_what_a_release_ships(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, publish_to: str
) -> None:
    result = unpack_what_the_release_ships(tmp_path, monkeypatch, publish_to)

    assert result.returncode == 0, result.stdout + result.stderr
    package = tmp_path / "temp/package"
    # Only what its users install; an action, an image, an Electron app, a Worker or a
    # project without a package ships the sources of its tag, without the tools of its
    # checks, its website and its workflows.
    assert sorted(files_of(package)) == SHIPPED.get(
        publish_to, ["action.yml", "demo.py", "requirements.txt"]
    )


# The archives that a scripts/release-assets.sh built: the zip of a browser extension
# and a tarball, beside a file that is no archive.
PROJECT_ARCHIVES: dict[str, dict[str, str] | None] = {
    "demo-extension-1.2.3.zip": {"manifest.json": "{}\n", "popup.js": ""},
    "demo-cli-1.2.3.tar.gz": {"cli/run.js": ""},
    "demo-extension-1.2.3.crx": None,
}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("publish_to", "shipped"),
    [
        # What the script built is the package of a project that no registry delivers.
        ("none", ["cli/run.js", "manifest.json", "popup.js"]),
        # A repository without the variable publishes nowhere, as for none.
        ("", ["cli/run.js", "manifest.json", "popup.js"]),
        # Beside a package, or for an action, the SBOMs describe what they did before.
        ("github-action", ["action.yml", "demo.py", "requirements.txt"]),
        ("npm", SHIPPED["npm"]),
    ],
)
def test_the_sboms_describe_the_archives_of_the_project_where_no_registry_delivers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, publish_to: str, shipped: list[str]
) -> None:
    result = unpack_what_the_release_ships(
        tmp_path, monkeypatch, publish_to, PROJECT_ARCHIVES
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(files_of(tmp_path / "temp/package")) == shipped


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_release_without_its_package_gets_no_sboms(tmp_path: Path) -> None:
    build = (ROOT / ".github/workflows/build-release.yml").read_text(encoding="utf-8")
    (tmp_path / "assets").mkdir()

    result, _ = run_workflow_step(
        tmp_path,
        script_of(build, "Unpack what the release ships"),
        tmp_path,
        {},
        RUNNER_TEMP="temp",
        ASSETS="assets",
        PUBLISH_TO="pypi",
    )

    assert result.returncode == 1
    assert "::error::The release has no package for its SBOMs to describe." in (
        result.stdout
    )


# A stand-in for syft, in the archive of its release: it writes the root of each SBOM
# as syft does, by the name and version that it is given or by those of $ROOT, and one
# package, $PACKAGE, of the same version.
FAKE_SYFT = """\
#!/usr/bin/env bash
echo "syft $*" >> "$CALLS"
outputs=()
while (($#)); do
  case "$1" in
    --source-name) name="$2"; shift ;;
    --source-version) version="$2"; shift ;;
    --output) outputs+=("$2"); shift ;;
  esac
  shift
done
read -r name version <<<"${ROOT:-$name $version}"
root="SPDXRef-DocumentRoot-Directory-$name"
for output in "${outputs[@]}"; do
  case "$output" in
    spdx-json=*)
      printf '{"packages": [{"SPDXID": "SPDXRef-Package-x", "name": "%s", "versionInfo": "%s"},
        {"SPDXID": "%s", "name": "%s", "versionInfo": "%s"}], "relationships": [{"spdxElementId":
        "SPDXRef-DOCUMENT", "relatedSpdxElement": "%s", "relationshipType": "DESCRIBES"}]}\\n' \\
        "${PACKAGE:-x}" "$version" "$root" "$name" "$version" "$root" > "${output#*=}" ;;
    cyclonedx-json=*)
      printf '{"metadata": {"component": {"type": "file", "name": "%s", "version": "%s"}}}\\n' \\
        "$name" "$version" > "${output#*=}" ;;
  esac
done
"""


def describe_the_release(
    tmp_path: Path,
    publish_to: str,
    project: tuple[str, ...] = (),
    **variables: str,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Runs the step that writes the SBOMs, with the stand-in for syft in the archive
    of its release, which the step that downloads the tools of the build left in
    $RUNNER_TEMP and the step checks by its sha256 again, and with the files of
    project as those that scripts/release-assets.sh built."""
    build = (ROOT / ".github/workflows/build-release.yml").read_text(encoding="utf-8")
    pin = dict(re.findall(r"(SBOM_SYFT_(?:VERSION|SHA256)): (\S+)", build))
    for folder in ("temp/project-assets", "assets"):
        (tmp_path / folder).mkdir(parents=True)
    release = tmp_path / "temp/syft.tar.gz"
    with tarfile.open(release, "w:gz") as tarred:
        data = FAKE_SYFT.encode()
        info = tarfile.TarInfo("syft")
        info.size = len(data)
        info.mode = 0o755
        tarred.addfile(info, io.BytesIO(data))
    for name in project:
        (tmp_path / "temp/project-assets" / name).write_bytes(b"an asset\n")
    return run_workflow_step(
        tmp_path,
        script_of(build, "Describe it in the SBOMs, as SPDX and as CycloneDX"),
        tmp_path,
        {},
        **{
            "RUNNER_TEMP": "temp",
            "ASSETS": "assets",
            "PUBLISH_TO": publish_to,
            "NAME": "demo",
            "VERSION": "1.2.3",
            "SUPPLIER": "Someone",
            "SBOM_SYFT_VERSION": pin["SBOM_SYFT_VERSION"],
            "SBOM_SYFT_SHA256": hashlib.sha256(release.read_bytes()).hexdigest(),
            **variables,
        },
    )


@WITH_JQ
@pytest.mark.parametrize(
    ("publish_to", "catalogers"),
    [
        ("hacs", "image"),
        ("pypi", "image"),
        ("npm", "image"),
        ("nextcloud-appstore", "image"),
        ("chrome-web-store", "image"),
        ("github-action", "directory"),
        ("ghcr", "directory"),
        ("installers", "directory"),
        ("cloudflare-workers", "directory"),
        ("none", "directory"),
    ],
)
def test_the_sboms_name_the_release_by_its_version(
    tmp_path: Path, publish_to: str, catalogers: str
) -> None:
    result, calls = describe_the_release(tmp_path, publish_to)

    assert result.returncode == 0, result.stdout + result.stderr
    # A package lists what it installs, as an image does; sources what they declare.
    (scan,) = [call for call in calls if call.startswith("syft ")]
    assert scan == (
        f"syft scan dir:temp/package --quiet --override-default-catalogers {catalogers}"
        " --source-name demo --source-version 1.2.3 --source-supplier Someone"
        " --output spdx-json=assets/demo.spdx.json"
        " --output cyclonedx-json=assets/demo.cdx.json"
    )
    for name in ("demo.spdx.json", "demo.cdx.json"):
        assert (tmp_path / "assets" / name).is_file(), name


@WITH_JQ
@pytest.mark.parametrize(
    ("publish_to", "project", "catalogers"),
    [
        # The zips and tarballs of scripts/release-assets.sh are a package.
        ("none", ("demo-extension-1.2.3.zip",), "image"),
        ("", ("demo-extension-1.2.3.zip",), "image"),
        ("none", ("demo-cli-1.2.3.tar.gz", "demo.crx"), "image"),
        # Another file is no package: the sources of the tag are what ships.
        ("none", ("demo.crx",), "directory"),
        # Beside an action, the sources stay what the SBOMs describe.
        ("github-action", ("demo-extension-1.2.3.zip",), "directory"),
    ],
)
def test_the_sboms_list_what_the_archives_of_the_project_install(
    tmp_path: Path, publish_to: str, project: tuple[str, ...], catalogers: str
) -> None:
    result, calls = describe_the_release(tmp_path, publish_to, project)

    assert result.returncode == 0, result.stdout + result.stderr
    (scan,) = [call for call in calls if call.startswith("syft ")]
    assert f" --override-default-catalogers {catalogers} " in scan


@WITH_JQ
@pytest.mark.parametrize(
    ("root", "package"),
    [
        # The folder of the repository, as the SBOMs of the releases before named it.
        (". 1.2.3", "x"),
        ("demo 1.2.2", "x"),
        # A package of the name and version of the release that isn't the root.
        ("other 1.2.3", "demo"),
    ],
)
def test_the_build_stops_at_an_sbom_that_does_not_name_the_release(
    tmp_path: Path, root: str, package: str
) -> None:
    result, _ = describe_the_release(tmp_path, "pypi", ROOT=root, PACKAGE=package)

    assert result.returncode == 1
    assert "::error::The SBOMs don't name the release demo 1.2.3 at their root" in (
        result.stdout
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_build_stops_at_a_syft_that_is_not_its_release(tmp_path: Path) -> None:
    result, calls = describe_the_release(tmp_path, "pypi", SBOM_SYFT_SHA256="0" * 64)

    assert result.returncode != 0
    assert not [call for call in calls if call.startswith("syft ")]


def test_the_sboms_of_a_release_are_checked_by_its_name_and_version() -> None:
    workflows = ROOT / ".github/workflows"
    build = (workflows / "build-release.yml").read_text(encoding="utf-8")
    verify = (workflows / "verify-release.yml").read_text(encoding="utf-8")
    describe = "Describe it in the SBOMs, as SPDX and as CycloneDX"
    write = script_of(build, describe)
    check = script_of(verify, "Verify the release as its users can")

    def filters(script: str) -> list[str]:
        return re.findall(r"^(?:spdx|cyclonedx)='.*?'$", script, re.DOTALL | re.M)

    # The build checks the SBOMs as the verification does, before the release is
    # immutable, so the tests of the build cover both.
    assert len(filters(write)) == 2
    assert filters(write) == filters(check)
    assert "for sbom in *.spdx.json *.cdx.json; do" in check
    assert 'name="${GH_REPO#*/}"' in check
    assert check.index('version="${TAG#v}"') < check.index("for sbom in")
    assert check.index('version="${TAG#v}"') < check.index('case "$PUBLISH_TO" in')
    # The name of the repository and the version of the release, in the build too.
    variables = step_named(build, describe)["env"]
    assert variables["NAME"] == "${{ github.event.repository.name }}"
    assert variables["VERSION"] == "${{ inputs.version }}"
    # syft comes from its release, checked by its sha256, into the job that may write
    # the release; no action downloads its installer there.
    assert "anchore/sbom-action" not in build
    assert "sha256sum --check --strict" in write
    # After the package is built and before the assets are attested.
    order = [
        "Build the Nextcloud app",
        "Write the version of the release into the Nextcloud app",
        "Sign the Nextcloud app",
        "Check the version of the signed Nextcloud app",
        "Check the signed Nextcloud app",
        "Unpack what the release ships",
        describe,
        "Write the advisories that don't affect the release",
        "Attest the provenance of every asset",
    ]
    names = names_of(job_with(build, describe))
    assert [names.index(name) for name in order] == sorted(
        names.index(name) for name in order
    )
    # The advisories that don't affect the release name it as its SBOMs do, by the
    # default of the CLI: the tag without its v, as release.yml tags it. No --version,
    # which the blueprint.py of an older tag rejects when its draft is finished by hand.
    vex = script_of(build, "Write the advisories that don't affect the release")
    assert ' vex "$GITHUB_REPOSITORY" "$TAG" ' in vex
    assert "--version" not in vex
    assert 'tag="v$version"' in (ROOT / ".github/workflows/release.yml").read_text(
        encoding="utf-8"
    )


# How the build, the delivery and the verification read the version in the package of
# a Nextcloud app, which the App Store takes for the version of its release (#635).
PACKAGED_VERSION = (
    "packaged=\"$(python3 -c 'import sys, tarfile, xml.etree.ElementTree as t;"
    ' info = tarfile.open(sys.argv[1]).extractfile(sys.argv[2] + "/appinfo/info.xml");'
    ' print((t.parse(info).getroot().findtext("version") or "").strip())\' \\'
)


def test_a_beta_of_a_nextcloud_app_reaches_the_app_store_with_its_own_version(
    projects: Mapping[str, Path],
) -> None:
    flows = {
        name: (projects["nextcloud-app"] / ".github/workflows" / name).read_text(
            encoding="utf-8"
        )
        for name in ("build-release.yml", "release.yml", "verify-release.yml")
    }
    # A Nextcloud app renders the release workflows of the blueprint, with the key
    # that signs it passed to its build.
    for name, text in flows.items():
        own = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        assert names_of_jobs(text) == names_of_jobs(own), name
    build = job_with(flows["build-release.yml"], "Sign the Nextcloud app")
    names = names_of(build)
    write = "Write the version of the release into the Nextcloud app"
    check = "Check the version of the signed Nextcloud app"
    # The version goes into the unpacked package before the signature covers it, and
    # the signed package is checked before the project's own check and the draft.
    assert (
        names.index("Build the Nextcloud app")
        < names.index(write)
        < names.index("Sign the Nextcloud app")
        < names.index(check)
        < names.index("Check the signed Nextcloud app")
    )
    for name in (write, check):
        found = step_named(build, name)
        assert found["if"] == "env.PUBLISH_TO == 'nextcloud-appstore'"
        assert found["env"] == {
            "APP_ID": "${{ steps.nextcloud.outputs.app-id }}",
            "VERSION": "${{ inputs.version }}",
        }
    assert '"$RUNNER_TEMP/signing/$APP_ID/appinfo/info.xml" appinfo/info.xml' in (
        script_of(build, write)
    )
    # A beta goes to the App Store, as a beta of its own version, never as a nightly,
    # which would delete the nightly before it; a beta of an action moves no tag.
    delivery = job_in(flows["release.yml"], "nextcloud-appstore")
    assert delivery["if"] == "vars.PUBLISH_TO == 'nextcloud-appstore'"
    submit = script_of(delivery, "Submit the signed package of the public release")
    assert "nightly: false" in submit
    assert submit.index(PACKAGED_VERSION) < submit.index("curl ")
    assert condition_of(job_in(flows["release.yml"], "github-action")) == (
        "vars.PUBLISH_TO == 'github-action' && "
        "!contains(needs.release-please.outputs.tag, '-')"
    )
    # The three read the version of the package alike, in the same words.
    assert PACKAGED_VERSION in script_of(build, check)
    assert PACKAGED_VERSION in script_of(
        flows["verify-release.yml"], "Verify the release as its users can"
    )


# What HACS reads of an integration: hacs.json at the tag, which names the zip of the
# release, and the manifest.json at the root of that zip, by the name of its folder.
HACS_JSON = {"name": "Demo", "zip_release": True, "filename": "demo.zip"}


HACS_MANIFEST = {"domain": "demo", "name": "Démo", "version": "1.2.3"}


# The gitsign that the stand-in for curl downloads: it verifies every tag.
GITSIGN = b"#!/usr/bin/env bash\nexit 0\n"


# What every check of a provenance demands besides its workflow: a run for main, the
# only branch whose runs make releases, on a runner of GitHub. gh answers only a
# check that demands it, so a check without it fails.
TRUSTED_RUN = " --source-ref refs/heads/main --deny-self-hosted-runners"


def verify_a_hacs_release(
    tmp_path: Path,
    *,
    tag: str = "v1.2.3",
    prerelease: bool = False,
    latest: str = "v1.2.3",
    hacs: Mapping[str, object] = HACS_JSON,
    manifest: Mapping[str, str] | None = None,
    zipped: dict[str, str] | None = None,
    zip_name: str = "demo.zip",
    publish_to: str = "hacs",
    extra: Mapping[str, str] | None = None,
    unattested: str | None = None,
    answers: Sequence[Answer] = (),
) -> workflow_steps.StepResult:
    """Runs the verification of a release of the integration demo, delivered to HACS,
    with gh, git and curl as stand-ins: everything verifies, but for what the test
    changes, such as the manifest.json in the zip or the files of the zip, with the
    extra assets of a scripts/release-assets.sh, without the provenance of the asset
    unattested, or the delivery, such as the image of the release in GHCR. A planned
    answer of gh goes before the others."""
    version = tag.removeprefix("v")
    assets = tmp_path / "runner/assets"
    assets.mkdir(parents=True)
    attached = {
        "r.spdx.json": {
            "packages": [{"SPDXID": "SPDXRef-r", "name": "r", "versionInfo": version}],
            "relationships": [
                {
                    "spdxElementId": "SPDXRef-DOCUMENT",
                    "relationshipType": "DESCRIBES",
                    "relatedSpdxElement": "SPDXRef-r",
                }
            ],
        },
        "r.cdx.json": {"metadata": {"component": {"name": "r", "version": version}}},
        "provenance.sigstore.json": {"dsseEnvelope": {}},
    }
    for name, content in attached.items():
        (assets / name).write_text(json.dumps(content), encoding="utf-8")
    written = json.dumps(HACS_MANIFEST | {"version": version} | dict(manifest or {}))
    archive(
        assets / zip_name,
        {"manifest.json": written, "sensor.py": ""} if zipped is None else zipped,
    )
    for name, text in (extra or {}).items():
        (assets / name).write_text(text, encoding="utf-8")
    # gh attestation verify fails for an asset without its signed provenance.
    missing = (
        [Answer(rf"attestation verify {re.escape(unattested)} .*", code=1)]
        if unattested
        else []
    )
    release = {
        "tag_name": tag,
        "immutable": True,
        "prerelease": prerelease,
        "assets": [{"name": "provenance.sigstore.json"}],
    }
    sha = "1" * 40
    folders = [{"name": "__init__.py", "type": "file"}, {"name": "demo", "type": "dir"}]
    return workflow_steps.run_step(
        tmp_path,
        "verify-release.yml",
        "verify",
        "Verify the release as its users can",
        answers=[
            *answers,
            exact(f"api repos/o/r/releases/tags/{tag}", json.dumps(release)),
            exact(f"api repos/o/r/commits/{tag} --jq .sha", f"{sha}\n"),
            exact(
                f"api repos/o/r/commits/{sha} --jq .commit.verification.verified",
                "true\n",
            ),
            exact(f"release download {tag}"),
            # gitsign through the API.
            Answer(
                r"release download v\S+ --repo sigstore/gitsign --pattern \S+"
                r" --output \S+ --clobber",
                GITSIGN.decode(),
            ),
            *missing,
            Answer(
                r"attestation verify (?!oci://)\S+ --repo o/r --signer-workflow"
                r" o/r/\.github/workflows/build-release\.yml"
                + re.escape(TRUSTED_RUN)
                + r"( --bundle provenance\.sigstore\.json)?"
            ),
            # The image, which its own isolated build attests.
            exact(
                f"attestation verify oci://ghcr.io/o/r:{version} --repo o/r"
                " --signer-workflow o/r/.github/workflows/build-image.yml" + TRUSTED_RUN
            ),
            exact(
                "api -H Accept: application/vnd.github.raw+json"
                f" repos/o/r/contents/hacs.json?ref={tag}",
                json.dumps(hacs),
            ),
            Answer(
                re.escape(f"api repos/o/r/contents/custom_components?ref={tag} --jq ")
                + ".*",
                json=folders,
            ),
            Answer(
                re.escape("api repos/o/r/releases/latest --jq .tag_name"),
                json={"tag_name": latest},
            ),
        ],
        env={
            "TAG": tag,
            "PUBLISH_TO": publish_to,
            "WEEKLY": "false",
            # Unset, as in a project of another kind: every system its installers.
            "INSTALLERS_REQUIRED": "",
            "GITSIGN_SHA256": hashlib.sha256(GITSIGN).hexdigest(),
        },
        stubs={
            # The signed tag of the release, with its name inside, in the repository
            # that git init made.
            "git": workflow_steps.recording(
                "git",
                '[[ "$1" != init ]] || mkdir -p "${@: -1}"\n'
                '[[ "$*" != *" cat-file -t "* ]] || echo tag\n'
                f'[[ "$*" != *" cat-file tag "* ]] || printf "tag %s\\n\\n" {tag}',
            ),
            "python3": PYTHON3,
            "sleep": workflow_steps.recording("sleep"),
        },
    )


@WITH_JQ
def test_an_error_of_github_is_no_newer_release_that_hacs_offers(
    tmp_path: Path,
) -> None:
    # gh prints the body of the error as well: sort -V put its { behind every version,
    # and the verification passed with "HACS offers the newer release {"message": …}".
    done = verify_a_hacs_release(
        tmp_path,
        answers=[
            Answer(
                r"api repos/o/r/releases/latest .*",
                err="gh: Server Error (HTTP 502)\n",
                code=1,
            )
        ],
    )

    assert done.returncode == 1
    assert (
        "- ✘ The latest release is none, not v1.2.3, so HACS doesn't offer it.\n"
    ) in done.summary
    assert "message" not in done.summary
    assert done.stubbed[-3:] == ["sleep 10", "sleep 20", "sleep 0"]


@WITH_JQ
@pytest.mark.parametrize(
    ("tag", "prerelease", "latest", "offered"),
    [
        (
            "v1.2.3",
            False,
            "v1.2.3",
            "HACS offers v1.2.3 to every user, as the latest release.",
        ),
        (
            "v1.3.0-beta.1",
            True,
            "v1.2.3",
            "HACS offers the prerelease v1.3.0-beta.1 only to those who show its betas.",
        ),
        # An older release, verified by hand: 1.10.0 is newer than 1.2.3.
        (
            "v1.2.3",
            False,
            "v1.10.0",
            "HACS offers the newer release v1.10.0; v1.2.3 stays for those who choose it.",
        ),
    ],
)
def test_the_zip_that_hacs_installs_is_verified(
    tmp_path: Path, tag: str, prerelease: bool, latest: str, offered: str
) -> None:
    done = verify_a_hacs_release(
        tmp_path, tag=tag, prerelease=prerelease, latest=latest
    )

    assert done.returncode == 0, done.stdout + done.stderr
    version = tag.removeprefix("v")
    for line in (
        "demo.zip holds the integration demo at its root,"
        " as HACS unpacks it into custom_components/demo/.",
        f"Its manifest.json has the version {version}, which Home Assistant shows.",
        offered,
    ):
        assert f"- ✔ {line}\n" in done.summary, done.summary
    assert "✘" not in done.summary
    assert f"The release {tag} verifies." in done.summary


@WITH_JQ
@pytest.mark.parametrize("unattested", [None, "demo-extension-1.2.3.zip"])
def test_the_verification_fails_for_an_asset_of_the_project_without_its_provenance(
    tmp_path: Path, unattested: str | None
) -> None:
    # Every asset, those of a scripts/release-assets.sh too, carries the signed
    # provenance of the isolated build, or the release doesn't verify.
    done = verify_a_hacs_release(
        tmp_path, extra={"demo-extension-1.2.3.zip": "built\n"}, unattested=unattested
    )

    attested = (
        "- ✔ demo-extension-1.2.3.zip carries the signed provenance of the isolated"
        " build.\n"
    )
    missing = (
        "- ✘ demo-extension-1.2.3.zip has no valid provenance of the isolated build.\n"
    )
    assert (done.returncode == 0) is (unattested is None), done.stdout + done.stderr
    assert (attested in done.summary) is (unattested is None), done.summary
    assert (missing in done.summary) is (unattested is not None), done.summary


@WITH_JQ
@pytest.mark.parametrize("unattested", [None, "demo-extension-1.2.3.zip"])
def test_the_verification_of_a_chrome_extension_needs_the_provenance_of_its_zip(
    tmp_path: Path, unattested: str | None
) -> None:
    # The whole step: the right manifest in the zip doesn't make up for a zip without
    # the signed provenance of the isolated build, the one that the store then gets.
    done = verify_a_hacs_release(
        tmp_path,
        publish_to="chrome-web-store",
        zip_name="demo-extension-1.2.3.zip",
        zipped={
            "manifest.json": json.dumps({"manifest_version": 3, "version": "1.2.3"})
        },
        unattested=unattested,
    )

    assert (done.returncode == 0) is (unattested is None), done.stdout + done.stderr
    assert (
        "- ✔ ./demo-extension-1.2.3.zip holds the manifest.json of Manifest V3 and the"
        " version 1.2.3 at its root"
    ) in done.summary
    attested = "demo-extension-1.2.3.zip carries the signed provenance of the isolated"
    missing = "demo-extension-1.2.3.zip has no valid provenance of the isolated build."
    assert (f"- ✔ {attested}" in done.summary) is (unattested is None), done.summary
    assert (f"- ✘ {missing}" in done.summary) is (unattested is not None), done.summary


@WITH_JQ
@pytest.mark.parametrize(
    ("change", "problem"),
    [
        # The integration one folder too deep, as a zip of its folder would hold it.
        (
            {"zipped": {"demo/manifest.json": json.dumps(HACS_MANIFEST)}},
            "demo.zip has no manifest.json at its root,"
            " so HACS unpacks the integration one folder too deep.",
        ),
        (
            {"zip_name": "other.zip"},
            "The release has no demo.zip, the zip that hacs.json names for HACS.",
        ),
        (
            {"hacs": {"name": "Demo", "filename": "demo.zip"}},
            "hacs.json at v1.2.3 names no zip_release and filename, so HACS installs"
            " the files of the tag, not the asset with the provenance.",
        ),
        (
            {"manifest": {"version": "1.2.2"}},
            "The manifest.json of demo.zip has the version 1.2.2, not 1.2.3.",
        ),
        (
            {"manifest": {"domain": "other"}},
            "The manifest.json of demo.zip has the domain other,"
            " not that of custom_components/demo/ at v1.2.3.",
        ),
        (
            {"prerelease": True},
            "v1.2.3 is marked as a prerelease,"
            " so HACS offers it only to those who show its betas.",
        ),
        (
            {"tag": "v1.3.0-beta.1"},
            "v1.3.0-beta.1 has the version of a prerelease but isn't marked as one,"
            " so HACS offers it to every user.",
        ),
        (
            {"latest": "v1.2.2"},
            "The latest release is v1.2.2, not v1.2.3, so HACS doesn't offer it.",
        ),
    ],
)
def test_a_zip_that_hacs_would_install_wrong_fails_the_verification(
    tmp_path: Path, change: dict[str, Any], problem: str
) -> None:
    done = verify_a_hacs_release(tmp_path, **change)

    assert done.returncode == 1, done.stdout + done.stderr
    assert f"::error::{problem}\n" in done.stdout
    assert f"- ✘ {problem}\n" in done.summary
    # The one problem of the release: every other check passes.
    assert done.summary.count("✘") == 1, done.summary
    assert "has 1 problem(s)." in done.summary


@WITH_JQ
@pytest.mark.parametrize("publish_to", ["hacs", "ghcr"])
def test_the_provenance_of_a_release_is_that_of_main_on_github(
    tmp_path: Path, publish_to: str
) -> None:
    done = verify_a_hacs_release(tmp_path, publish_to=publish_to)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "✘" not in done.summary
    # Every check of a provenance names the workflow that made it and demands a run
    # for main on a runner of GitHub, also that of the image in GHCR, which its own
    # isolated build attests.
    checks = done.called("attestation verify ")
    assert checks
    for check in checks:
        assert " --signer-workflow o/r/.github/workflows/" in check, check
        assert TRUSTED_RUN in check, check
    image = "ghcr.io/o/r:1.2.3 carries the signed provenance of its isolated build."
    assert (f"- ✔ {image}\n" in done.summary) == (publish_to == "ghcr")


def test_a_release_that_someone_else_publishes_is_verified_at_once() -> None:
    verify = workflow_steps.workflow("verify-release.yml")
    assert verify["on"]["release"] == {"types": ["published"]}
    step = step_in(job_in(verify, "verify"), "Verify the release as its users can")
    # The release that was just published, not the latest, which a prerelease isn't.
    assert step["env"]["TAG"] == (
        "${{ github.event.client_payload.tag || inputs.tag || "
        "github.event.release.tag_name }}"
    )
    # The release workflow publishes with the token of its job, whose events start no
    # workflow: the event comes only from a release that it didn't publish, and its
    # own releases aren't verified twice.
    release = workflow_steps.workflow("release.yml")
    publish = step_in(job_in(release, "publish"), "Make the complete release public")
    assert publish["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    assert "gh release edit" in publish["run"]
    # It hands them over itself, by the one event for which that token starts a workflow.
    assert verify["on"]["repository_dispatch"] == {"types": ["release-published"]}
    # And its failure reaches the bot-health bot, as GitHub mails it only to whoever
    # published the release.
    health = workflow_steps.workflow("bot-health.yml")
    assert "Release verification" in health["on"]["workflow_run"]["workflows"]


# Where a job of the release workflow delivers the release, and where none does.
DELIVERED_BY_A_JOB = ("pypi", "npm", "ghcr", "nextcloud-appstore", "github-action")
DELIVERED_WITHOUT = (
    "none",
    "hacs",
    "installers",
    "chrome-web-store",
    "cloudflare-workers",
)


@pytest.mark.parametrize("publish_to", [*DELIVERED_BY_A_JOB, *DELIVERED_WITHOUT])
def test_what_follows_a_public_release_holds_up_no_other(publish_to: str) -> None:
    # The next release waits in the group of the workflow until the last job of the run
    # before it ends, and each job waits for a runner first: twenty minutes on a busy
    # day. So the verification and the bots after it have a run of their own.
    release = workflow_steps.workflow("release.yml")
    assert release["concurrency"]["group"] == "release"
    after = {"assets", "release-please", "publish", "dependabot"}
    delivers = {
        name: job
        for name, job in release["jobs"].items()
        if name not in after and "vars.PUBLISH_TO ==" in str(job.get("if"))
    }
    assert set(release["jobs"]) == {*after, *delivers, "hand-over"}
    for each in release["jobs"].values():
        assert "verify-release" not in str(each.get("uses"))
    delivered = [
        name
        for name, job in delivers.items()
        if f"vars.PUBLISH_TO == '{publish_to}'" in job["if"]
    ]
    assert len(delivered) == (publish_to in DELIVERED_BY_A_JOB)
    # Exactly one of the two hands the release over: the job that publishes it, or the
    # one after the delivery, as the verification looks for the release there.
    hands_over = step_in(
        job_in(release, "publish"), "Hand the public release over to its verification"
    )
    last = job_in(release, "hand-over")
    kinds = '["pypi", "npm", "ghcr", "nextcloud-appstore", "github-action"]'
    assert json.loads(kinds) == list(DELIVERED_BY_A_JOB)
    asks = f"contains(fromJSON('{kinds}'), vars.PUBLISH_TO)"
    assert condition_of(hands_over) == f"!{asks}"
    assert condition_of(last) == (
        "!cancelled() && needs.publish.result == 'success' && "
        f"{asks} && "
        "!contains(needs.*.result, 'failure') && "
        "!contains(needs.*.result, 'cancelled')"
    )
    assert set(last["needs"]) == {"release-please", "publish", *delivers}
    # Neither has a right that it didn't have: the event takes the contents, which the
    # job that publishes writes anyway, and the start by hand the actions alone.
    assert job_in(release, "publish")["permissions"] == {
        "attestations": "read",
        "contents": "write",
        "discussions": "write",
    }
    assert last["permissions"] == {"actions": "write"}
    assert "secrets." not in values_of(last)
    assert "environment" not in last


def package_for_hacs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
    manifest: dict[str, Any],
) -> tuple[workflow_steps.StepResult, Path]:
    """Runs *Package the integration for HACS* of build-release.yml for the version, in
    a checkout of a tag whose custom_components/demo/ has the manifest, and returns its
    result and the folder of the assets; tmp_path/made.zip is the folder as git archive
    zips it."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    checkout = tmp_path / "checkout"
    for name, text in {
        "hacs.json": json.dumps(HACS_JSON),
        "custom_components/demo/manifest.json": (
            f"{json.dumps(manifest, indent=2, ensure_ascii=False)}\n"
        ),
        "custom_components/demo/sensor.py": "VALUE = 1\n",
        "custom_components/demo/translations/en.json": "{}\n",
    }.items():
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        (checkout / name).write_text(text, encoding="utf-8", newline="\n")
    for arguments in (
        ["init", "--quiet"],
        ["add", "--all"],
        ["-c", "user.name=A", "-c", "user.email=a@example.com", "commit", "-qm", "v"],
        # The zip of the folder as git archive makes it, for the comparison.
        [
            "archive",
            "--format=zip",
            "--output=../made.zip",
            "HEAD:custom_components/demo",
        ],
    ):
        subprocess.run(["git", *arguments], cwd=checkout, check=True)
    assets = tmp_path / "assets"
    assets.mkdir()

    done = workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Package the integration for HACS",
        env={"VERSION": version, "ASSETS": assets.as_posix()},
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        workspace=checkout,
    )
    return done, assets


@WITH_JQ
@pytest.mark.parametrize(
    "version",
    [
        # A release, whose version release-please has written into the manifest.json.
        "1.2.3",
        # A beta of main, whose manifest.json still has the version of the last release.
        "1.3.0-beta.1",
    ],
)
def test_the_zip_for_hacs_has_the_version_of_its_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    done, assets = package_for_hacs(tmp_path, monkeypatch, version, HACS_MANIFEST)

    assert done.returncode == 0, done.stdout + done.stderr
    with (
        zipfile.ZipFile(tmp_path / "made.zip") as made,
        zipfile.ZipFile(assets / "demo.zip") as zipped,
    ):
        # The files of the folder of the integration at the root of the zip, as git
        # archive zips them, but for the version of the release in manifest.json.
        # git archive dates the files of a folder at the time it runs.
        def entries(found: zipfile.ZipFile) -> list[tuple[object, ...]]:
            return [
                (info.filename, info.compress_type, info.external_attr)
                for info in found.infolist()
            ]

        assert entries(zipped) == entries(made)
        for name in made.namelist():
            if name != "manifest.json":
                assert zipped.read(name) == made.read(name), name
        # In the order of its keys and with its letters, as the folder has it.
        stamped = HACS_MANIFEST | {"version": version}
        assert zipped.read("manifest.json").decode() == (
            f"{json.dumps(stamped, indent=2, ensure_ascii=False)}\n"
        )
    # A release zips the folder of its tag as it is; a beta, a tree of its own.
    stamps = version != HACS_MANIFEST["version"]
    assert (done.runner_temp / "index").is_file() is stamps


@WITH_JQ
def test_a_zip_for_hacs_of_another_domain_fails_before_the_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A manifest.json whose domain isn't that of its folder: Home Assistant wouldn't
    # load the integration, and a public release couldn't be fixed any more.
    done, _ = package_for_hacs(
        tmp_path, monkeypatch, "1.2.3", HACS_MANIFEST | {"domain": "other"}
    )

    assert done.returncode == 1, done.stdout + done.stderr
    assert (
        "::error::The zip for HACS has no manifest.json of demo 1.2.3 at its root.\n"
        in done.stdout
    )


# The python of the step that builds a package: its pip installs nothing, its build
# makes the wheel of the version in pyproject.toml, as a build backend writes it, and
# everything else is the Python of the tests.
BUILDS_A_WHEEL = f"""case "$*" in
  "-m pip "*) exit 0 ;;
  "-m build "*) set -- -c '
import sys, tomllib, zipfile
from packaging.version import Version
with open("pyproject.toml", "rb") as file:
    version = tomllib.load(file)["project"].get("version", "1.3.0b2")
name = "demo-" + str(Version(version))
with zipfile.ZipFile(sys.argv[1] + "/" + name + "-py3-none-any.whl", "w") as wheel:
    wheel.writestr(name + ".dist-info/METADATA", "Metadata-Version: 2.4\\nVersion: " + str(Version(version)) + "\\n")
' "${{!#}}" ;;
esac
exec "{Path(sys.executable).as_posix()}" "$@"
"""


PYPROJECT = """[build-system]
requires = ["hatchling"]

[tool.demo]
version = "9.9.9"

[project]
name = "demo"
classifiers = [
    "Typing :: Typed",
]
version = "1.2.3" # x-release-please-version

[tool.other]
version = "8.8.8"
"""


def build_a_package(
    tmp_path: Path, step_name: str, version: str, **files: str
) -> workflow_steps.StepResult:
    """Runs the step of build-release.yml that builds a package of Python or npm for
    the version, in a checkout with the files; the assets are in tmp_path/assets."""
    (tmp_path / "assets").mkdir()
    return workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        step_name,
        env={"VERSION": version, "ASSETS": (tmp_path / "assets").as_posix()},
        # The packages of the lock file, which this one doesn't have.
        stubs={"python": BUILDS_A_WHEEL, "timeout": "exit 0"},
        files={name.replace("_", "."): text for name, text in files.items()},
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("version", ["1.2.3", "1.3.0-beta.2"])
def test_a_python_package_has_the_version_of_its_release(
    tmp_path: Path, version: str
) -> None:
    # A beta comes from main, whose pyproject.toml has the version of the last release,
    # which PyPI has already.
    done = build_a_package(
        tmp_path, "Build the Python package", version, pyproject_toml=PYPROJECT
    )

    assert done.returncode == 0, done.stdout + done.stderr
    [wheel] = (tmp_path / "assets").iterdir()
    assert wheel.name.startswith(
        "demo-1.3.0b2-" if version == "1.3.0-beta.2" else "demo-1.2.3-"
    )
    text = (done.workspace / "pyproject.toml").read_text(encoding="utf-8")
    if version == "1.2.3":
        assert text == PYPROJECT
    else:
        # The version of the project alone, not that of a tool before or after it.
        assert text == PYPROJECT.replace(
            'version = "1.2.3" # x-release-please-version', f'version = "{version}"'
        )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("version", "error"),
    [
        ("1.3.0-beta.2", ""),
        (
            "1.3.0",
            "::error::The package that the build made has the version 1.3.0b2, not "
            "1.3.0, so PyPI would take it for another release.\n",
        ),
    ],
)
def test_a_python_package_that_takes_its_version_from_elsewhere_keeps_it(
    tmp_path: Path, version: str, error: str
) -> None:
    # Such as from the tag; the build checks what came of it.
    dynamic = '[project]\nname = "demo"\ndynamic = ["version"]\n'

    done = build_a_package(
        tmp_path, "Build the Python package", version, pyproject_toml=dynamic
    )

    assert done.returncode == bool(error), done.stdout + done.stderr
    assert error in done.stderr
    assert (done.workspace / "pyproject.toml").read_text(encoding="utf-8") == dynamic


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_version_that_the_build_cannot_set_stops_the_release(tmp_path: Path) -> None:
    inline = 'project = { name = "demo", version = "1.2.3" }\n# [project]\n'

    done = build_a_package(
        tmp_path, "Build the Python package", "1.3.0-beta.2", pyproject_toml=inline
    )

    assert done.returncode == 1
    assert (
        "::error::The build can't set the version of [project] in pyproject.toml to "
        "1.3.0-beta.2.\n"
    ) in done.stderr
    assert list((tmp_path / "assets").iterdir()) == []


@WITH_JQ
@pytest.mark.skipif(NPM is None, reason="needs npm")
@pytest.mark.parametrize("version", ["1.2.3", "1.3.0-beta.2"])
def test_an_npm_package_has_the_version_of_its_release(
    tmp_path: Path, version: str
) -> None:
    package = '{\n  "name": "demo",\n  "version": "1.2.3"\n}\n'

    done = build_a_package(
        tmp_path, "Pack the npm package", version, package_json=package
    )

    assert done.returncode == 0, done.stdout + done.stderr
    [packed] = (tmp_path / "assets").iterdir()
    assert packed.name == f"demo-{version}.tgz"
    text = (done.workspace / "package.json").read_text(encoding="utf-8")
    assert text == package.replace("1.2.3", version)


@WITH_JQ
def test_an_npm_package_of_another_version_stops_the_release(tmp_path: Path) -> None:
    # A script of the project may write its package.json as it packs.
    npm = (
        'if [[ "$1" == pack ]]; then\n'
        "  mkdir -p package\n"
        '  echo \'{"version": "1.2.3"}\' > package/package.json\n'
        '  tar --create --gzip --file - package > "$3/demo-1.2.3.tgz"\n'
        "fi\n"
    )
    (tmp_path / "assets").mkdir()
    done = workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Pack the npm package",
        env={"VERSION": "1.3.0", "ASSETS": (tmp_path / "assets").as_posix()},
        stubs={"npm": npm, "timeout": "exit 0"},
        files={"package.json": '{"version": "1.2.3"}'},
    )

    assert done.returncode == 1
    assert (
        "::error::The package that the build made has the version 1.2.3, not 1.3.0, "
        "so npm would take it for another release.\n"
    ) in done.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("tag", "channel"), [("v1.2.3", "latest"), ("v1.3.0-beta.2", "next")]
)
def test_npm_gives_a_beta_only_to_those_who_ask_for_it(
    tmp_path: Path, tag: str, channel: str
) -> None:
    # npm install takes the tag latest: a beta there would reach every user, and an npm
    # package can be taken back only within three days.
    name = f"demo-{tag.removeprefix('v')}.tgz"
    done = workflow_steps.run_step(
        tmp_path,
        "release.yml",
        "npm",
        "Publish the package of the release",
        answers=[exact(f"release download {tag} --repo o/r --pattern *.tgz")],
        env={"TAG": tag},
        stubs={"npm": workflow_steps.recording("npm")},
        # What the download brings.
        files={name: "a package\n"},
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stubbed == [
        f"npm publish ./{name} --provenance --access public --tag {channel}"
    ]


def test_pypi_gets_the_wheel_and_the_sources_of_the_public_release() -> None:
    # The verification compares both with PyPI, and the action uploads what is in dist/.
    job = workflow_steps.job("release.yml", "pypi")
    assert job["needs"] == ["release-please", "publish"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert script_of(job, "Download the packages of the release").strip() == (
        'gh release download "$TAG" --repo "$GITHUB_REPOSITORY" --dir dist'
        " --pattern '*.whl' --pattern '*.tar.gz'"
    )
    [upload] = steps_using(job, "pypa/gh-action-pypi-publish")
    assert "with" not in upload
    assert job["steps"][-1] == upload


def test_no_job_that_builds_a_release_takes_a_cache_of_npm() -> None:
    # A poisoned cache could change what the release attests, and setup-node restores
    # one on its own where package.json names npm as its package manager.
    for name, job in workflow_steps.workflow("build-release.yml")["jobs"].items():
        [node] = steps_using(job, "actions/setup-node")
        assert node["with"]["package-manager-cache"] is False, name
