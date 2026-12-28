"""Tests of the template: nextcloud."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import textwrap
import time
import tomllib
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest
import workflow_steps
from shared import set_up_of
from shell import BASH
from workflow_steps import (
    condition_of,
    exact,
    job_in,
    parse,
    step_in,
)

import pins
from blueprint.bot_health import (
    dispatch_inputs,
)
from test_template.rendering import (
    CURL,
    KINDS,
    NEXTCLOUD_PHP_EXTENSIONS,
    PSALM,
    ROOT,
    check_names,
    explain_step,
    explained_under_their_comments,
    for_the_job,
    job_with,
    names_of,
    run_the_steps,
    run_workflow_step,
    script_of,
    step_named,
    steps_using,
    triggers,
    values_of,
    watched_after_the_checks,
    workflows,
)


def test_psalm_reads_a_nextcloud_app_for_the_oldest_php_that_it_names(
    projects: dict[str, Path],
) -> None:
    # A fixed phpVersion in psalm.xml, which belongs to the blueprint, had Psalm find
    # json_validate of PHP 8.3 undefined in an app whose oldest PHP is 8.3. Without it,
    # Psalm takes the lowest PHP of composer.json, which belongs to the app.
    project = projects["nextcloud-app"]
    config = ElementTree.parse(project / "psalm.xml").getroot()
    assert "phpVersion" not in config.attrib
    assert not re.search(
        r"psalm .*--php-version", (project / "scripts/check.sh").read_text("utf-8")
    )
    composer = json.loads((project / "composer.json").read_text(encoding="utf-8"))
    oldest = ElementTree.parse(project / "appinfo/info.xml").find("dependencies/php")
    assert oldest is not None
    assert composer["require"]["php"] == f"^{oldest.get('min-version')}"


def test_a_nextcloud_app_packages_only_what_it_needs(
    projects: dict[str, Path],
) -> None:
    project = projects["nextcloud-app"]
    ignored = (project / ".nextcloudignore").read_text(encoding="utf-8").split("\n")
    for path in (
        ".devcontainer",
        ".githooks",
        ".lycheeignore",
        # The fragments of the changelog, which the release takes into CHANGELOG.md.
        "changelog.d",
        # The configuration of the mutation tests that a project commits, which the
        # weekly Mutation workflow reads in place of the one it writes.
        "infection.json5",
        # A demo that a project commits for people to try the app, such as a Compose file.
        "demo",
        "lychee.toml",
        "mkdocs.yml",
        # The advisories that a project accepts, once it accepts one.
        "osv-scanner.toml",
        "screenshots",
        # LICENSE carries the license text; LICENSES/ serves REUSE in the repository.
        "LICENSES",
    ):
        assert f"/{path}" in ignored, path
    # Every other file of the repository stays out of the package, also a new one.
    shipped = {"appinfo", "lib", "templates", "js", "css", "img", "l10n", "LICENSE"}
    shipped |= {"README.md", "CHANGELOG.md"}
    for entry in project.iterdir():
        assert entry.name in shipped or {entry.name, f"/{entry.name}"} & set(ignored), (
            entry.name
        )
    config = json.loads(
        (project / "release-please-config.json").read_text(encoding="utf-8")
    )["packages"]["."]
    # Lines of info.xml with the version elsewhere, such as screenshots at a tag.
    assert {"type": "generic", "path": "appinfo/info.xml"} in config["extra-files"]
    review = (project / ".github/dependency-review.yml").read_text(encoding="utf-8")
    assert "pkg:composer/netresearch/jsonmapper" in review
    assert "pkg:npm/%40cspell/dict-django" in review


def test_the_ci_builds_with_the_krankerl_of_the_release() -> None:
    # The version, its sha256 and the name of its package, which python3 pins.py
    # writes from the address in .github/pins.toml; the upgrade test of a Nextcloud
    # app reads all three from its ci.yml and builds no name itself (#994).
    found = [
        dict(
            re.findall(
                r"(KRANKERL_(?:VERSION|SHA256|ASSET)): (\S+)",
                (ROOT / ".github/workflows" / name).read_text(encoding="utf-8"),
            )
        )
        for name in ("ci-php.yml", "build-release.yml")
    ]
    assert len(found[0]) == 3
    assert found[0] == found[1]
    krankerl = pins.load_record(ROOT)["ChristophWurst/krankerl"]
    assert found[0]["KRANKERL_ASSET"] == krankerl.asset(found[0]["KRANKERL_VERSION"])


# The PHP that each major version of Nextcloud runs on, oldest and newest, as its
# lib/versioncheck.php says; its occ stops on any other one. Renovate moves
# NEXTCLOUD_VERSION, and the release signs the app with that occ, which no check runs
# before a release: a new major version gets its line here, from
# https://github.com/nextcloud/server/blob/vNN.0.0/lib/versioncheck.php.
NEXTCLOUD_PHP = {
    33: ("8.2", "8.5"),
    34: ("8.2", "8.5"),
    35: ("8.3", "8.5"),
}


# The PHP that each runner ships with its extensions and Composer, as the readme of
# its image says (https://github.com/actions/runner-images/tree/main/images/ubuntu):
# a runner that the jobs move to gets its line here.
RUNNER_PHP = {"ubuntu-24.04": "8.3"}


def test_the_release_signs_a_nextcloud_app_on_a_php_that_its_occ_runs_on() -> None:
    build = (ROOT / ".github/workflows/build-release.yml").read_text(encoding="utf-8")
    nextcloud = re.search(r"^ +NEXTCLOUD_VERSION: (\d+)\.", build, re.MULTILINE)
    assert nextcloud
    major = int(nextcloud[1])
    assert major in NEXTCLOUD_PHP, (
        f"Nextcloud {major}: add the PHP it runs on to NEXTCLOUD_PHP, from "
        f"https://github.com/nextcloud/server/blob/v{major}.0.0/lib/versioncheck.php"
    )
    job = job_with(build, "Sign the Nextcloud app")
    runner = job["runs-on"]
    assert runner in RUNNER_PHP, f"{runner}: add the PHP that it ships to RUNNER_PHP"
    php = RUNNER_PHP[runner]

    def minor(version: str) -> tuple[int, ...]:
        return tuple(int(part) for part in version.split("."))

    oldest, newest = NEXTCLOUD_PHP[major]
    assert minor(oldest) <= minor(php) <= minor(newest), (
        f"Nextcloud {major} runs on PHP {oldest} to {newest}, not on {php}, which "
        f"{runner} ships: move the job to a runner that ships a PHP that it runs on"
    )
    # The last PHP that setup-php sets up is the one that occ runs on.
    sign = names_of(job).index("Sign the Nextcloud app")
    setups = steps_using({"steps": job["steps"][:sign]}, "shivammathur/setup-php")
    assert setups[-1]["name"] == "Set up PHP for the signing of the Nextcloud app"


def test_the_release_signs_a_nextcloud_app_on_the_php_of_the_runner() -> None:
    # The job blocks every host but GitHub's. For any php-version but pre-installed,
    # setup-php updates PHP to its latest patch on an image of GitHub for Ubuntu,
    # which has no ppa:ondrej/php, even for the version that the runner ships; it
    # downloads that PHP, and Composer, from the pages of releases on github.com
    # without a token, and then from mirrors that the job blocks: in an outage of
    # those downloads, as on 8 November 2026, the build of the release would fail
    # (#800).
    build = (ROOT / ".github/workflows/build-release.yml").read_text(encoding="utf-8")
    setup = step_named(build, "Set up PHP for the signing of the Nextcloud app")
    assert setup["with"]["php-version"] == "pre-installed", (
        "only for pre-installed does setup-php download no PHP (decision 0133)"
    )
    assert setup["with"]["coverage"] == "none"
    # The Composer of the runner, which a project's krankerl.toml may run: one of
    # setup-php would come from a release on github.com, and setup-php would write
    # the token of the job, which may write the contents, into its auth.json, where
    # the steps that build the project could read it.
    assert setup["with"]["tools"] == "none"
    # A runner image with another PHP fails the build loudly, before the signing,
    # by the lib/versioncheck.php of NEXTCLOUD_VERSION.
    job = job_with(build, "Sign the Nextcloud app")
    names = names_of(job)
    check = names.index("Build the Nextcloud app")
    assert names.index(setup["name"]) < check < names.index("Sign the Nextcloud app")
    script = job["steps"][check]["run"]
    unzip = script.index('unzip -q "$RUNNER_TEMP/nextcloud.zip"')
    versioncheck = script.index(
        'if ! php "$RUNNER_TEMP/server/nextcloud/lib/versioncheck.php" > /dev/null; then'
    )
    assert unzip < versioncheck
    branch = script[versioncheck:].split("\nfi\n", 1)[0]
    assert "::error::" in branch
    assert "exit 1" in branch


# Where the blueprint and every repository made from it run curl.
SCRIPTS = (
    ".github/workflows/*.yml",
    ".github/*.sh",
    "scripts/*.sh",
    ".devcontainer/*.sh",
    ".githooks/*",
)


# What every download needs so that a passing error of GitHub or of another server,
# like the 504 of a release download that failed the checks of a Nextcloud app on
# main (Dennis-Otto/paperless-unified-search#94), fails no run: an answer with an
# error status is an error (--fail); every error, a reset connection too, brings
# another try after a pause that doubles each time (--retry, --retry-all-errors); a
# connection that hangs fails and tries again instead of holding the job until its
# time limit (--connect-timeout, --max-time); and the download goes into a file, which
# curl empties before it tries again, where in a pipe the start of a broken try would
# stay in front of the next one (--output).
DOWNLOAD = (
    "--fail",
    "--retry ",
    "--retry-all-errors",
    "--connect-timeout ",
    "--max-time ",
    "--output ",
)


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_every_download_tries_again_after_a_passing_error(
    projects: dict[str, Path], kind: str
) -> None:
    folder = ROOT if kind == "blueprint" else projects[kind]
    downloads = 0
    for pattern in SCRIPTS:
        for path in sorted(folder.glob(pattern)):
            for found in CURL.findall(path.read_text(encoding="utf-8")):
                command = re.sub(r"\\\n\s*", "", found)
                # An upload retries only where its API takes a second one without
                # harm, as the release in the App Store does.
                if "--request POST" in command:
                    continue
                # The warm-up after Harden-Runner downloads nothing: it only asks
                # whether a host answers, and asks again by itself. Not --header.
                if "--head " in command:
                    continue
                # A request for a status that is an error, such as the 404 of an
                # address that leads nowhere, tries again only after an error of the
                # server or of the network, which --retry alone does.
                if "--write-out '%{http_code}'" in command:
                    for option in DOWNLOAD:
                        assert (option in command) is (
                            option not in ("--fail", "--retry-all-errors")
                        ), f"{path.name}: curl {command}"
                    continue
                downloads += 1
                for option in DOWNLOAD:
                    assert option in command, f"{path.name}: curl {command}"
    # The check of the published website, in every repository.
    assert downloads > 0


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_no_download_of_a_release_on_github_goes_without_a_token(
    projects: dict[str, Path], kind: str
) -> None:
    # GitHub's downloads without a token, from the page of a release, timed out for
    # hours on 8 November 2026 and failed the checks of every repository, while the
    # API kept working (decision 0133): an asset of a release comes through the API,
    # with gh and the token of the job, and no action downloads one without it, as the
    # one of lychee did.
    folder = ROOT if kind == "blueprint" else projects[kind]
    page = re.compile(
        r"https://github\.com/[^/\s]+/[^/\s]+/releases/(?:download|latest)/"
    )
    downloads = 0
    for pattern in SCRIPTS:
        for path in sorted(folder.glob(pattern)):
            text = path.read_text(encoding="utf-8")
            for found in CURL.findall(text):
                assert not page.search(found), f"{path.name}: curl {found}"
            assert not re.search(r"^[^#\n]*\bwget\b", text, re.M), path.name
            assert "lycheeverse/lychee-action" not in text, path.name
            downloads += len(re.findall(r"\bgh release download\b", text))
    # lychee, gitleaks and CodeQL in every repository.
    for name in ("download.sh", "lychee.sh", "gitleaks.sh"):
        assert (folder / ".github" / name).read_text(encoding="utf-8") == (
            ROOT / ".github" / name
        ).read_text(encoding="utf-8")
    assert downloads > 0


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_secret_scan_runs_gitleaks_of_its_release_through_the_api(
    projects: dict[str, Path], kind: str
) -> None:
    # gitleaks/gitleaks-action downloaded gitleaks from the page of its release without
    # a token, unchecked and at the version that the action pins, and asks a repository
    # of an organization for a license (decision 0139). The secret scan runs the
    # gitleaks of .github/gitleaks.sh instead, which Renovate moves with its sha256.
    folder = ROOT if kind == "blueprint" else projects[kind]
    workflows = folder / ".github/workflows"
    for path in sorted(workflows.glob("*.yml")):
        assert "gitleaks/gitleaks-action" not in path.read_text("utf-8"), path.name
    assert "gitleaks/gitleaks-action" not in (
        folder / ".github/repository.toml"
    ).read_text(encoding="utf-8")
    workflow = (workflows / "quick-checks.yml").read_text(encoding="utf-8")
    assert parse(workflow)["permissions"] == {"contents": "read"}
    job = job_in(workflow, "gitleaks")
    assert job["name"] == "gitleaks"
    # The whole history, without the token in the folder of the repository.
    checkout = job["steps"][1]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}
    names = names_of(job)
    scan = step_in(job, "Scan tracked history for exposed secrets")
    assert names.index(scan["name"]) == 2
    assert "uses" not in scan
    # The token only downloads gitleaks, which scans the commits of a pull request,
    # or without one every commit.
    assert scan["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "BASE_SHA": "${{ github.event.pull_request.base.sha }}",
        "HEAD_SHA": "${{ github.event.pull_request.head.sha }}",
    }
    assert scan["run"] == (
        'if [[ -n "$BASE_SHA" ]]; then\n'
        '  bash .github/gitleaks.sh "$BASE_SHA" "$HEAD_SHA"\n'
        "else\n"
        "  bash .github/gitleaks.sh\n"
        "fi\n"
    )
    assert names[3:] == ["Explain the failure"]


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_secret_scan_and_the_dependency_review_share_one_workflow(
    projects: dict[str, Path], kind: str
) -> None:
    # Two workflows of one job each started two runs, and two runs of After the checks,
    # for every push to a pull request (decision 0178). One workflow, Quick checks,
    # runs both jobs under the names that the rulesets require.
    folder = ROOT if kind == "blueprint" else projects[kind]
    flows = workflows(folder)
    assert "secret-scan.yml" not in flows
    assert "dependency-review.yml" not in flows
    workflow = flows["quick-checks.yml"]
    found = parse(workflow)
    assert found["name"] == "Quick checks"
    assert found["permissions"] == {"contents": "read"}
    assert check_names(workflow) == {"gitleaks", "dependency-review"}
    required = tomllib.loads(
        (folder / ".github/repository.toml").read_text(encoding="utf-8")
    )["branch"]["required_checks"]
    assert {"gitleaks", "dependency-review"} <= set(required)
    # A run for each commit of a pull request, which no run for another commit cancels,
    # unlike the runs of Lint, which share a group for each pull request.
    group = found["concurrency"]["group"]
    assert group.startswith("quick-checks-${{ github.event.pull_request.number")
    assert group.endswith("-${{ github.event.pull_request.head.sha }}")
    assert "head.sha" not in parse(flows["lint.yml"])["concurrency"]["group"]
    # Each pull request, the weekly scan of the whole history in the slot of the
    # project, and a start by hand, whose inputs Bot health leaves out when it starts a
    # schedule that GitHub missed.
    events = triggers(workflow)
    assert set(events) == {"pull_request", "schedule", "workflow_dispatch"}
    assert re.fullmatch(r'    - cron: "\d+ 4 \* \* \d"', events["schedule"][0])
    inputs = found["on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"base_ref", "head_ref"}
    assert all(value["required"] is False for value in inputs.values())
    assert dispatch_inputs(workflow) == {}
    # gitleaks runs on every event; dependency-review only where it has two commits
    # to compare: a pull request, or a start by hand with both.
    assert "if" not in job_in(found, "gitleaks")
    assert condition_of(job_in(found, "dependency-review")) == (
        "github.event_name == 'pull_request' || (github.event_name == "
        "'workflow_dispatch' && inputs.base_ref != '' && inputs.head_ref != '')"
    )
    # The bots after the checks follow the workflow by its new name, and only by it.
    after = flows["after-checks.yml"]
    assert "Quick checks" in watched_after_the_checks(after)
    assert "Secret scan" not in after
    assert "Dependency review" not in after
    # The list of the files of the blueprint names it, so a pull request that changes
    # it hears so, and an update removes the two files before it.
    if kind != "blueprint":
        owned = (folder / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
        lines = owned.splitlines()
        assert ".github/workflows/quick-checks.yml" in lines
        assert ".github/workflows/secret-scan.yml" not in lines
        assert ".github/workflows/dependency-review.yml" not in lines
    answers = (folder / ".bestpractices.json").read_text(encoding="utf-8")
    assert "secret-scan.yml" not in answers
    assert "/.github/workflows/quick-checks.yml" in answers
    # The rules of the dependency review point at the job that reads them.
    rules = (folder / ".github/dependency-review.yml").read_text(encoding="utf-8")
    assert "workflows/dependency-review.yml" not in rules
    assert ".github/workflows/quick-checks.yml" in rules


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_weekly_sbom_takes_syft_through_the_api_as_the_release_does(
    projects: dict[str, Path], kind: str
) -> None:
    # anchore/sbom-action ran the installer of syft from raw.githubusercontent.com,
    # which downloads syft from the page of its release without a token, as no step
    # may since GitHub's outage of 8 November 2026 (decision 0133). The weekly SBOM
    # takes the syft of the SBOMs of a release instead, through the API with the
    # token of the job and checked by the same sha256, which Renovate moves with it.
    folder = ROOT if kind == "blueprint" else projects[kind]
    workflows = folder / ".github/workflows"
    for path in sorted(workflows.glob("*.yml")):
        assert "anchore/sbom-action" not in path.read_text(encoding="utf-8"), path.name
    # It leaves the allowed actions, as the action of lychee did.
    settings = (folder / ".github/repository.toml").read_text(encoding="utf-8")
    assert "anchore/sbom-action" not in settings
    workflow = (workflows / "sbom.yml").read_text(encoding="utf-8")
    job = job_with(workflow, "Download syft")
    release = job_with(
        (workflows / "build-release.yml").read_text(encoding="utf-8"),
        "Download the tools of the build",
    )
    pins = ("SBOM_SYFT_VERSION", "SBOM_SYFT_SHA256")
    assert {name: job["env"][name] for name in pins} == {
        name: release["env"][name] for name in pins
    }
    # After the checkout, whose .github/download.sh it runs, and before syft. Only
    # the download has the token; syft reads the files of the repository without it.
    names = names_of(job)
    checkout = next(
        i for i, name in enumerate(names) if name.startswith("actions/checkout@")
    )
    assert (
        checkout < names.index("Download syft") < names.index("Generate the SPDX SBOM")
    )
    assert [
        name
        for name, step in zip(names, job["steps"], strict=True)
        if "GH_TOKEN" in (step.get("env") or {})
    ] == ["Download syft"]
    assert step_named(job, "Download syft")["env"] == {
        "GH_TOKEN": "${{ github.token }}"
    }
    assert "github.token" not in values_of(step_named(job, "Generate the SPDX SBOM"))
    assert "timeout-minutes" in step_named(job, "Download syft")


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_weekly_sbom_describes_the_repository_at_its_commit(
    tmp_path: Path,
) -> None:
    workflow = (ROOT / ".github/workflows/sbom.yml").read_text(encoding="utf-8")
    job = job_with(workflow, "Download syft")
    version = job["env"]["SBOM_SYFT_VERSION"]
    # The stand-in of .github/download.sh writes the archive of the release into the
    # file that it names, with a stand-in of syft that writes the SBOM it's asked for.
    syft = (
        b"#!/usr/bin/env bash\n"
        b'echo "syft $* ($SYFT_SOURCE_NAME $SYFT_SOURCE_VERSION'
        b' $SYFT_CHECK_FOR_APP_UPDATE)" >> "$CALLS"\n'
        b'for argument; do [[ "$argument" != spdx-json=* ]] ||'
        b' echo "{}" > "${argument#spdx-json=}"; done\n'
    )
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        for name, content in (("README.md", b"syft\n"), ("syft", syft)):
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = 0o755
            tar.addfile(member, io.BytesIO(content))
    (tmp_path / "syft.tar.gz").write_bytes(archive.getvalue())
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/download.sh").write_text(
        'echo "download.sh $*" >> "$CALLS"\n'
        'mkdir -p "$(dirname "$4")"\n'
        'cp syft.tar.gz "$4"\n',
        encoding="utf-8",
        newline="\n",
    )
    sha256 = "0" * 64
    # A folder of its own, without a colon, which GNU tar would take for a host.
    variables = {"RUNNER_TEMP": "temp", "SBOM_SYFT_VERSION": version}
    (tmp_path / "download").mkdir()

    download, calls = run_workflow_step(
        tmp_path / "download",
        script_of(job, "Download syft"),
        tmp_path,
        {},
        SBOM_SYFT_SHA256=sha256,
        **variables,
    )

    assert download.returncode == 0, download.stdout + download.stderr
    assert calls == [
        f"download.sh anchore/syft v{version} syft_{version}_linux_amd64.tar.gz"
        f" temp/syft.tar.gz {sha256}"
    ]
    # Only syft comes out of the archive.
    assert sorted(path.name for path in (tmp_path / "temp/syft").iterdir()) == ["syft"]

    step = step_named(job, "Generate the SPDX SBOM")
    assert step["env"] == {
        "SYFT_SOURCE_NAME": "${{ github.event.repository.name }}",
        "SYFT_SOURCE_VERSION": "${{ github.sha }}",
        "SYFT_CHECK_FOR_APP_UPDATE": "false",
    }
    (tmp_path / "describe").mkdir()
    describe, calls = run_workflow_step(
        tmp_path / "describe",
        step["run"],
        tmp_path,
        {},
        SYFT_SOURCE_NAME="demo",
        SYFT_SOURCE_VERSION="abc123",
        SYFT_CHECK_FOR_APP_UPDATE="false",
        **variables,
    )

    assert describe.returncode == 0, describe.stdout + describe.stderr
    # The folder of the repository, by its name and commit, as SPDX.
    assert calls == [
        "syft scan dir:. --quiet --output spdx-json=temp/demo.spdx.json"
        " (demo abc123 false)"
    ]
    assert (tmp_path / "temp/demo.spdx.json").read_text(encoding="utf-8") == "{}\n"
    # The artifact of the run is that file, and a run without it fails.
    upload = step_named(job, "Keep the SBOM as an artifact of the run")
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"] == {
        "name": "${{ github.event.repository.name }}.spdx.json",
        "path": "${{ runner.temp }}/${{ github.event.repository.name }}.spdx.json",
        "if-no-files-found": "error",
    }


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("cache", ["empty", "krankerl", "changed"])
def test_the_ci_of_a_nextcloud_app_takes_krankerl_from_its_cache(
    tmp_path: Path, cache: str
) -> None:
    workflow = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    pin = dict(re.findall(r"(KRANKERL_(?:VERSION|ASSET)): (\S+)", workflow))
    version, asset = pin["KRANKERL_VERSION"], pin["KRANKERL_ASSET"]
    # Restored before the install, under a key that changes with krankerl; GitHub
    # saves it only after a run that passed, which checked it.
    names = names_of(job_with(workflow, "Restore krankerl from the cache"))
    assert names.index("Restore krankerl from the cache") < names.index(
        "Install krankerl, which builds the package of the app"
    )
    restore = step_named(workflow, "Restore krankerl from the cache")
    assert restore["uses"].startswith("actions/cache@")
    assert restore["with"]["path"] == "${{ runner.temp }}/krankerl"
    assert restore["with"]["key"] == (
        "krankerl-${{ env.KRANKERL_VERSION }}-${{ env.KRANKERL_SHA256 }}"
    )
    package = b"the package of krankerl\n"
    temp = tmp_path / "temp"
    deb = temp / f"krankerl/{asset}"
    if cache != "empty":
        deb.parent.mkdir(parents=True)
        deb.write_bytes(package if cache == "krankerl" else b"a changed package\n")
    step = step_named(workflow, "Install krankerl, which builds the package of the app")
    # .github/download.sh, through the API with the token of the job, which survives
    # an outage of GitHub's downloads without a token; its stand-in writes the package
    # into its folder, as the script makes it.
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}"}
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/download.sh").write_text(
        'echo "download.sh $*" >> "$CALLS"\n'
        'mkdir -p "$(dirname "$4")"\n'
        'echo "the package of krankerl" > "$4"\n',
        encoding="utf-8",
        newline="\n",
    )
    sha256 = hashlib.sha256(package).hexdigest()

    result, calls = run_workflow_step(
        tmp_path,
        step["run"],
        tmp_path,
        {"sudo": ""},
        RUNNER_TEMP=temp.as_posix(),
        KRANKERL_VERSION=version,
        KRANKERL_SHA256=sha256,
        KRANKERL_ASSET=asset,
    )

    downloads = [call for call in calls if call.startswith("download.sh ")]
    installs = [call for call in calls if call.startswith("sudo ")]
    if cache == "changed":
        # The checksum is checked for a package of the cache too.
        assert result.returncode != 0
        assert downloads == []
        assert installs == []
        return
    assert result.returncode == 0, result.stdout + result.stderr
    assert downloads == (
        [
            f"download.sh ChristophWurst/krankerl v{version}"
            f" {asset} {deb.as_posix()} {sha256}"
        ]
        if cache == "empty"
        else []
    )
    assert installs == [f"sudo dpkg --install {deb.as_posix()}"]


def test_a_nextcloud_app_follows_untrusted_input(projects: dict[str, Path]) -> None:
    project = projects["nextcloud-app"]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    # Psalm sees no input in a Nextcloud app on its own, which passes the parameters of
    # a request to a controller as arguments, and none of the sinks of Nextcloud: the
    # plugin of the blueprint teaches it both, for the app and for its canary.
    plugin = ".github/psalm/NextcloudTaintPlugin.php"
    assert (project / plugin).is_file()
    for config in ("psalm.xml", ".github/psalm/canary.xml"):
        root = ElementTree.parse(project / config).getroot()
        plugins = root.find("psalm:plugins", PSALM)
        assert plugins is not None, config
        assert [entry.get("filename") for entry in plugins] == [plugin], config
    # The canary proves that the analysis still sees, before it checks the app, whose
    # paths the CI shows in code scanning.
    steps = re.findall(r'^step "(Psalm[^"]*)"$', check, re.M)
    assert steps == ["Psalm", "Psalm taint canary", "Psalm taint analysis"]
    assert (
        "\n  env -u GITHUB_WORKFLOW vendor/bin/psalm --taint-analysis --threads=1"
        " --no-cache --report=build/psalm-taint.sarif\n" in check
    )
    # Only a Nextcloud app has PHP.
    for kind in KINDS:
        if kind != "nextcloud-app":
            assert not (projects[kind] / ".github/psalm").exists(), kind


def test_the_canary_has_a_path_to_each_kind_of_sink(projects: dict[str, Path]) -> None:
    psalm = projects["nextcloud-app"] / ".github/psalm"
    plugin = (psalm / "NextcloudTaintPlugin.php").read_text(encoding="utf-8")
    canary = (psalm / "canary/CanaryController.php").read_text(encoding="utf-8")
    expected = re.findall(r"// expect: (\w+)$", canary, re.M)
    # Each kind of sink that the plugin adds, and the queries, which nextcloud/ocp
    # marks itself, for a parameter of a controller, which only the plugin makes input.
    issues = {"FILE": "TaintedFile", "SSRF": "TaintedSSRF", "HEADER": "TaintedHeader"}
    kinds = set(re.findall(r"TaintKind::INPUT_(\w+)", plugin))
    assert kinds == set(issues)
    assert set(expected) == {*issues.values(), "TaintedSql"}
    # A sink of an interface, of the interface that it extends, of the storage below a
    # folder, at its first parameter and at another, of the data of the app, and of a
    # constructor.
    for call in (
        "$this->folder->newFile($name); // expect: TaintedFile",
        "$this->file->move('/user/files/' . $target); // expect: TaintedFile",
        "$storage = $this->folder->getStorage();",
        "$storage->file_put_contents($this->folder->getInternalPath() . '/' . $name,"
        " ''); // expect: TaintedFile",
        "$storage->rename($this->folder->getInternalPath() . '/.part', $name);"
        " // expect: TaintedFile",
        "$this->appData->getFile($name); // expect: TaintedFile",
        "return new RedirectResponse($url); // expect: TaintedHeader",
    ):
        assert call in canary, call
    # Nextcloud routes to a public static method too, so its parameters are input.
    assert "\tpublic static function back(string $url): RedirectResponse {\n" in canary
    assert "isStatic" not in plugin
    # The sources that the plugin adds by their methods: the term of a search and the
    # answer of another server.
    assert "$this->folder->get($query->getTerm()); // expect: TaintedFile" in canary
    assert "->getBody();" in canary
    for source in ("'getTerm'", "'getBody'"):
        assert source in plugin, source
    # What the canary must not find: input that a function of the app escapes, and the
    # parameters of a class that is no controller.
    assert "@psalm-taint-escape file" in canary
    assert "$this->folder->newFile(self::fileName($name));\n" in canary
    assert "final class CanaryService {" in canary
    # A name that nextcloud/ocp no longer has stops the analysis, instead of leaving it
    # blind to that sink.
    assert "throw self::changed(" in plugin


def test_the_taint_plugin_sees_the_paths_of_a_storage(
    projects: dict[str, Path],
) -> None:
    plugin = (
        projects["nextcloud-app"] / ".github/psalm/NextcloudTaintPlugin.php"
    ).read_text(encoding="utf-8")

    def sinks(interface: str) -> dict[str, list[str]]:
        start = plugin.index(f"\t\t'OCP\\Files\\Storage\\{interface}' => [\n")
        block = plugin[start : plugin.index("\n\t\t],\n", start)]
        # The name of each method, then its parameters, on its line or below it.
        entries = re.split(r"^\t\t\t'(\w+)' => ", block, flags=re.M)[1:]
        return {
            method: re.findall(r"'(\w+)' => \[TaintKind::INPUT_FILE\]", parameters)
            for method, parameters in zip(entries[::2], entries[1::2], strict=True)
        }

    # Node::getStorage() leads past the folder: a path from a request that reaches the
    # storage unchecked climbs to every file of it, by each method that reads, writes,
    # lists, moves or removes what is at a path, or tells whether it is there, at each
    # parameter that is a path, as nextcloud/ocp names them.
    one = ["path"]
    two = ["source", "target"]
    internal = ["sourceInternalPath", "targetInternalPath"]
    assert sinks("IStorage") == {
        "mkdir": one,
        "rmdir": one,
        "opendir": one,
        "file_exists": one,
        "file_get_contents": one,
        "file_put_contents": one,
        "unlink": one,
        "rename": two,
        "copy": two,
        "fopen": one,
        "touch": one,
        "getLocalFile": one,
        "copyFromStorage": internal,
        "moveFromStorage": internal,
    }
    # The storage that takes a stream declares its write of its own.
    assert sinks("IWriteStreamStorage") == {"writeStream": one}


PHP = shutil.which("php")


@pytest.mark.skipif(PHP is None, reason="the comparison of the canary runs in PHP")
@pytest.mark.parametrize(
    "change", ["none", "missed", "unexpected", "type", "no report"]
)
def test_the_canary_fails_unless_the_analysis_finds_its_paths_and_no_other(
    projects: dict[str, Path], tmp_path: Path, change: str
) -> None:
    assert PHP
    shutil.copytree(projects["nextcloud-app"] / ".github/psalm", tmp_path / "psalm")
    canary = tmp_path / "psalm/canary/CanaryController.php"
    lines = canary.read_text(encoding="utf-8").splitlines()
    expected = [
        (number, found[1])
        for number, line in enumerate(lines, 1)
        if (found := re.search(r"// expect: (\w+)$", line))
    ]
    # As Psalm reports each path: its kind, the file and the line where it arrives.
    issues = [
        {"type": issue, "file_path": canary.as_posix(), "line_from": number}
        for number, issue in expected
    ]
    escaped = lines.index("\t\t$this->folder->newFile(self::fileName($name));") + 1
    if change == "missed":
        issues.pop(0)
    elif change == "unexpected":
        issues.append(
            {
                "type": "TaintedFile",
                "file_path": canary.as_posix(),
                "line_from": escaped,
            }
        )
    elif change == "type":
        # Psalm 7 checks the types in the same run: an issue of a type is no path.
        issues.append(
            {"type": "UnusedClass", "file_path": canary.as_posix(), "line_from": 30}
        )
    if change != "no report":
        (tmp_path / "psalm-canary.json").write_text(
            json.dumps(issues), encoding="utf-8"
        )

    result = subprocess.run(
        [PHP, "psalm/check-canary.php", "psalm-canary.json"],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    if change in ("none", "type"):
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout == (
            f"The taint analysis finds each of the {len(expected)} paths of the canary,"
            " and no other.\n"
        )
        return
    assert result.returncode == 1
    number, issue = expected[0]
    message = {
        "missed": "The taint analysis missed the path that the canary expects at"
        f" CanaryController.php:{number} {issue}.\n",
        "unexpected": "The taint analysis found a path at"
        f" CanaryController.php:{escaped} TaintedFile, which the canary doesn't"
        " expect.\n",
        "no report": "Psalm wrote no report of the canary to psalm-canary.json; its"
        " output above says why.\n",
    }[change]
    assert message in result.stdout + result.stderr


# Just enough of the API of Psalm, as each major version has it, for the plugin to run
# without Composer: the kinds of taint, the storages that the plugin changes and the
# call that adds a source, by the names and the order of its parameters. Psalm 7 adds
# the location of a source to its id, so a path leads from it into the parameter.
PSALM_API = {
    "6": r"""
namespace Psalm\Type {
	final class TaintKind {
		public const INPUT_SQL = 'sql';
		public const INPUT_SSRF = 'ssrf';
		public const INPUT_FILE = 'file';
		public const INPUT_HEADER = 'header';
	}
	final class TaintKindGroup {
		public const ALL_INPUT = ['html', 'sql', 'ssrf', 'file', 'header'];
	}
}
namespace Psalm\Storage {
	class FunctionLikeParameter {
		public ?array $sinks = null;
		public function __construct(public string $name) {}
	}
	class MethodStorage {
		public array $params = [];
		public ?string $cased_name = null;
		public array $taint_source_types = [];
	}
}
namespace Psalm {
	trait AddsTaintSources {
		public function addTaintSource(
			Type\Union $expr_type,
			string $taint_id,
			array $taints = Type\TaintKindGroup::ALL_INPUT,
			?CodeLocation $code_location = null,
		): Type\Union {
			$this->sources[] = [$taint_id, $taints, $code_location !== null];
			return $expr_type;
		}
	}
}
""",
    "7": r"""
namespace Psalm\Type {
	final class TaintKind {
		public const INPUT_SQL = (1 << 5);
		public const INPUT_SSRF = (1 << 9);
		public const INPUT_FILE = (1 << 10);
		public const INPUT_HEADER = (1 << 12);
		public const ALL_INPUT = (1 << 20) - 1;
	}
}
namespace Psalm\Storage {
	class FunctionLikeParameter {
		public int $sinks = 0;
		public function __construct(public string $name) {}
	}
	class MethodStorage {
		public array $params = [];
		public ?string $cased_name = null;
		public int $taint_source_types = 0;
	}
}
namespace Psalm {
	trait AddsTaintSources {
		public function addTaintSource(
			Type\Union $expr_type,
			string $taint_id,
			CodeLocation $code_location,
			?int $taints = null,
		): Type\Union {
			$this->sources[] = [$taint_id, $taints, true];
			$source = (object)['id' => "$taint_id specialized"];
			$expr_type->parent_nodes = [$source->id => $source];
			return $expr_type;
		}
		public function getTaintArgumentNode(
			object $source,
			string $function,
			int $offset,
			?CodeLocation $call_location = null,
		): ?object {
			return (object)['id' => strtolower($function) . '#' . ($offset + 1)];
		}
		public function addTaintPath(object $source, object $from, object $to): void {
			$this->paths[] = [$from->id, $to->id];
		}
	}
}
""",
}


# What both versions have alike, and what the plugin does with it: every method of
# nextcloud/ocp that it names, one parameter with a sink of SQL already, and a public
# method with two parameters of a controller and of a service.
PSALM_RUN = r"""<?php
declare(strict_types=1);
/* API */
namespace PhpParser\Node\Stmt {
	class ClassMethod {
		public function __construct(public array $params) {}
		public function isPublic(): bool { return true; }
		public function isMagic(): bool { return false; }
	}
}
namespace Psalm\Type {
	class Union {
		public array $parent_nodes = [];
	}
}
namespace Psalm {
	class Type {
		public static function getString(): Type\Union { return new Type\Union(); }
	}
	class CodeLocation {
		public function __construct(public object $file_source, public object $stmt) {}
	}
	class Codebase {
		use AddsTaintSources;
		public array $sources = [];
		public array $paths = [];
		public object $taint_flow_graph;
		public function __construct(public object $classlike_storage_provider) {
			$this->taint_flow_graph = new \stdClass();
		}
		public function classExtendsOrImplements(string $class, string $parent): bool {
			return $class === 'OCA\App\Controller\PageController' && $parent === 'OCP\AppFramework\Controller';
		}
	}
}
namespace Psalm\Plugin\EventHandler\Event {
	use Psalm\Codebase;
	use Psalm\Storage\MethodStorage;
	class AfterCodebasePopulatedEvent {
		public function __construct(private Codebase $codebase) {}
		public function getCodebase(): Codebase { return $this->codebase; }
	}
	class AfterFunctionLikeAnalysisEvent {
		public function __construct(
			private Codebase $codebase,
			private object $source,
			private object $stmt,
			private MethodStorage $storage,
		) {}
		public function getCodebase(): Codebase { return $this->codebase; }
		public function getStatementsSource(): object { return $this->source; }
		public function getStmt(): object { return $this->stmt; }
		public function getFunctionlikeStorage(): MethodStorage { return $this->storage; }
	}
}
namespace Psalm\Plugin\EventHandler {
	interface AfterCodebasePopulatedInterface {
		public static function afterCodebasePopulated(Event\AfterCodebasePopulatedEvent $event);
	}
	interface AfterFunctionLikeAnalysisInterface {
		public static function afterStatementAnalysis(Event\AfterFunctionLikeAnalysisEvent $event): ?bool;
	}
}
namespace {
	use PhpParser\Node\Stmt\ClassMethod;
	use Psalm\Codebase;
	use Psalm\Plugin\EventHandler\Event\AfterCodebasePopulatedEvent;
	use Psalm\Plugin\EventHandler\Event\AfterFunctionLikeAnalysisEvent;
	use Psalm\Storage\FunctionLikeParameter;
	use Psalm\Storage\MethodStorage;
	use Psalm\Type\TaintKind;

	require $argv[1];

	$classes = [];
	foreach (NextcloudTaintPlugin::SOURCES as $class => $methods) {
		foreach ($methods as $method) {
			$classes[$class][strtolower($method)] = new MethodStorage();
		}
	}
	foreach (NextcloudTaintPlugin::SINKS as $class => $methods) {
		foreach ($methods as $method => $parameters) {
			$storage = $classes[$class][strtolower($method)] ??= new MethodStorage();
			foreach (array_keys($parameters) as $name) {
				$storage->params[] = new FunctionLikeParameter($name);
			}
		}
	}
	$classes['OCP\Files\Folder']['get']->params[0]->sinks = is_int(TaintKind::INPUT_SQL)
		? TaintKind::INPUT_SQL
		: [TaintKind::INPUT_SQL];
	// The classes of the app, each with the classes that it extends, as Psalm has them
	// after it populated the codebase: lowercase, with their names.
	$app = [];
	foreach ([
		'OCA\App\Controller\PageController' => ['OCP\AppFramework\Controller'],
		'OCA\App\Controller\ApiController' => ['OCP\AppFramework\OCSController', 'OCP\AppFramework\Controller'],
		'OCA\App\Service\PageService' => [],
		'OCA\App\Service\ControllerFactory' => ['OCA\App\Service\Factory'],
	] as $class => $parents) {
		$app[strtolower($class)] = (object)[
			'parent_classes' => array_combine(array_map('strtolower', $parents), $parents),
			'public_api' => false,
		];
	}
	$provider = new class($classes, $app) {
		private static array $all = [];
		public function __construct(private array $classes, array $app) { self::$all = $app; }
		public function has(string $class): bool { return isset($this->classes[$class]); }
		public function get(string $class): object { return (object)['methods' => $this->classes[$class]]; }
		public static function getAll(): array { return self::$all; }
	};
	$codebase = new Codebase($provider);
	NextcloudTaintPlugin::afterCodebasePopulated(new AfterCodebasePopulatedEvent($codebase));
	foreach (['OCA\App\Controller\PageController', 'OCA\App\Service\PageService'] as $class) {
		$storage = new MethodStorage();
		$storage->cased_name = 'show';
		NextcloudTaintPlugin::afterStatementAnalysis(new AfterFunctionLikeAnalysisEvent(
			$codebase,
			new class($class) {
				public function __construct(private string $class) {}
				public function getFQCLN(): string { return $this->class; }
			},
			new ClassMethod([new \stdClass(), new \stdClass()]),
			$storage,
		));
	}

	$found = [
		'sources' => [],
		'sinks' => [],
		'controller' => $codebase->sources,
		'paths' => $codebase->paths,
		'public api' => array_map(static fn (object $storage): bool => $storage->public_api, $app),
	];
	foreach ($classes as $class => $methods) {
		foreach ($methods as $method => $storage) {
			if ($storage->params === []) {
				$found['sources']["$class::$method"] = $storage->taint_source_types;
			}
			foreach ($storage->params as $parameter) {
				$found['sinks']["$class::$method \$$parameter->name"] = $parameter->sinks;
			}
		}
	}
	echo json_encode($found, JSON_THROW_ON_ERROR);
}
"""


@pytest.mark.skipif(PHP is None, reason="the plugin runs in PHP")
@pytest.mark.parametrize("psalm", ["6", "7"])
def test_the_taint_plugin_works_with_psalm_6_and_7(
    projects: dict[str, Path], tmp_path: Path, psalm: str
) -> None:
    assert PHP
    # Psalm 6 holds the kinds of taint as a list of their names, with every kind of
    # input in TaintKindGroup; Psalm 7 as the bits of an integer, with every kind of
    # input in TaintKind, and has no TaintKindGroup any more. The composer.json of an
    # app is its own, so the plugin of the blueprint meets both.
    plugin = projects["nextcloud-app"] / ".github/psalm/NextcloudTaintPlugin.php"
    script = tmp_path / "run.php"
    script.write_text(
        PSALM_RUN.replace("/* API */", PSALM_API[psalm]),
        encoding="utf-8",
        newline="\n",
    )

    result = subprocess.run(
        [PHP, str(script), str(plugin)],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    found = json.loads(result.stdout)
    kinds: dict[str, Any]
    if psalm == "6":
        kinds = {"file": ["file"], "ssrf": ["ssrf"], "header": ["header"]}
        kinds["sql and file"] = ["sql", "file"]
        everything: Any = ["html", "sql", "ssrf", "file", "header"]
    else:
        kinds = {"file": 1 << 10, "ssrf": 1 << 9, "header": 1 << 12}
        kinds["sql and file"] = 1 << 5 | 1 << 10
        everything = (1 << 20) - 1
    # The term of a search and the answers of other servers are every kind of input.
    assert found["sources"] == {
        "OCP\\Search\\ISearchQuery::getterm": everything,
        "OCP\\Search\\IFilter::get": everything,
        "OCP\\Http\\Client\\IResponse::getbody": everything,
        "OCP\\Http\\Client\\IResponse::getheader": everything,
        "OCP\\Http\\Client\\IResponse::getheaders": everything,
    }
    # A sink takes its kinds besides those that it has already.
    sinks = found["sinks"]
    assert sinks.pop("OCP\\Files\\Folder::get $path") == kinds["sql and file"]
    redirect = "OCP\\AppFramework\\Http\\RedirectResponse::__construct $redirectURL"
    assert sinks.pop(redirect) == kinds["header"]
    assert len(sinks) > 20
    for name, sink in sinks.items():
        kind = "ssrf" if name.startswith("OCP\\Http\\Client\\IClient::") else "file"
        assert sink == kinds[kind], name
    # Each parameter of a public method of a controller is every kind of input, at
    # its place in the code, and a parameter of a class that is no controller is none.
    parameters = [f"oca\\app\\controller\\pagecontroller::show#{n}" for n in (1, 2)]
    assert found["controller"] == [[node, everything, True] for node in parameters]
    # Psalm 6 knows the source by the id of the node of the parameter, Psalm 7 by a
    # path from the source into that node.
    assert found["paths"] == (
        [] if psalm == "6" else [[f"{node} specialized", node] for node in parameters]
    )
    # Every controller is public API, as with @psalm-api, also one that extends a
    # controller of Nextcloud's own, so that Psalm 7 searches for unused code from it;
    # a class that is no controller isn't, whatever its name.
    assert found["public api"] == {
        "oca\\app\\controller\\pagecontroller": True,
        "oca\\app\\controller\\apicontroller": True,
        "oca\\app\\service\\pageservice": False,
        "oca\\app\\service\\controllerfactory": False,
    }


# A Psalm for the step of the Variants that proves the controllers to be entry points:
# it reads the controller and the service that the step writes, in the namespace of the
# app, and reports as Psalm 7 does with its plugin, as Psalm 7 did without it, or
# nothing, as when it crashes.
ENTRY_POINT_PSALM = r"""#!/usr/bin/env bash
controller=lib/Controller/EntryPointController.php
service=lib/Service/EntryPointService.php
grep -qxF 'namespace OCA\App\Controller;' "$controller" || exit 3
grep -qxF 'use OCA\App\Service\EntryPointService;' "$controller" || exit 3
grep -qF 'return new DataResponse($this->service->greet($name));' "$controller" || exit 3
grep -qxF 'namespace OCA\App\Service;' "$service" || exit 3
greet="$(grep -n 'function greet' "$service" | cut -d: -f1)"
unused="$(grep -n 'function unused' "$service" | cut -d: -f1)"
finding() {
  printf '{"type": "PossiblyUnusedMethod", "file_name": "%s", "line_from": %s}' "$service" "$1"
}
case "$FINDS" in
  unused) echo "[$(finding "$unused")]" ;;
  both) echo "[$(finding "$greet"), $(finding "$unused")]" ;;
  *) echo "Psalm crashed" >&2; exit 1 ;;
esac
exit 2
"""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("finds", ["unused", "both", "nothing"])
def test_the_variants_prove_that_psalm_takes_each_controller_as_an_entry_point(
    tmp_path: Path, finds: str
) -> None:
    name = "Take each controller of the app as an entry point of Psalm"
    variant = workflow_steps.step("variants.yml", "variant", name)
    # Each new Nextcloud app and each that the update brings, with its own tools.
    assert condition_of(variant) == (
        "matrix.start != 'adopted' && matrix.kind == 'nextcloud-app'"
    )
    workspace = tmp_path / "workspace"
    project = workspace / "variant"
    (project / "appinfo").mkdir(parents=True)
    (project / "appinfo/info.xml").write_text(
        "<?xml version='1.0'?>\n<info><id>app</id><namespace>App</namespace></info>\n",
        encoding="utf-8",
    )
    psalm = project / "vendor/bin/psalm"
    psalm.parent.mkdir(parents=True)
    psalm.write_text(ENTRY_POINT_PSALM, encoding="utf-8", newline="\n")
    psalm.chmod(0o755)

    done = workflow_steps.run_step(
        tmp_path,
        "variants.yml",
        "variant",
        name,
        env={"FINDS": finds},
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        workspace=workspace,
    )

    # The controller and the service are gone, whatever Psalm found.
    assert sorted(path.name for path in (project / "lib").rglob("*.php")) == []
    if finds == "unused":
        assert done.returncode == 0, done.stdout + done.stderr
        assert done.stdout == (
            "Psalm takes the controller as an entry point: it finds the method that"
            " nothing calls, and nothing else.\n"
        )
        return
    assert done.returncode == 1
    service = "lib/Service/EntryPointService.php"
    found = {
        "both": f"{service}:8 PossiblyUnusedMethod\n{service}:12 PossiblyUnusedMethod",
        "nothing": "nothing, or wrote no report",
    }[finds]
    assert done.stdout.startswith(
        "Psalm (exit code "
        + ("2" if finds == "both" else "1")
        + f") should find only: {service}:12 PossiblyUnusedMethod\n"
        f"It found: {found}\n"
        "::error::Psalm takes a controller of a Nextcloud app for no entry point,"
    ), done.stdout


# A Psalm for the step of the Variants that proves Psalm to ask for an extension that
# composer.json doesn't require: it keeps a copy of the class that the step writes and
# reports the call of sodium, as Psalm 7.17.0 does, also that of filter, as it would
# without ext-filter in composer.json, or nothing, as when it crashes.
EXTENSION_PSALM = r"""#!/usr/bin/env bash
probe=lib/Service/ExtensionProbe.php
cp "$probe" "$SEEN"
finding() {
  printf '{"type": "MissingExtensionRequirement", "file_name": "%s", "line_from": %s}' \
    "$probe" "$(grep -n "$1" "$probe" | cut -d: -f1)"
}
case "$FINDS" in
  sodium) echo "[$(finding sodium_bin2hex)]" ;;
  declared) echo "[$(finding filter_var), $(finding sodium_bin2hex)]" ;;
  *) echo "Psalm crashed" >&2; exit 1 ;;
esac
exit 2
"""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("finds", ["sodium", "declared", "nothing", "unknown"])
def test_the_variants_prove_that_psalm_asks_for_an_undeclared_extension(
    tmp_path: Path, finds: str
) -> None:
    name = "Make Psalm ask for each PHP extension that composer.json doesn't require"
    variant = workflow_steps.step("variants.yml", "variant", name)
    # Only each new Nextcloud app: the update keeps the composer.json and the lock of
    # the latest release, whose Psalm may not know the rule.
    assert condition_of(variant) == (
        "matrix.start == 'new' && matrix.kind == 'nextcloud-app'"
    )
    workspace = tmp_path / "workspace"
    project = workspace / "variant"
    (project / "appinfo").mkdir(parents=True)
    (project / "appinfo/info.xml").write_text(
        "<?xml version='1.0'?>\n<info><id>app</id><namespace>App</namespace></info>\n",
        encoding="utf-8",
    )
    manifest = json.loads(
        (ROOT / "stacks/php/composer.json").read_text(encoding="utf-8")
    )
    if finds == "unknown":
        # An extension that the step has no call of.
        manifest["require"]["ext-gd"] = "*"
    (project / "composer.json").write_text(json.dumps(manifest), encoding="utf-8")
    psalm = project / "vendor/bin/psalm"
    psalm.parent.mkdir(parents=True)
    psalm.write_text(EXTENSION_PSALM, encoding="utf-8", newline="\n")
    psalm.chmod(0o755)
    seen = tmp_path / "seen.php"

    done = workflow_steps.run_step(
        tmp_path,
        "variants.yml",
        "variant",
        name,
        env={"FINDS": finds, "SEEN": str(seen)},
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        workspace=workspace,
    )

    # The class is gone, whatever Psalm found.
    assert list((project / "lib").rglob("*.php")) == []
    if finds == "unknown":
        assert done.returncode == 1
        assert not seen.exists()
        assert (
            "::error::composer.json requires an extension that the step calls nothing"
            " of: gd; add a call of each to CALLS.\n"
        ) in done.stderr
        return
    # One call of each extension that composer.json requires, in its order, and of
    # sodium last, in a class of the app's namespace that Psalm takes as public API.
    probe = seen.read_text(encoding="utf-8").splitlines()
    assert "namespace OCA\\App\\Service;" in probe
    assert " * @psalm-api" in probe
    calls = [line.strip() for line in probe if line.startswith(" " * 12)]
    assert [call.split("(")[0].removeprefix("new \\") for call in calls] == [
        "ctype_digit",
        "curl_init",
        "DOMDocument",
        "finfo_open",
        "filter_var",
        "libxml_use_internal_errors",
        "mb_strlen",
        "openssl_cipher_iv_length",
        "PDO",
        "session_status",
        "simplexml_load_string",
        "xml_parser_create",
        "XMLReader",
        "XMLWriter",
        "gzcompress",
        "sodium_bin2hex",
    ]
    assert all(call.endswith(",") for call in calls)

    def where(call: str) -> str:
        return f"lib/Service/ExtensionProbe.php:{probe.index(' ' * 12 + call) + 1}"

    sodium = where(calls[-1])
    if finds == "sodium":
        assert done.returncode == 0, done.stdout + done.stderr
        assert done.stdout == (
            "Psalm asks for ext-sodium, which composer.json doesn't require, and for"
            " none of the extensions that it requires.\n"
        )
        return
    assert done.returncode == 1
    found = {
        "declared": (
            f"{where(calls[4])} MissingExtensionRequirement\n"
            f"{sodium} MissingExtensionRequirement"
        ),
        "nothing": "nothing, or wrote no report",
    }[finds]
    assert done.stdout.startswith(
        "Psalm (exit code "
        + ("2" if finds == "declared" else "1")
        + f") should find only: {sodium} MissingExtensionRequirement\n"
        f"It found: {found}\n"
        "::error::Psalm no longer asks for a PHP extension that composer.json"
        " doesn't require,"
    ), done.stdout


# The issues whose fix by Psalter changes neither what the code does nor a type that
# it declares, which the fix bot fixes after a newer Psalm found them.
PSALTER_ISSUES = (
    "UnnecessaryVarAnnotation",
    "RedundantCast",
    "LegacySyntax",
    "MismatchingDocblockParamType",
    "MismatchingDocblockReturnType",
)


# What Psalm 7.39.0 says that Psalter can fix, with --alter --list-supported-issues.
PSALTER_SUPPORTED = (
    "ClassMustBeFinal,MissingOverrideAttribute,InvalidFalsableReturnType,"
    "InvalidNullableReturnType,InvalidReturnType,LegacySyntax,LessSpecificReturnType,"
    "MismatchingDocblockParamType,MismatchingDocblockReturnType,"
    "MissingClosureReturnType,MissingParamType,MissingPropertyType,MissingReturnType,"
    "ParamNameMismatch,PossiblyUndefinedGlobalVariable,PossiblyUndefinedVariable,"
    "PossiblyUnusedMethod,PossiblyUnusedProperty,RedundantCast,"
    "RedundantCastGivenDocblockType,UnusedMethod,UnusedProperty,UnusedVariable,"
    "UnnecessaryVarAnnotation,UnspecificEqualsAssertion,UnspecificNullAssertion,"
    "UnspecificBooleanAssertion"
)


def test_the_fix_bot_lets_psalter_fix_what_changes_no_behavior(
    projects: dict[str, Path],
) -> None:
    explained = tomllib.loads(
        (projects["nextcloud-app"] / ".github/checks.toml").read_text(encoding="utf-8")
    )
    step = explained["step"]["Psalm"]
    # Psalter, with those of the issues that the Psalm of the app knows how to fix.
    assert step["autofix"] == [
        'vendor/bin/psalm --alter --no-cache --no-progress --issues="$(vendor/bin/psalm'
        " --alter --list-supported-issues | tr , '\\n' | grep -x"
        + "".join(f" -e {issue}" for issue in PSALTER_ISSUES)
        + ' | paste -s -d , -)"'
    ]
    # The PHP files that Psalter changes, as for the coding standard: without writes,
    # the fix bot would leave every fix of check (php) to a person on a pull request
    # that nobody reads, such as Renovate's.
    assert step["writes"] == ["**/*.php"]
    assert step["commands"] == [
        f"vendor/bin/psalm --alter --issues={','.join(PSALTER_ISSUES)} --no-cache",
        "vendor/bin/psalm --no-cache",
    ]
    assert all(f"`{issue}`" in step["fix"] for issue in PSALTER_ISSUES)
    # A fix that widens a declared type stays with a person.
    assert "`InvalidNullableReturnType`, whose fix by Psalter" in step["fix"]
    assert step["rerun"] is False


@pytest.mark.skipif(BASH is None, reason="the fix runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("psalm", ["7.39.0", "7.30.0"])
def test_psalter_fixes_only_the_issues_that_the_psalm_of_the_app_knows(
    projects: dict[str, Path], tmp_path: Path, psalm: str
) -> None:
    explained = tomllib.loads(
        (projects["nextcloud-app"] / ".github/checks.toml").read_text(encoding="utf-8")
    )
    [command] = explained["step"]["Psalm"]["autofix"]
    app = tmp_path / "app"
    fake = app / "vendor/bin/psalm"
    fake.parent.mkdir(parents=True)
    fake.write_text(
        '#!/usr/bin/env bash\necho "psalm $*" >> "$CALLS"\n'
        '[[ "$2" != --list-supported-issues ]] || echo "$SUPPORTED"\n',
        encoding="utf-8",
        newline="\n",
    )
    fake.chmod(0o755)
    # A Psalm before 7.31.0 knows no LegacySyntax, and refuses to fix anything when
    # it is asked for an issue that it doesn't know.
    supported = PSALTER_SUPPORTED.replace(
        ",LegacySyntax" if psalm == "7.30.0" else "#", ""
    )

    result, calls = run_workflow_step(
        tmp_path, f"{command}\n", app, {}, SUPPORTED=supported
    )

    assert result.returncode == 0, result.stdout + result.stderr
    # In the order of Psalm's list, and never RedundantCastGivenDocblockType, whose
    # fix trusts a docblock.
    issues = [
        "LegacySyntax",
        "MismatchingDocblockParamType",
        "MismatchingDocblockReturnType",
        "RedundantCast",
        "UnnecessaryVarAnnotation",
    ][psalm == "7.30.0" :]
    assert calls == [
        "psalm --alter --list-supported-issues",
        f"psalm --alter --no-cache --no-progress --issues={','.join(issues)}",
    ]


# A stand-in for Psalm in the step of Variants that proves the autofix of Psalter: it
# keeps the class as the step wrote it, reports each issue of $REPORTS in it, and once
# Psalter ran, each of $LEFT.
PSALTER_PSALM = r"""#!/usr/bin/env bash
probe=lib/Service/PsalterProbe.php
if [[ "$1" == --alter ]]; then
  echo "psalm $*" >> "$CALLS"
  if [[ "$2" == --list-supported-issues ]]; then
    echo "$SUPPORTED"
  else
    cp "$probe" "$SEEN"
    touch "$CALLS.fixed"
  fi
  exit 0
fi
issues="$REPORTS"
[[ -f "$CALLS.fixed" ]] && issues="$LEFT"
findings=()
for issue in $issues; do
  findings+=("{\"type\": \"$issue\", \"file_name\": \"$probe\", \"line_from\": 1}")
done
findings+=('{"type": "UnusedClass", "file_name": "lib/AppInfo/Application.php", "line_from": 1}')
(IFS=,; echo "[${findings[*]}]")
[[ -n "$issues" ]] && exit 2
exit 0
"""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("case", ["fixed", "unreported", "unfixed", "unknown"])
def test_the_variants_prove_that_psalter_fixes_each_issue_of_its_autofix(
    tmp_path: Path, case: str
) -> None:
    name = "Let Psalter fix what a newer Psalm finds in a docblock or a cast"
    variant = workflow_steps.step("variants.yml", "variant", name)
    # The new app with the Psalm of stacks/php, and the update with the Psalm of the
    # latest release.
    assert condition_of(variant) == (
        "matrix.start != 'adopted' && matrix.kind == 'nextcloud-app'"
    )
    workspace = tmp_path / "workspace"
    project = workspace / "variant"
    (project / "appinfo").mkdir(parents=True)
    (project / "appinfo/info.xml").write_text(
        "<?xml version='1.0'?>\n<info><id>app</id><namespace>App</namespace></info>\n",
        encoding="utf-8",
    )
    catalog = (ROOT / ".github/checks.toml").read_text(encoding="utf-8")
    if case == "unknown":
        # An issue that the step has no finding of.
        catalog = catalog.replace(
            " -e LegacySyntax ", " -e LegacySyntax -e ParamNameMismatch "
        )
    (project / ".github").mkdir()
    (project / ".github/checks.toml").write_text(catalog, encoding="utf-8")
    psalm = project / "vendor/bin/psalm"
    psalm.parent.mkdir(parents=True)
    psalm.write_text(PSALTER_PSALM, encoding="utf-8", newline="\n")
    psalm.chmod(0o755)
    seen = tmp_path / "seen.php"
    calls = tmp_path / "calls"
    calls.touch()
    reported = [
        *(
            issue
            for issue in PSALTER_ISSUES
            if case != "unreported" or issue != "RedundantCast"
        ),
        # What a docblock that doesn't fit the code leads to, which its fix ends too.
        "InvalidReturnType",
    ]

    done = workflow_steps.run_step(
        tmp_path,
        "variants.yml",
        "variant",
        name,
        env={
            "CALLS": calls.as_posix(),
            "LEFT": "RedundantCast" if case == "unfixed" else "",
            "REPORTS": " ".join(reported),
            "SEEN": seen.as_posix(),
            "SUPPORTED": PSALTER_SUPPORTED,
        },
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        workspace=workspace,
    )

    # The class is gone, whatever Psalm found.
    assert list((project / "lib").rglob("*.php")) == []
    if case == "unknown":
        assert done.returncode == 1
        assert not seen.exists()
        assert (
            "::error::The autofix of the step Psalm in .github/checks.toml names an"
            " issue that the step has no finding of: ParamNameMismatch; add a method"
            " with a finding of each to METHODS.\n"
        ) in done.stderr
        return
    issues = " ".join(sorted(PSALTER_ISSUES))
    if case == "unreported":
        assert done.returncode == 1
        assert not seen.exists()
        assert done.stdout == (
            f"Psalm should find each issue that the autofix names: {issues}\n"
            "It found: InvalidReturnType LegacySyntax MismatchingDocblockParamType"
            " MismatchingDocblockReturnType UnnecessaryVarAnnotation\n"
            "::error::Psalm no longer reports RedundantCast at its finding in the"
            " class, so the step can't show that Psalter fixes it: change the finding"
            " in METHODS, or take the issue out of the autofix of the step Psalm in"
            " .github/checks.toml.\n"
        )
        return
    # The autofix of the catalog of the app, with the issues that its Psalm knows.
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "psalm --alter --list-supported-issues",
        "psalm --alter --no-cache --no-progress --issues=LegacySyntax,"
        "MismatchingDocblockParamType,MismatchingDocblockReturnType,RedundantCast,"
        "UnnecessaryVarAnnotation",
    ]
    # A class of the app's namespace that Psalm takes as public API, with a method
    # of each issue, in the order of their names.
    probe = seen.read_text(encoding="utf-8")
    assert "namespace OCA\\App\\Service;" in probe
    assert "\n * @psalm-api\n */\nfinal class PsalterProbe {\n" in probe
    assert [line.strip() for line in probe.splitlines() if "function" in line] == [
        "public function name(): string {",
        "public function none(): array {",
        "public function param(string $text): string {",
        "public function result(): string {",
        "public function cast(string $text): string {",
        "public function annotated(): string {",
    ]
    for finding in (
        "/** @var string $name */",
        "return (string)$text;",
        "* @return list<empty>",
        "* @param int $text",
        "* @return int",
    ):
        assert finding in probe
    if case == "unfixed":
        assert done.returncode == 1
        assert done.stdout == (
            "Psalm still finds, after the autofix: RedundantCast\n"
            "::error::Psalter no longer fixes each issue that the autofix of the step"
            " Psalm in .github/checks.toml names: take the issue that Psalm still finds"
            " out of the autofix, or fix the command.\n"
        )
        return
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        done.stdout == f"Psalter fixes each issue that the autofix names: {issues}.\n"
    )


@pytest.mark.skipif(BASH is None, reason="the check runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("sees", [True, False])
def test_the_canary_of_the_taint_analysis_runs_beside_the_types(
    projects: dict[str, Path], tmp_path: Path, sees: bool
) -> None:
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Psalm"\n')
    steps = check[start : check.index('step "Tests, with every line covered"', start)]
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the steps.
    (repository / "scripts/psalm.sh").write_text(
        set_up_of(check) + steps,
        encoding="utf-8",
        newline="\n",
    )
    # The report of a run before, which passed.
    (repository / "build").mkdir()
    (repository / "build/psalm-canary.json").write_text("every path", encoding="utf-8")
    psalm = repository / "vendor/bin/psalm"
    psalm.parent.mkdir(parents=True)
    psalm.write_text(
        textwrap.dedent(
            """\
            #!/usr/bin/env bash
            echo "psalm $*" >> "$CALLS"
            echo "Psalm ran with $1"
            if [[ "$1" == --config=* && -n "$SEES" ]]; then
              echo "every path" > build/psalm-canary.json
            fi
            """
        ),
        encoding="utf-8",
        newline="\n",
    )
    psalm.chmod(0o755)
    php = (
        'grep -q "every path" "$2" 2>/dev/null && exit 0\n'
        "echo 'The taint analysis missed a path.'\n"
        "exit 1\n"
    )

    result, calls = run_workflow_step(
        tmp_path,
        "bash scripts/psalm.sh\n",
        repository,
        {"php": php},
        SEES="yes" if sees else "",
    )

    # The canary runs in the background, with the plugin and the public API of
    # Nextcloud of the app, and writes its findings for the comparison.
    canary = (
        "psalm --config=.github/psalm/canary.xml --taint-analysis --threads=1"
        " --no-cache --no-progress --monochrome --report=build/psalm-canary.json"
    )
    assert canary in calls
    assert "psalm --threads=1 --no-cache" in calls
    assert "php .github/psalm/check-canary.php build/psalm-canary.json" in calls
    analysis = (
        "psalm --taint-analysis --threads=1 --no-cache --report=build/psalm-taint.sarif"
    )
    if sees:
        assert result.returncode == 0, result.stdout + result.stderr
        assert analysis in calls
        assert "Psalm ran with --config" not in result.stdout
    else:
        # An analysis that has gone blind, or a canary that wrote no report, checks no
        # app, and shows what Psalm said; the report of a run before doesn't count.
        assert result.returncode == 1
        assert analysis not in calls
        assert result.stdout.endswith(
            "\n== Psalm taint canary\nThe taint analysis missed a path.\n"
            "Psalm ran with --config=.github/psalm/canary.xml\n"
        )


@pytest.mark.skipif(BASH is None, reason="the check runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("ci", [False, True])
def test_psalm_waits_for_the_ci_on_a_php_that_it_refuses(
    projects: dict[str, Path], tmp_path: Path, ci: bool
) -> None:
    # As Psalm ends on the PHP of Ubuntu 24.04, which composer install takes, by the
    # platform of composer.json: every other check of the app runs there.
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Psalm"\n')
    steps = check[start : check.index('step "Tests, with every line covered"', start)]
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    psalm = repository / "vendor/bin/psalm"
    psalm.parent.mkdir(parents=True)
    refusal = 'Psalm requires a PHP version ">= 8.3.16". You are running 8.3.6.'
    psalm.write_text(
        "#!/usr/bin/env bash\necho 'Psalm has detected issues in your platform:'\n"
        f"echo '{refusal}' >&2\nexit 1\n",
        encoding="utf-8",
        newline="\n",
    )
    psalm.chmod(0o755)

    done = run_the_steps(repository, set_up_of(check) + steps, ci=ci)

    # The CI never skips it.
    assert done.returncode == ci, done.stdout + done.stderr
    if not ci:
        assert done.stdout == (
            f"\n== Psalm\n{refusal}\nThe CI runs Psalm, and so does the dev container"
            " of .devcontainer/.\n"
            "\n== Psalm taint canary\nPsalm doesn't run on this PHP; the CI looks at"
            " its canary.\n"
            "\n== Psalm taint analysis\nPsalm doesn't run on this PHP; the CI follows"
            " the untrusted input.\n"
        )


@pytest.mark.skipif(BASH is None, reason="the check runs in bash, Git Bash on Windows")
def test_a_failed_check_of_the_types_leaves_no_canary_running(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Psalm"\n')
    steps = check[start : check.index('step "Tests, with every line covered"', start)]
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    (repository / "scripts/psalm.sh").write_text(
        set_up_of(check) + steps,
        encoding="utf-8",
        newline="\n",
    )
    psalm = repository / "vendor/bin/psalm"
    psalm.parent.mkdir(parents=True)
    # The canary takes its time and says when it is stopped; the types have an error.
    # The types wait until the canary listens for its stop, or a busy runner kills the
    # canary before it could say so.
    psalm.write_text(
        textwrap.dedent(
            """\
            #!/usr/bin/env bash
            echo "psalm $*" >> "$CALLS"
            if [[ "$1" == --config=* ]]; then
              trap 'kill "$!"; echo "canary stopped" >> "$CALLS"; exit 143' TERM
              sleep 30 &
              touch "$CALLS.listens"
              wait
              echo "canary finished" >> "$CALLS"
              exit 0
            fi
            for _ in $(seq 100); do
              [[ -e "$CALLS.listens" ]] && break
              sleep 0.1
            done
            echo "ERROR: a type"
            exit 2
            """
        ),
        encoding="utf-8",
        newline="\n",
    )
    psalm.chmod(0o755)

    result, _ = run_workflow_step(
        tmp_path, "bash scripts/psalm.sh\n", repository, {"php": "exit 0\n"}
    )

    # The check stops at the types, and stops the canary that it started.
    assert result.returncode == 1
    assert "== Psalm taint canary" not in result.stdout
    calls = tmp_path / "calls"
    for _ in range(100):
        if "canary stopped" in calls.read_text(encoding="utf-8"):
            break
        time.sleep(0.1)
    assert "canary stopped" in calls.read_text(encoding="utf-8")
    assert "canary finished" not in calls.read_text(encoding="utf-8")


def test_code_scanning_shows_the_paths_of_the_taint_analysis() -> None:
    workflow = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    parsed = parse(workflow)
    assert parsed["permissions"] == {"contents": "read"}
    check = job_in(parsed, "check")
    keep = step_in(check, "Keep the report of the taint analysis")
    assert keep["id"] == "taint"
    # Also when the analysis found a path, which fails the check.
    assert (
        condition_of(keep) == "always() && hashFiles('build/psalm-taint.sarif') != ''"
    )
    assert keep["with"]["path"] == "build/psalm-taint.sarif"
    # Kept at either try of the upload (#1095).
    assert check["outputs"] == {
        "taint": "${{ steps.taint-again.outcome == 'success' && 'success'"
        " || steps.taint.outcome }}"
    }
    # The job that runs the tools of Composer and the code of a pull request can't
    # write alerts; the one that uploads them runs no code of the app.
    assert "permissions" not in check
    report = job_in(parsed, "taint-report")
    assert report["name"] == "taint report (php)"
    # After a merge that repeats no check, the report of its pull request (decision 1472).
    assert report["needs"] == ["same-files", "check"]
    assert condition_of(report) == (
        "!cancelled() && (needs.check.outputs.taint == 'success' ||"
        " needs.same-files.outputs.psalm-taint == 'true') &&"
        " (github.event_name != 'pull_request' ||"
        " github.event.pull_request.head.repo.full_name == github.repository)"
    )
    assert report["permissions"] == {"contents": "read", "security-events": "write"}
    for code in ("composer", "scripts/check.sh", "vendor/bin"):
        assert code not in values_of(report), code
    [checkout] = steps_using(report, "actions/checkout")
    assert checkout["with"] == {"persist-credentials": False}
    upload = step_in(report, "Upload the paths to code scanning")
    assert upload["uses"].startswith("github/codeql-action/upload-sarif@")
    assert upload["with"] == {
        "sarif_file": "${{ runner.temp }}/psalm-taint/psalm-taint.sarif",
        "category": "psalm-taint",
    }
    assert report["steps"][-1] == for_the_job(
        report, explain_step("taint report (php)")
    )
    explained_under_their_comments(workflow)


def test_psalm_checks_a_nextcloud_app_at_its_strictest_level(
    projects: dict[str, Path],
) -> None:
    # CONTRIBUTING.md and the answers for bestpractices.dev promise level 1, and a new
    # app declares the oldest PHP that Psalm reads its code for, as the canary does.
    project = projects["nextcloud-app"]
    config = ElementTree.parse(project / "psalm.xml").getroot()
    assert config.get("errorLevel") == "1"
    assert config.get("findUnusedCode") == "true"
    assert config.get("findUnusedBaselineEntry") == "true"
    oldest = ElementTree.parse(project / "appinfo/info.xml").find("dependencies/php")
    assert oldest is not None
    canary = ElementTree.parse(project / ".github/psalm/canary.xml").getroot()
    assert canary.get("phpVersion") == oldest.get("min-version")
    # Psalm takes the lowest PHP of composer.json where its configuration names none.
    assert config.get("phpVersion") in (None, oldest.get("min-version"))
    # The findings that it leaves out, each with its reason above it, and no baseline
    # that would hold the ones of today.
    handlers = config.find("psalm:issueHandlers", PSALM)
    assert handlers is not None
    assert {entry.tag.rpartition("}")[2]: entry.attrib for entry in handlers} == {
        "UnusedClass": {"errorLevel": "suppress"},
        "MissingOverrideAttribute": {"errorLevel": "suppress"},
    }
    assert config.get("errorBaseline") is None


def test_psalm_reads_ahead_only_the_packages_that_composer_cannot_load(
    projects: dict[str, Path],
) -> None:
    # Psalm reads the files of extraFiles before it checks the code, and finds every
    # other class through the autoloader of Composer when the code uses it. Reading
    # all of vendor/, some 5,000 files, took 30 of the 35 seconds of each of its two
    # runs, for the same findings; so it reads ahead the packages that the autoloader
    # can't find, and only those.
    project = projects["nextcloud-app"]
    extra = (
        ElementTree.parse(project / "psalm.xml")
        .getroot()
        .find("psalm:extraFiles", PSALM)
    )
    assert extra is not None
    assert [entry.tag for entry in extra] == [f"{{{PSALM['psalm']}}}directory"]
    read_ahead = [str(entry.get("name")) for entry in extra]
    lock = json.loads((project / "composer.lock").read_text(encoding="utf-8"))
    without_autoloader = sorted(
        f"vendor/{package['name']}"
        for package in (*lock["packages"], *lock["packages-dev"])
        # A tool, such as the PHAR of php-cs-fixer, holds no code that the app uses.
        if not package.get("autoload") and package.get("type", "library") == "library"
    )
    assert read_ahead == without_autoloader == ["vendor/nextcloud/ocp"]
    # The canary of the taint analysis reads the same, from the root of the repository.
    canary = ElementTree.parse(project / ".github/psalm/canary.xml").getroot()
    assert canary.get("resolveFromConfigFile") == "false"
    extra = canary.find("psalm:extraFiles", PSALM)
    assert extra is not None
    assert [str(entry.get("name")) for entry in extra] == read_ahead
    # No run keeps a cache of its own, so that no result depends on one.
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    analyses = check.replace("vendor/bin/psalm --version", "")
    assert analyses.count("vendor/bin/psalm ") == 3
    assert check.count(" --threads=1 --no-cache") == 3


@pytest.mark.skipif(BASH is None, reason="the check runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("broken", [False, True])
def test_the_syntax_check_of_a_nextcloud_app_reads_the_files_at_once(
    projects: dict[str, Path], tmp_path: Path, broken: bool
) -> None:
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "PHP syntax"')
    syntax = check[start : check.index('step "Oldest PHP"', start)]
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the step.
    (repository / "scripts/syntax.sh").write_text(
        set_up_of(check) + syntax,
        encoding="utf-8",
        newline="\n",
    )
    names = [
        "appinfo/routes.php",
        "lib/AppInfo/Application.php",
        "lib/Service/A Service.php",
        "tests/Unit/AppInfo/ApplicationTest.php",
        *(["lib/Broken.php"] if broken else []),
    ]
    for name in [*names, "vendor/autoload.php"]:
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        (repository / name).write_text("<?php\n", encoding="utf-8")

    # As PHP answers without a php.ini: everything on stdout, and 255 for an error,
    # after which xargs starts no further PHP.
    php = textwrap.dedent(
        """\
        if [[ "$2" == *Broken.php ]]; then
          printf '\\nParse error: Unclosed "(" in %s on line 2\\n' "$2"
          echo "Errors parsing $2"
          exit 255
        fi
        echo "No syntax errors detected in $2"
        """
    )
    result, calls = run_workflow_step(
        tmp_path,
        "bash scripts/syntax.sh\n",
        repository,
        {"php": php, "getconf": "echo 4\n"},
    )

    # One PHP for each file of the app, as many at once as there are processors, and
    # only the errors show.
    assert calls[0] == "getconf _NPROCESSORS_ONLN"
    every = {f"php --syntax-check {name}" for name in names}
    assert "No syntax errors detected" not in result.stdout
    if broken:
        assert result.returncode != 0
        assert "php --syntax-check lib/Broken.php" in calls
        assert set(calls[1:]) <= every
        assert (
            'Parse error: Unclosed "(" in lib/Broken.php on line 2\n' in result.stdout
        )
        assert "Errors parsing lib/Broken.php\n" in result.stdout
        assert "Every PHP file parses." not in result.stdout
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        assert sorted(calls[1:]) == sorted(every)
        assert result.stdout == "\n== PHP syntax\nEvery PHP file parses.\n"


@pytest.mark.skipif(BASH is None, reason="the check runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("oldest", "installed", "failure", "expected"),
    [
        # An app whose tools still run on its oldest PHP, as one made before PHP 8.3.
        ("8.3", False, None, "The tools run on PHP 8.3, the oldest PHP of the app.\n"),
        # An appinfo/info.xml without a PHP: Nextcloud then takes each PHP that it runs on.
        ("", False, None, "The tools run on PHP 8.3, the oldest PHP of the app.\n"),
        (
            "8.2",
            True,
            None,
            "The code of the app parses on PHP 8.2, and the packages that it ships"
            " install there.\n",
        ),
        ("8.2", True, "syntax", None),
        ("8.2", True, "packages", None),
        ("8.2", False, "missing", None),
        (
            "8.2",
            False,
            "elsewhere",
            "PHP 8.2, the oldest PHP of appinfo/info.xml, is not installed here as"
            " php8.2; the CI checks the code on it.\n",
        ),
    ],
)
def test_the_code_of_a_nextcloud_app_parses_and_installs_on_its_oldest_php(
    projects: dict[str, Path],
    tmp_path: Path,
    oldest: str,
    installed: bool,
    failure: str | None,
    expected: str | None,
) -> None:
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Oldest PHP"')
    step = check[start : check.index('step "Coding standard"', start)]
    # Right after the syntax on the PHP of the tools.
    assert check.index('step "PHP syntax"') < start
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    (repository / "scripts/oldest.sh").write_text(
        set_up_of(check) + step,
        encoding="utf-8",
        newline="\n",
    )
    # What the app ships, and the tests and the tools, which only the PHP of the tools
    # runs.
    shipped = [
        "appinfo/routes.php",
        "lib/AppInfo/Application.php",
        "lib/Service/A Service.php",
        "templates/main.php",
        *(["lib/Broken.php"] if failure == "syntax" else []),
    ]
    for name in [*shipped, "tests/Unit/ApplicationTest.php", "vendor/autoload.php"]:
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        (repository / name).write_text("<?php\n", encoding="utf-8")
    # The PHP of the tools answers the two questions of the step: the oldest PHP of
    # appinfo/info.xml and its own version.
    php = textwrap.dedent(
        """\
        case "$2" in
          *simplexml_load_file*) printf '%s' "$OLDEST" ;;
          *PHP_MAJOR_VERSION*) printf 8.3 ;;
        esac
        """
    )
    oldest_php = textwrap.dedent(
        """\
        if [[ "$1" == --syntax-check ]]; then
          if [[ "$2" == *Broken.php ]]; then
            printf '\nParse error: syntax error, unexpected identifier in %s on line 2\n' "$2"
            echo "Errors parsing $2"
            exit 255
          fi
          echo "No syntax errors detected in $2"
        elif [[ -n "$NEEDS_NEWER" ]]; then
          echo "php 8.2.34 acme/clock requires php (>=8.3) failed"
          exit 2
        else
          echo "php 8.2.34 success"
        fi
        """
    )
    tools = {"php": php, "composer": "", "getconf": "echo 4\n"}
    if installed:
        tools["php8.2"] = oldest_php
    # No PHP 8.2 of this computer stands in for the missing one.
    path = os.pathsep.join(
        folder
        for folder in os.environ.get("PATH", "").split(os.pathsep)
        if not (Path(folder) / "php8.2").exists()
    )
    result, calls = run_workflow_step(
        tmp_path,
        "bash scripts/oldest.sh\n",
        repository,
        tools,
        ("CI",) if failure == "elsewhere" else (),
        OLDEST=oldest,
        NEEDS_NEWER="yes" if failure == "packages" else "",
        PATH=path,
        **({} if failure == "elsewhere" else {"CI": "true"}),
    )

    on_oldest = [call for call in calls if call.startswith("php8.2 ")]
    if expected is not None:
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout.endswith(expected)
    else:
        assert result.returncode != 0
        assert "The code of the app parses" not in result.stdout
    if not installed:
        assert not on_oldest
    if failure == "missing":
        assert result.stderr == (
            "PHP 8.2, the oldest PHP of appinfo/info.xml, is missing: the CI needs it"
            " as php8.2 beside PHP 8.3, the PHP of the tools.\n"
        )
    if failure == "syntax":
        assert "Errors parsing lib/Broken.php\n" in result.stdout
        assert not any("check-platform-reqs" in call for call in on_oldest)
    if installed and failure != "syntax":
        # Each file that the app ships, on as many processors as there are, and none of
        # its tests or tools; then the packages that it ships, on the same PHP.
        syntax = sorted(call for call in on_oldest if "--syntax-check" in call)
        assert syntax == sorted(f"php8.2 --syntax-check {name}" for name in shipped)
        assert "No syntax errors detected" not in result.stdout
        # The Composer of the PATH, a PHAR that the oldest PHP runs.
        assert re.fullmatch(
            r"php8\.2 \S+/bin/composer check-platform-reqs --lock --no-dev",
            on_oldest[-1],
        )
        assert ("acme/clock requires php (>=8.3) failed" in result.stdout) == (
            failure == "packages"
        )


def test_the_ci_of_a_nextcloud_app_keeps_the_packages_of_composer() -> None:
    workflow = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    job = job_with(workflow, "Find the cache of Composer")
    find = step_in(job, "Find the cache of Composer")
    restore = step_in(job, "Restore the packages of Composer from the cache")
    names = names_of(job)
    assert (
        names.index(find["name"])
        < names.index(restore["name"])
        < names.index("Install the locked tools")
    )
    assert find["id"] == "composer"
    assert find["run"] == (
        'echo "files=$(composer config cache-files-dir)" >> "$GITHUB_OUTPUT"'
    )
    assert restore["uses"].startswith("actions/cache@")
    assert restore["with"] == {
        "path": "${{ steps.composer.outputs.files }}",
        # A changed lock file starts from the packages of the one before.
        "key": "composer-${{ runner.os }}-${{ hashFiles('composer.lock') }}",
        "restore-keys": "composer-${{ runner.os }}-",
    }


# The two PHPs of the CI of a Nextcloud app, in the CI and in the Variants, which run
# its checks with its own tools.
PHP_WORKFLOWS = [
    ("ci-php.yml", ""),
    ("variants.yml", "matrix.kind == 'nextcloud-app' && "),
]


@pytest.mark.parametrize(("name", "guard"), PHP_WORKFLOWS)
def test_the_tools_of_a_nextcloud_app_run_on_the_php_of_its_composer_json(
    name: str, guard: str
) -> None:
    workflow = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    job = job_with(workflow, "Find the PHP of the tools and the oldest PHP of the app")
    find = step_in(job, "Find the PHP of the tools and the oldest PHP of the app")
    oldest = step_in(job, "Set up the oldest PHP of the app")
    tools = step_in(job, "Set up the PHP of the tools")
    # The oldest PHP first and that of the tools last, which php runs then; both
    # before Composer installs the tools.
    names = names_of(job)
    assert (
        names.index(find["name"])
        < names.index(oldest["name"])
        < names.index(tools["name"])
    )
    installs = [
        index
        for index, step in enumerate(job["steps"])
        if "composer install" in step.get("run", "")
    ]
    assert installs
    assert names.index(tools["name"]) < installs[0]
    assert find["id"] == "php"
    assert condition_of(oldest) == (
        f"{guard}steps.php.outputs.oldest != steps.php.outputs.tools"
    )
    assert oldest["with"]["php-version"] == "${{ steps.php.outputs.oldest }}"
    assert oldest["with"]["coverage"] == "none"
    assert tools["with"]["php-version"] == "${{ steps.php.outputs.tools }}"
    assert tools["with"]["coverage"] == "pcov"
    assert tools["with"]["tools"] == "composer:v2"
    # The same extensions on both, which the app and its packages require.
    assert oldest["with"]["extensions"] == ", ".join(NEXTCLOUD_PHP_EXTENSIONS)
    assert tools["with"]["extensions"] == oldest["with"]["extensions"]
    # No PHP of its own beside the two that the app names.
    setups = [
        step
        for each in parse(workflow)["jobs"].values()
        for step in steps_using(each, "shivammathur/setup-php")
    ]
    assert len(setups) == 2
    assert all(step["with"]["php-version"].startswith("${{") for step in setups)
    # The same versions in the CI and in the Variants.
    ci = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    assert script_of(
        workflow, "Find the PHP of the tools and the oldest PHP of the app"
    ) == (script_of(ci, "Find the PHP of the tools and the oldest PHP of the app"))


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("platform", "php", "expected"),
    [
        # A new app: its tools on PHP 8.3, its code from PHP 8.2 on.
        ({"php": "8.3.16"}, '<php min-version="8.2"/>', "tools=8.3\noldest=8.2\n"),
        # An app made before, whose tools still run on its oldest PHP.
        ({"php": "8.2.27"}, '<php min-version="8.2"/>', "tools=8.2\noldest=8.2\n"),
        # Without a platform, Composer locks the tools for the oldest PHP.
        ({}, '<php min-version="8.2.0" max-version="8.5"/>', "tools=8.2\noldest=8.2\n"),
        # Without a PHP in appinfo/info.xml, the app runs on that of its tools.
        ({"php": "8.4.1"}, "", "tools=8.4\noldest=8.4\n"),
        ({}, "", None),
    ],
)
def test_the_ci_reads_the_php_of_the_tools_and_the_oldest_php_of_the_app(
    tmp_path: Path, platform: dict[str, str], php: str, expected: str | None
) -> None:
    workflow = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    script = script_of(
        workflow, "Find the PHP of the tools and the oldest PHP of the app"
    )
    app = tmp_path / "app"
    (app / "appinfo").mkdir(parents=True)
    config: dict[str, object] = {"sort-packages": True}
    if platform:
        config["platform"] = platform
    manifest = {"require": {"php": "^8.2"}, "config": config}
    (app / "composer.json").write_text(json.dumps(manifest), encoding="utf-8")
    (app / "appinfo/info.xml").write_text(
        f"<info><id>demo</id><dependencies>{php}"
        '<nextcloud min-version="33" max-version="35"/></dependencies></info>\n',
        encoding="utf-8",
    )
    output = tmp_path / "output"
    output.touch()

    result, _ = run_workflow_step(
        tmp_path,
        script,
        app,
        # The Python of the tests, not one that the PATH of Windows names.
        {"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        GITHUB_OUTPUT=output.as_posix(),
    )

    if expected is None:
        assert result.returncode != 0
        assert result.stderr == (
            "Neither config.platform.php of composer.json nor appinfo/info.xml names a"
            " PHP.\n"
        )
        assert output.read_text(encoding="utf-8") == ""
    else:
        assert result.returncode == 0, result.stderr
        assert output.read_text(encoding="utf-8") == expected


def test_php_cs_fixer_starts_from_the_cache_of_the_ci(
    projects: dict[str, Path],
) -> None:
    workflow = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    job = job_with(workflow, "Restore the cache of php-cs-fixer")
    restore = step_in(job, "Restore the cache of php-cs-fixer")
    names = names_of(job)
    assert names.index(restore["name"]) < names.index("Run the checks")
    assert restore["uses"].startswith("actions/cache@")
    tools = "${{ hashFiles('composer.lock', '.php-cs-fixer.dist.php') }}"
    assert restore["with"] == {
        "path": ".php-cs-fixer.cache",
        # Every run saves what it checked; the next one starts from the latest.
        "key": f"php-cs-fixer-{tools}-${{{{ github.sha }}}}",
        "restore-keys": f"php-cs-fixer-{tools}-",
    }
    # php-cs-fixer keeps its cache there, as the configuration of the app leaves it,
    # and Git ignores it.
    project = projects["nextcloud-app"]
    config = (project / ".php-cs-fixer.dist.php").read_text(encoding="utf-8")
    assert "setCacheFile" not in config
    assert "setUsingCache" not in config
    assert "\n/.php-cs-fixer.cache\n" in (project / ".gitignore").read_text(
        encoding="utf-8"
    )
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    assert "\n  vendor/bin/php-cs-fixer fix --dry-run --diff\n" in check


def test_php_cs_fixer_checks_only_what_git_keeps(projects: dict[str, Path]) -> None:
    project = projects["nextcloud-app"]
    config = (project / ".php-cs-fixer.dist.php").read_text(encoding="utf-8")
    # A tool that a project installs with npm into a folder of its own, such as
    # scripts/eslint/node_modules/ behind a .gitignore of its own, holds PHP files
    # that are no code of the app: once it was there, the next local run failed the
    # coding standard on them. php-cs-fixer leaves out what any .gitignore of the app
    # ignores, the build and the packages of Composer among them.
    finder = (
        "\n$config\n\t->getFinder()\n\t->ignoreVCSIgnored(true)\n\t->in(__DIR__);\n"
    )
    assert finder in config
    # notPath() matches any part of a path: notPath('build') also left out a file of
    # the app such as lib/Command/Rebuild.php.
    assert "notPath" not in config
    ignored = (project / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert {"/vendor/", "/build/"} <= set(ignored)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("ci", "reachable", "code", "message"),
    [
        ("true", True, 0, "appinfo/info.xml follows the schema of the App Store."),
        ("", True, 0, "appinfo/info.xml follows the schema of the App Store."),
        # Locally, the CI checks it then.
        (
            "",
            False,
            0,
            "The schema of the App Store is out of reach here; the CI checks it.",
        ),
        # In the CI, nothing else would: a broken info.xml could merge while the App
        # Store is down.
        (
            "true",
            False,
            1,
            "The schema of the App Store is out of reach, and the CI checks"
            " appinfo/info.xml against it; run the checks again once"
            " apps.nextcloud.com answers.",
        ),
    ],
)
def test_the_ci_checks_the_metadata_of_a_nextcloud_app_in_any_case(
    projects: dict[str, Path],
    tmp_path: Path,
    ci: str,
    reachable: bool,
    code: int,
    message: str,
) -> None:
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "App metadata"')
    metadata = check[start : check.index('step "PHP syntax"', start)]
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the step.
    (repository / "scripts/metadata.sh").write_text(
        set_up_of(check) + metadata,
        encoding="utf-8",
        newline="\n",
    )
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    curl = (
        textwrap.dedent(
            """\
            while (($# > 0)); do
              if [[ "$1" == --output ]]; then echo "<xs:schema/>" > "$2"; fi
              shift
            done
            """
        )
        if reachable
        else 'echo "curl: (22) The requested URL returned error: 504" >&2\nexit 22\n'
    )
    result, calls = run_workflow_step(
        tmp_path,
        "bash scripts/metadata.sh\n",
        repository,
        {"curl": curl, "php": ""},
        without=("CI",),
        TMPDIR=temporary.as_posix(),
        **({"CI": ci} if ci else {}),
    )

    assert result.returncode == code, result.stdout + result.stderr
    assert result.stdout.endswith(f"\n{message}\n")
    assert len(calls) == (2 if reachable else 1), calls
    assert all(option in calls[0] for option in DOWNLOAD), calls[0]
    # PHP checks info.xml against the schema that curl downloaded.
    assert [call.split(" ", 2)[:2] for call in calls[1:]] == (
        [["php", "-r"]] if reachable else []
    )
    # The schema goes again.
    assert list(temporary.iterdir()) == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("codes", "pauses", "code"),
    [
        ((0,), (), 0),
        # The advisories of Packagist timed out once and failed the checks of
        # Dennis-Otto/paperless-unified-search on 8 November 2026 (#346): Composer
        # ends with 100 when it can't reach a repository, and the audit goes again.
        ((100, 0), (5,), 0),
        ((100, 100, 0), (5, 15), 0),
        # An outage of the advisories that lasts a minute or two, which pauses of 15
        # seconds in all didn't sit out (#911): the pauses grow to 60 seconds.
        ((100, 100, 100, 0), (5, 15, 30), 0),
        ((100, 100, 100, 100, 0), (5, 15, 30, 60), 0),
        # Out of reach five times, about two minutes, the step fails: the audit never
        # ran, and it stays as strict as ever.
        ((100, 100, 100, 100, 100), (5, 15, 30, 60), 100),
        # A vulnerable or abandoned package fails at once, and so does any other
        # error of Composer, at any try.
        ((1,), (), 1),
        ((100, 1), (5,), 1),
        ((100, 100, 100, 1), (5, 15, 30), 1),
        ((2,), (), 2),
    ],
)
# In the CI, Composer also writes its error as a command of the runner.
@pytest.mark.parametrize("actions", [False, True])
def test_composer_audit_tries_again_only_after_an_error_of_the_network(
    projects: dict[str, Path],
    tmp_path: Path,
    codes: tuple[int, ...],
    pauses: tuple[int, ...],
    code: int,
    actions: bool,
) -> None:
    check = (projects["nextcloud-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "Composer"')
    composer = check[start : check.index('step "App metadata"', start)]
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the step.
    (repository / "scripts/composer.sh").write_text(
        set_up_of(check) + composer,
        encoding="utf-8",
        newline="\n",
    )
    # Each audit ends with the next of the codes, and before a 100 Composer writes
    # its error after a timeout of the advisories.
    timeout = (
        "curl error 28 while downloading https://packagist.org/api/security-advisories/:"
        " Connection timed out after 10006 milliseconds"
    )
    fake = textwrap.dedent(
        f"""\
        codes=({" ".join(map(str, codes))})
        if [[ "$1" == audit ]]; then
          code="${{codes[$(grep -c '^composer audit' "$CALLS") - 1]}}"
          if ((code == 100)); then
            echo "{timeout}" >&2
            if [[ "${{GITHUB_ACTIONS:-}}" == true ]]; then
              echo "::error ::{timeout}"
            fi
          fi
          exit "$code"
        fi
        """
    )
    result, calls = run_workflow_step(
        tmp_path,
        "bash scripts/composer.sh\n",
        repository,
        {"composer": fake, "sleep": ""},
        GITHUB_ACTIONS="true" if actions else "false",
    )

    output = result.stdout + result.stderr
    assert result.returncode == code, output
    # Each audit, with a pause before the next one.
    assert calls == [
        "composer validate --strict",
        *[call for pause in pauses for call in ("composer audit", f"sleep {pause}")],
        "composer audit",
    ], output
    assert [line for line in result.stdout.splitlines() if "tries again" in line] == [
        f"Packagist didn't answer; composer audit tries again in {pause} seconds."
        for pause in pauses
    ], output
    # Composer's own error, then what to do about it.
    gone = (
        "Packagist stayed out of reach for about two minutes, and composer audit"
        " can't check the packages"
        " without its advisories; run the checks again once packagist.org answers.\n"
    )
    assert result.stderr.endswith(gone) is (code == 100), result.stderr
    # Composer's error of each try, which the CI shows with the rest of its output.
    assert output.splitlines().count(timeout) == codes.count(100), output
    # The runner takes no command of a try that goes again, such as the annotation of
    # its error, which would stay on the check after the next try passes; only the
    # last try's.
    commands = [line for line in result.stdout.splitlines() if line.startswith("::")]
    tries = []
    for index, line in enumerate(commands):
        if line.startswith("::stop-commands::"):
            token = line.removeprefix("::stop-commands::")
            assert token, commands
            end = commands.index(f"::{token}::", index)
            tries.append(commands[index + 1 : end])
    error = f"::error ::{timeout}"
    assert tries == ([[error]] * len(pauses) if actions else []), commands
    assert commands.count(error) == (codes.count(100) if actions else 0), commands
    assert (commands[-1:] == [error]) is (actions and code == 100), commands


# It starts the tool, which in the copy of the mutation tests is the code with the
# mutants, and the variables of mutmut switch them in that process too.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_dry_run_of_the_upstream_bot_shows_its_pull_request_and_changes_nothing(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    project = projects["nextcloud-app"]
    work = tmp_path / "work"
    for name in ("appinfo/info.xml", "CHANGELOG.md", ".github/blueprint.py"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / name, work / name)
    shutil.copytree(project / ".github/blueprint", work / ".github/blueprint")
    supported = re.search(
        r'max-version="(\d+)"', (work / "appinfo/info.xml").read_text(encoding="utf-8")
    )
    assert supported
    # The next major version of Nextcloud is out.
    newest = int(supported[1]) + 1
    for command in (
        ["init", "--quiet"],
        ["config", "core.autocrlf", "false"],
        ["add", "."],
        [
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--quiet",
            "--message",
            "start",
        ],
    ):
        subprocess.run(["git", *command], cwd=work, check=True)
    latest = "api repos/nextcloud/server/releases/latest --jq .tag_name"
    pulls = f"pr list --head upstream/nextcloud-{newest} --state all --json number,"

    result = workflow_steps.run_step(
        tmp_path,
        "upstream.yml",
        "nextcloud",
        "Raise max-version to the newest major version of Nextcloud",
        # Only what a dry run may ask; it writes nothing to GitHub.
        answers=[
            exact(latest, f"v{newest}.0.1\n"),
            workflow_steps.Answer(re.escape(pulls) + "(?s:.*)"),
        ],
        env={
            "GH_TOKEN": "token",
            "GH_REPO": "Someone/app",
            "APP_SLUG": "release-app",
            "AUTOMERGE": "",
            "DRY_RUN": "true",
        },
        stubs={"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        workspace=work,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.commands[0] == latest
    assert len(result.commands) == len(result.called(re.escape(pulls))) + 1 == 2
    assert (
        f'A dry run: the pull request "feat: support Nextcloud {newest}" from the'
        f" branch upstream/nextcloud-{newest} would make this change."
    ) in result.stdout
    # The change of the commit that it would make.
    assert re.search(
        rf'^\+\t\t<nextcloud min-version="\d+" max-version="{newest}"/>$',
        result.stdout,
        re.MULTILINE,
    )
    # The entry in a fragment of its own, which no release conflicts with.
    assert f"\n+++ b/changelog.d/nextcloud-{newest}.md\n" in result.stdout
    assert f"\n+### Changed\n+\n+- Supports Nextcloud {newest}.\n" in result.stdout
    assert "CHANGELOG.md" not in result.stdout
    # And its description says where the entry goes.
    workflow = (project / ".github/workflows/upstream.yml").read_text(encoding="utf-8")
    assert "a fragment of the changelog, changelog.d/nextcloud-<version>.md" in workflow
    assert "CHANGELOG.md" not in workflow


# Nextcloud as the starter script asks for it: at first occ fails, then it is installed
# and has no trusted domain yet, and then it answers both, with a lot of text behind the
# words that the loop looks for. Waiting once more is one time too many.
INSTALLING = """set -euo pipefail
run=demo
waits=0
sleep() {
  waits=$((waits + 1))
  ((waits <= 2)) || exit 3
}
occ() {
  case "$waits $1" in
    0*) return 1 ;;
    "1 config:system:get") return 1 ;;
    *" status") echo '{"installed":true}' ;;
    *) echo nextcloud ;;
  esac
  seq 1 40000
}
"""


@pytest.mark.skipif(BASH is None, reason="the loop runs in bash, Git Bash on Windows")
def test_the_pictures_wait_until_nextcloud_is_installed(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    script = (projects["nextcloud-app"] / "scripts/screenshots.sh").read_text("utf-8")
    start = script.index("for ((second = 0; ; second += 5)); do\n")
    loop = script[start : script.index("\ndone\n", start)] + "\ndone\n"
    waits = tmp_path / "waits.sh"
    waits.write_text(
        INSTALLING + loop + 'echo "ready after $waits"\n',
        encoding="utf-8",
        newline="\n",
    )

    assert BASH
    run = subprocess.run(
        [BASH, waits.as_posix()], capture_output=True, text=True, check=False
    )

    assert (run.returncode, run.stdout) == (0, "ready after 2\n"), run.stderr
