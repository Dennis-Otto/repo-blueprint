"""Tests of the template: apps."""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import tomllib
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shared import (
    blueprint_environment,
    load_yaml,
    npm_ci,
)
from shell import BASH, in_bash
from workflow_steps import (
    Answer,
    condition_of,
    exact,
    job_in,
    parse,
)

from test_template.rendering import (
    HOSTILE_NAME,
    JQ,
    KINDS,
    NODE,
    NPM,
    ROOT,
    RUNNER,
    WITH_JQ,
    archive,
    job_expression,
    renovate_rules,
    run_workflow_step,
    script_of,
    section_of,
    step_named,
    workflows,
)

NPX = shutil.which("npx")


# unzip, which a step runs to read the zip of a release: the runners of GitHub on Linux
# have it, but Git for Windows no longer ships it since 2.56.1(2), which the runner
# image windows-2025-vs2026 20261207.335.1 brought (git-for-windows/git#6585). The
# tests of such a step run wherever it is installed and are skipped elsewhere (#1288).
UNZIP = shutil.which("unzip")


WITH_UNZIP = pytest.mark.skipif(
    BASH is None or UNZIP is None, reason="the step reads the zip with unzip"
)


NODE_JS = shutil.which("node")


WITH_NODE = pytest.mark.skipif(NODE_JS is None, reason="the script runs in Node")


# The files of the delivery of a Chrome extension, which only that kind renders.
EXTENSION_FILES = [
    ".github/workflows/publish-store.yml",
    "extension/manifest.json",
    "extension/_locales/en/messages.json",
    "scripts/check-manifest.mjs",
    "scripts/chrome-for-testing.sh",
    "scripts/load-extension.mjs",
    "scripts/package-extension.sh",
    "scripts/store-status.mjs",
    "src/background.ts",
    "store/listing.en.md",
    "store/permissions.json",
    "test/background.test.ts",
]


@pytest.mark.parametrize("kind", NODE)
def test_no_script_calls_what_it_looks_up_by_a_name_from_outside(
    projects: dict[str, Path], kind: str
) -> None:
    # CodeQL raises a high alert for such a call without a check that the value is a
    # function (js/unvalidated-dynamic-method-call), and the rules of main let no pull
    # request with a high alert merge: the first one of every new Chrome extension.
    for path in (projects[kind] / "scripts").glob("*.mjs"):
        script = path.read_text(encoding="utf-8")
        assert not re.search(r"\.get\([^()]*\)(\?\.)?\(", script), path.name


@pytest.mark.parametrize("kind", KINDS)
def test_only_a_chrome_extension_delivers_to_the_chrome_web_store(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    extension = kind == "chrome-extension"
    for name in EXTENSION_FILES:
        assert (project / name).is_file() == extension, name
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert ("chrome-web-store" in settings["environments"]) == extension
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert ("and delivers it to the Chrome Web Store" in contributing) == extension
    # The security design and the notes for agents describe an extension, not a package.
    security = (project / "docs/security.md").read_text(encoding="utf-8")
    assert ("**Web pages and content scripts → extension.**" in security) == extension
    notes = (project / ".github/agents.project.md").read_text(encoding="utf-8")
    assert ("its manifest and version in `extension/manifest.json`" in notes) == (
        extension
    )
    assert ("its prereleases come only from the beta channel" in contributing) == (
        extension
    )
    if not extension:
        return
    assert "**Caller → package.**" not in security
    assert "npm ci --ignore-scripts" in security
    assert "The package is in `src/`" not in notes
    # The store needs no secret: the jobs sign in with the OIDC token of GitHub.
    assert settings["environments"]["chrome-web-store"] == {"secrets": []}
    assert settings["variables"]["PUBLISH_TO"] == "chrome-web-store"
    assert "to npm" not in contributing
    # The release bot writes the version of each release into the manifest as well.
    config = json.loads(
        (project / "release-please-config.json").read_text(encoding="utf-8")
    )
    assert config["packages"]["."]["release-type"] == "node"
    assert config["packages"]["."]["extra-files"] == [
        {"type": "json", "path": "extension/manifest.json", "jsonpath": "$.version"}
    ]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    assert "version_in extension/manifest.json" in check
    assert '\nstep "Extension"\n' in check
    assert "npm pack" not in check
    package = json.loads((project / "package.json").read_text(encoding="utf-8"))
    # A package of the store, never of npm.
    assert package["private"] is True
    assert "exports" not in package
    assert "files" not in package
    build = json.loads((project / "tsconfig.build.json").read_text(encoding="utf-8"))
    assert build["compilerOptions"]["outDir"] == "extension/lib"
    manifest = json.loads(
        (project / "extension/manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["background"]["service_worker"] == "lib/background.js"
    assert "/extension/lib/\n" in (project / ".gitignore").read_text(encoding="utf-8")
    mkdocs = (project / "mkdocs.yml").read_text(encoding="utf-8")
    assert "\n  - Releases and the Chrome Web Store: releases.md\n" in mkdocs


CHROME_STORAGE = "https://storage.googleapis.com/chrome-for-testing-public"


@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
@WITH_NODE
@pytest.mark.parametrize(
    ("version", "url", "said"),
    [
        (
            "157.0.8103.50",
            f"{CHROME_STORAGE}/157.0.8103.50/linux64/chrome-linux64.zip",
            None,
        ),
        # The version names the folder that a new download replaces: one that leads
        # out of the folder of the downloads would have rm -rf delete another.
        (
            "../..",
            f"{CHROME_STORAGE}/157.0.8103.50/linux64/chrome-linux64.zip",
            "'../..' as the version of Stable",
        ),
        (
            "157.0.8103",
            f"{CHROME_STORAGE}/157.0.8103/linux64/chrome-linux64.zip",
            "'157.0.8103' as the version",
        ),
        (
            "157.0.8103.50\nrm",
            f"{CHROME_STORAGE}/157.0.8103.50/linux64/chrome-linux64.zip",
            "which is not a version of Chrome",
        ),
        # The address is downloaded, unpacked and run as the browser: only Google's
        # storage of Chrome for Testing.
        (
            "157.0.8103.50",
            "https://example.com/chrome-linux64.zip",
            "'https://example.com/chrome-linux64.zip' for Stable 157.0.8103.50",
        ),
        (
            "157.0.8103.50",
            "https://storage.googleapis.com.example.com/chrome-for-testing-public/chrome-linux64.zip",
            "which is not on https://storage.googleapis.com/chrome-for-testing-public/",
        ),
        (
            "157.0.8103.50",
            "http://storage.googleapis.com/chrome-for-testing-public/chrome-linux64.zip",
            "which is not on",
        ),
        (
            "157.0.8103.50",
            f"{CHROME_STORAGE}/157.0.8103.50/linux64/chrome-linux64.zip --output /tmp/x",
            "which is not on",
        ),
    ],
)
def test_chrome_for_testing_takes_only_a_version_and_an_address_of_its_list(
    projects: dict[str, Path],
    tmp_path: Path,
    version: str,
    url: str,
    said: str | None,
) -> None:
    """scripts/chrome-for-testing.sh takes from Google's list only a version of four
    numbers and an address on the storage of Chrome for Testing (#839): anything else
    fails with a clear message before a folder is deleted or a zip downloaded."""
    listing = tmp_path / "list.json"
    listing.write_text(
        json.dumps(
            {
                "channels": {
                    "Stable": {
                        "version": version,
                        "downloads": {"chrome": [{"platform": "linux64", "url": url}]},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    # A folder next to the downloads, which a version of ../.. would lead to.
    home = tmp_path / "home"
    (home / "keep").mkdir(parents=True)
    folder = home / "cache/chrome-for-testing"
    curl = textwrap.dedent(
        """\
        while (($# > 0)); do
          if [[ "$1" == --output ]]; then output="$2"; fi
          address="$1"
          shift
        done
        case "$address" in
        *last-known-good-versions-with-downloads.json) cp "$LIST" "$output" ;;
        *) echo zip > "$output" ;;
        esac
        """
    )
    result, calls = run_workflow_step(
        tmp_path,
        f'bash scripts/chrome-for-testing.sh Stable "{folder.as_posix()}"\n',
        projects["chrome-extension"],
        {
            "curl": curl,
            "unzip": "",
            "uname": 'if [[ "$1" == -s ]]; then echo Linux; else echo x86_64; fi\n',
        },
        LIST=listing.as_posix(),
    )

    downloads = [call for call in calls if call.startswith("curl ")]
    assert (home / "keep").is_dir()
    if said is None:
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"{folder.as_posix()}/{version}/chrome-linux64/chrome\n"
        assert len(downloads) == 2, calls
        assert downloads[1].endswith(f" {url}")
        assert "unzip " in "\n".join(calls)
        return
    assert result.returncode == 1, result.stdout
    assert said in result.stderr
    assert "may be broken" in result.stderr
    # Only the list: nothing downloaded, unpacked or deleted.
    assert len(downloads) == 1, calls
    assert not any(call.startswith("unzip ") for call in calls)
    assert not folder.exists()


@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
@WITH_NODE
def test_chrome_for_testing_downloads_again_what_a_stopped_run_left_in_part(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    version = "150.0.7300.10"
    url = f"{CHROME_STORAGE}/{version}/linux64/chrome-linux64.zip"
    download = {"platform": "linux64", "url": url}
    stable = {"version": version, "downloads": {"chrome": [download]}}
    listing = tmp_path / "list.json"
    listing.write_text(json.dumps({"channels": {"Stable": stable}}), encoding="utf-8")
    chrome = tmp_path / f"cache/{version}/chrome-linux64/chrome"
    # What a run that was stopped as it unpacked the zip left: the program, without
    # the files that it starts with.
    chrome.parent.mkdir(parents=True)
    chrome.write_text("#!/bin/sh\n", encoding="utf-8")
    chrome.chmod(0o755)
    stubs = {
        "curl": """\
while (($# > 1)); do
  if [[ "$1" == --output ]]; then output="$2"; fi
  shift
done
case "$1" in
*.json) cp "$LIST" "$output" ;;
*) echo zip > "$output" ;;
esac
""",
        "unzip": """\
mkdir -p "$4/chrome-linux64"
printf '#!/bin/sh\\n' > "$4/chrome-linux64/chrome"
chmod +x "$4/chrome-linux64/chrome"
echo data > "$4/chrome-linux64/icudtl.dat"
""",
        "uname": 'if [[ "$1" == -s ]]; then echo Linux; else echo x86_64; fi\n',
    }

    def downloads(folder: str) -> int:
        (tmp_path / folder).mkdir()
        result, calls = run_workflow_step(
            tmp_path / folder,
            f'bash scripts/chrome-for-testing.sh Stable "{chrome.parents[2].as_posix()}"\n',
            projects["chrome-extension"],
            stubs,
            LIST=listing.as_posix(),
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"{chrome.as_posix()}\n"
        return sum(call.startswith("curl ") and call.endswith(url) for call in calls)

    assert downloads("first") == 1
    assert (chrome.parent / "icudtl.dat").is_file()
    # A whole one is used again.
    assert downloads("second") == 0


@pytest.mark.parametrize("kind", ["node-package", "chrome-extension"])
def test_only_an_extension_type_checks_the_dom_and_the_api_of_chrome(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    extension = kind == "chrome-extension"
    # The tools of its own stack, which has the types of Chrome as well, locked as
    # the blueprint locks them.
    folder = "extension" if extension else "node"
    stack = json.loads(
        (ROOT / "stacks" / folder / "package.json").read_text(encoding="utf-8")
    )
    package = json.loads((project / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((project / "package-lock.json").read_text(encoding="utf-8"))
    assert package["devDependencies"] == stack["devDependencies"]
    assert lock["name"] == "demo-project"
    assert lock["packages"][""]["devDependencies"] == stack["devDependencies"]
    assert ("@types/chrome" in package["devDependencies"]) == extension
    assert ("node_modules/@types/chrome" in lock["packages"]) == extension
    # Both stacks keep the same versions of the tools that they share.
    node = json.loads((ROOT / "stacks/node/package.json").read_text(encoding="utf-8"))
    shared = {
        name: version
        for name, version in stack["devDependencies"].items()
        if name != "@types/chrome"
    }
    assert shared == node["devDependencies"]
    # And the same locked versions: the lock of the extension has those of Node,
    # and besides them only the types of Chrome with what they depend on.
    locked = {
        name: json.loads(
            (ROOT / "stacks" / name / "package-lock.json").read_text(encoding="utf-8")
        )["packages"]
        for name in ("node", "extension")
    }
    chrome = {"node_modules/@types/chrome"}
    chrome |= {
        f"node_modules/{name}"
        for name in locked["extension"]["node_modules/@types/chrome"]["dependencies"]
    }
    assert set(locked["extension"]) - set(locked["node"]) == chrome
    assert {key: entry["version"] for key, entry in locked["node"].items() if key} == {
        key: entry["version"]
        for key, entry in locked["extension"].items()
        if key and key not in chrome
    }
    # A popup and a content script know the DOM, and the calls of chrome.* their
    # types; a content script, which imports and exports nothing, stays a script.
    text = (project / "tsconfig.json").read_text(encoding="utf-8")
    options = json.loads(re.sub(r"^\s*//.*\n", "", text, flags=re.MULTILINE))[
        "compilerOptions"
    ]
    if extension:
        assert options["lib"] == ["es2024", "dom"]
        # Every package of types, so that @types/chrome counts once it is installed,
        # and an extension made before it was in package.json compiles without it.
        assert options["types"] == ["*"]
        assert options["moduleDetection"] == "legacy"
        # Word for word as in player-switch-for-autodarts, whose update then takes
        # the file without a conflict.
        assert (
            "is a classic script, as the content\n    // script, src/content.ts, has to be"
            in text
        )
    else:
        assert options["lib"] == ["es2024"]
        assert options["types"] == ["node"]
        assert "moduleDetection" not in options
        assert "//" not in text


# The files that only an Electron app renders.
ELECTRON_FILES = [
    "electron-builder.yml",
    "scripts/build-installers.sh",
    "scripts/copy-static.mjs",
    "scripts/e2e-app.mjs",
    "scripts/fetch-electron.mjs",
    "src/main/app.ts",
    "src/main/index.ts",
    "src/main/protocol.ts",
    "src/preload/index.cts",
    "src/renderer/index.html",
    "src/renderer/index.ts",
    "src/renderer/view.ts",
    "src/shared/greet.ts",
    "test/e2e.mjs",
    ".github/workflows/installers.yml",
]


@pytest.mark.parametrize("kind", KINDS)
def test_only_an_electron_app_builds_its_installers(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    electron = kind == "electron-app"
    for name in ELECTRON_FILES:
        assert (project / name).is_file() == electron, name
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert (settings["variables"]["PUBLISH_TO"] == "installers") == electron
    required = settings["branch"]["required_checks"]
    installers = [check for check in required if check.startswith("installers")]
    assert installers == (["installers"] if electron else [])
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    assert ('step "App"' in check) == electron
    if not electron:
        return
    # The workflow of the release pull request builds on each system that the release
    # builds on, with the same script, and starts the installed app there. The pull
    # request of a change and a push to main build none, a run by hand does
    # (decision 1336).
    workflow = parse(
        (project / ".github/workflows/installers.yml").read_text(encoding="utf-8")
    )
    assert set(workflow["on"]) == {"pull_request", "workflow_dispatch"}
    job = workflow["jobs"]["build"]
    by_release = (
        "(github.event_name == 'workflow_dispatch' ||"
        " (startsWith(github.head_ref, 'release-please--') &&"
        " github.event.pull_request.head.repo.full_name == github.repository))"
    )
    assert job["if"] == by_release
    assert "Dennis-Otto/repo-blueprint" not in str(job)
    # One required check sums up the legs, also when one of them fails, and is
    # skipped with them in the pull request of a change, which counts as passed.
    summary = workflow["jobs"]["installers"]
    assert (summary["name"], summary["if"], summary["needs"]) == (
        "installers",
        f"!cancelled() && {by_release}",
        "build",
    )
    assert job["name"] == "installers (${{ matrix.system }})"
    legs = job["strategy"]["matrix"]["include"]
    assert {leg["system"]: leg["runner"] for leg in legs} == {
        "windows": "windows-2025",
        "macos": "macos-15",
        "linux": RUNNER,
    }
    build = parse(
        (project / ".github/workflows/build-release.yml").read_text(encoding="utf-8")
    )
    release = build["jobs"]["installers"]
    assert release["strategy"]["matrix"]["include"] == legs
    assert release["if"] == "vars.PUBLISH_TO == 'installers'"
    assert release["permissions"] == {"contents": "read"}
    for steps in (job["steps"], release["steps"]):
        runs = "\n".join(step.get("run", "") for step in steps)
        assert 'bash scripts/build-installers.sh "$RUNNER_TEMP/installers"' in runs
        assert "node scripts/e2e-app.mjs --installed" in runs
        assert "npm ci --ignore-scripts" in runs
    # The installed app passes the whole end-to-end test of the project, which grows
    # with it: on macOS, Dennis-Otto/promptline needed 230 to 280 seconds, and once
    # ran out of the 5 minutes at 313, so the step has 15 within the job's limit.
    for parent in (job, release):
        started = step_named(parent, "Start the installed app")
        assert started["timeout-minutes"] == 15
        assert started["timeout-minutes"] < parent["timeout-minutes"]
    # The legs of a system that the repository variable INSTALLERS_REQUIRED leaves
    # out may fail, in the release pull request and in the release, without failing
    # the run or cancelling the others; the required check reads each leg from the
    # jobs of its run (decision 1364).
    optional = (
        "${{ !contains(vars.INSTALLERS_REQUIRED || 'windows macos linux',"
        " matrix.system) }}"
    )
    assert job["continue-on-error"] == release["continue-on-error"] == optional
    assert summary["permissions"] == {
        "actions": "read",
        "checks": "read",
        "contents": "read",
    }
    required = step_named(
        summary, "Require the installers of the systems that the release needs"
    )
    assert required["env"]["REQUIRED"] == "${{ vars.INSTALLERS_REQUIRED }}"
    assert "/attempts/$GITHUB_RUN_ATTEMPT/jobs" in required["run"]
    # The job assets waits for the installers where there are some, and takes those
    # that are there, once the assets of the project are built; its step fails without
    # those of a system that the release needs.
    assets = build["jobs"]["assets"]
    assert assets["needs"] == ["project-assets", "installers"]
    assert assets["if"] == (
        '${{ !cancelled() && contains(fromJSON(\'["success", "skipped"]\'), '
        "needs.project-assets.result) }}"
    )
    taken = step_named(assets, "Check the installers of each system")
    assert taken["env"]["REQUIRED"] == "${{ vars.INSTALLERS_REQUIRED }}"
    # The release publishes once the job assets passed, also when such a leg failed
    # the build as a whole, and its verification lets such a system go without.
    assert build["on"]["workflow_call"]["outputs"]["attached"]["value"] == (
        "${{ jobs.assets.outputs.attached }}"
    )
    assert assets["outputs"]["attached"] == "${{ steps.attached.outputs.attached }}"
    publish = job_in(workflows(project)["release.yml"], "publish")
    assert "needs.assets.outputs.attached == 'true'" in publish["if"]
    checked = step_named(
        (project / ".github/workflows/verify-release.yml").read_text(encoding="utf-8"),
        "Verify the release as its users can",
    )
    assert checked["env"]["INSTALLERS_REQUIRED"] == "${{ vars.INSTALLERS_REQUIRED }}"
    # A private package on the tools of the stack of an Electron app, which keeps
    # those of a Node package at their locked versions.
    package = json.loads((project / "package.json").read_text(encoding="utf-8"))
    stack = json.loads(
        (ROOT / "stacks/electron/package.json").read_text(encoding="utf-8")
    )
    node = json.loads((ROOT / "stacks/node/package.json").read_text(encoding="utf-8"))
    assert package["private"] is True
    assert package["main"] == "dist/main/index.js"
    assert package["dependencies"] == stack["dependencies"]
    assert list(stack["dependencies"]) == ["electron-updater"]
    assert package["devDependencies"] == stack["devDependencies"]
    # The overrides of the stack raise only the versions that an advisory names: those
    # of minimatch under the tools of electron-builder, which ask for none above it
    # yet, while the minimatch 3 of asar stays, as the advisory starts at 7.0.0; and
    # the semver 7 that electron-updater and app-builder-lib pin to ~7.7.3, whose
    # ReDoS only 7.8.6 fixes, while semver 5.7.3 and 6.3.2 already carry its fix.
    assert (
        package["overrides"]
        == stack["overrides"]
        == {
            "minimatch@>=9.0.0 <11.0.1": "^11.0.1",
            "semver@>=7.0.0 <7.8.6": "^7.8.6",
        }
    )
    # No copy of semver in the lock file of the stack keeps the ReDoS of range parsing
    # (GHSA-rfgr-cjwv-66j6), which semver 5.7.3, 6.3.2 and 7.8.6 fix.
    fixed = {5: (5, 7, 3), 6: (6, 3, 2), 7: (7, 8, 6)}
    semvers = {
        path: tuple(int(part) for part in entry["version"].split("."))
        for path, entry in json.loads(
            (ROOT / "stacks/electron/package-lock.json").read_text(encoding="utf-8")
        )["packages"].items()
        if path.endswith("node_modules/semver")
    }
    assert semvers
    assert all(version >= fixed[version[0]] for version in semvers.values()), semvers
    assert {
        name: version
        for name, version in stack["devDependencies"].items()
        if name in node["devDependencies"]
    } == node["devDependencies"]
    locks = {
        name: json.loads(
            (ROOT / "stacks" / name / "package-lock.json").read_text(encoding="utf-8")
        )["packages"]
        for name in ("node", "electron")
    }
    for name in node["devDependencies"]:
        entry = f"node_modules/{name}"
        assert locks["electron"][entry]["version"] == locks["node"][entry]["version"]
    lock = json.loads((project / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["name"] == "demo-project"
    assert lock["packages"][""]["dependencies"] == stack["dependencies"]
    assert lock["packages"]["node_modules/electron"]["integrity"].startswith("sha512-")
    # The entries that only Electron runs are left to the step App, nothing else.
    test = package["scripts"]["test"]
    assert re.findall(r'--test-coverage-exclude="([^"]+)"', test) == [
        "src/**/index.ts",
        "src/**/*.cts",
    ]
    assert "--test-coverage-branches=100" in test
    # Each installer by a name that GitHub keeps, with the files of the updates.
    builder = load_yaml((project / "electron-builder.yml").read_text(encoding="utf-8"))
    assert builder["artifactName"] == "${name}-${version}-${os}-${arch}.${ext}"
    assert builder["publish"] == {
        "provider": "github",
        "owner": "Dennis-Otto",
        "repo": "demo-project",
    }
    assert builder["mac"]["target"] == ["dmg", "zip"]
    # An update of Electron, which every installer ships, leads to a patch release.
    rules = renovate_rules(
        (project / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )["packageRules"]
    assert {
        "matchManagers": ["npm"],
        "matchPackageNames": ["electron"],
        "semanticCommitType": "fix",
    } in [
        {key: value for key, value in rule.items() if key != "description"}
        for rule in rules
    ]
    # The end-to-end script of the blueprint knows no app: it checks the window and
    # the sandbox, and leaves the rest to test/e2e.mjs of the project.
    e2e = (project / "scripts/e2e-app.mjs").read_text(encoding="utf-8")
    assert "Hello, Ada" not in e2e
    assert 'path.resolve("test", "e2e.mjs")' in e2e
    assert "Hello, Ada!" in (project / "test/e2e.mjs").read_text(encoding="utf-8")
    # An unsigned build for macOS is signed ad hoc, as Apple silicon asks.
    script = (project / "scripts/build-installers.sh").read_text(encoding="utf-8")
    assert "--config.mac.identity=- --config.mac.hardenedRuntime=false" in script
    # The defaults of the security checklist of Electron.
    app = (project / "src/main/app.ts").read_text(encoding="utf-8")
    for setting in (
        "contextIsolation: true",
        "nodeIntegration: false",
        "sandbox: true",
        "app.enableSandbox()",
        'setWindowOpenHandler(() => ({ action: "deny" }))',
        "callback(false)",
    ):
        assert setting in app, setting
    page = (project / "src/renderer/index.html").read_text(encoding="utf-8")
    assert "default-src 'self'; script-src 'self'" in page
    # What electron-builder writes never reaches git.
    ignored = (project / ".gitignore").read_text(encoding="utf-8").split("\n")
    assert "/release/" in ignored
    # The page of the installers, and its place in the menu of the website. Since macOS
    # 15, only the settings of the system let an unsigned app through.
    releases = (project / "docs/releases.md").read_text(encoding="utf-8")
    assert "## Try the installers once" in releases
    assert "*System Settings → Privacy & Security* with *Open Anyway*" in releases
    site = (project / "mkdocs.yml").read_text(encoding="utf-8")
    assert "Releases and installers: releases.md" in site
    security = (project / "SECURITY.md").read_text(encoding="utf-8")
    assert "--pattern '*-win-x64.exe'" in security


def test_an_electron_app_named_by_a_number_finds_its_updates() -> None:
    # YAML reads an owner or a repository such as 2048 without quotes as a number, which
    # electron-builder refuses: it built no installer for such an app.
    builder = load_yaml(
        rendered_file(
            "electron-builder.yml.jinja",
            owner="1234",
            project_slug="2048",
            project_name="2048",
        )
    )

    assert builder["publish"] == {"provider": "github", "owner": "1234", "repo": "2048"}
    assert builder["productName"] == "2048"
    assert builder["appId"] == "io.github.1234.2048"


# Playwright as far as scripts/e2e-app.mjs uses it: it makes playwright-artifacts-XXXXXX
# in the temp folder for each app that it starts, and removes it only once the
# processes of the app have ended, after close() has answered. The app writes its
# settings into the folder that it gets for its data, and keeps its arguments.
FAKE_PLAYWRIGHT = """\
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

export const _electron = {
  async launch({ args }) {
    const artifacts = mkdtempSync(path.join(tmpdir(), "playwright-artifacts-"));
    const [, data] = args.join("\\n").match(/^--user-data-dir=(.+)$/m);
    writeFileSync(path.join(data, "settings.json"), "{}");
    writeFileSync("arguments.json", JSON.stringify(args));
    const page = {
      async waitForLoadState() {},
      async evaluate() {
        return { require: "undefined", process: "undefined" };
      },
    };
    return {
      async firstWindow() {
        return page;
      },
      async close() {
        setTimeout(() => rmSync(artifacts, { recursive: true }), 100);
      },
    };
  },
};
"""


def start_the_app(
    project: Path, tmp_path: Path, test: str, **env: str
) -> subprocess.CompletedProcess[str]:
    """Runs scripts/e2e-app.mjs of the project with the end-to-end test, in a folder
    where Electron is there and Playwright is the one above, with a temp folder of its
    own."""
    for name in ("e2e-app.mjs", "fetch-electron.mjs"):
        target = tmp_path / "scripts" / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(project / "scripts" / name, target)
    (tmp_path / "node_modules/electron").mkdir(parents=True)
    (tmp_path / "node_modules/electron/path.txt").write_text("electron", "utf-8")
    playwright = tmp_path / "node_modules/playwright-core"
    playwright.mkdir()
    (playwright / "package.json").write_text(
        '{"name": "playwright-core", "type": "module", "exports": "./index.js"}',
        "utf-8",
    )
    (playwright / "index.js").write_text(FAKE_PLAYWRIGHT, "utf-8")
    (tmp_path / "test").mkdir()
    (tmp_path / "test/e2e.mjs").write_text(test, "utf-8")
    temp = tmp_path / "temp"
    temp.mkdir()
    folder = str(temp)
    own = {key: value for key, value in os.environ.items() if key not in ("CI",)}
    return subprocess.run(
        ["node", "scripts/e2e-app.mjs"],
        cwd=tmp_path,
        env=own | {"TMPDIR": folder, "TEMP": folder, "TMP": folder} | env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="the script runs in Node")
@pytest.mark.parametrize("fails", [False, True])
def test_the_end_to_end_test_of_an_electron_app_leaves_no_temp_folder(
    projects: dict[str, Path], tmp_path: Path, fails: bool
) -> None:
    result = start_the_app(
        projects["electron-app"],
        tmp_path,
        "export default async function test() {"
        + (' throw new Error("The greeting is missing.");' if fails else "")
        + " }\n",
    )

    # A test that fails fails the run, which still waits for Playwright to remove
    # its folder, as one that passes does.
    assert result.returncode == (1 if fails else 0), result.stderr
    assert ("The greeting is missing." in result.stderr) == fails
    # The app keeps its data in a folder of the run, which goes with it, and never
    # touches the settings of the app that its developer uses.
    app, data = json.loads((tmp_path / "arguments.json").read_text("utf-8"))
    assert app == "."
    assert Path(data.removeprefix("--user-data-dir=")).parent == tmp_path / "temp"
    assert list((tmp_path / "temp").iterdir()) == []


# An end-to-end test in two parts, of which one may fail, and an xvfb-run that keeps the
# number of its screen and runs the rest of its command.
IN_PARTS = """\
import { appendFileSync } from "node:fs";

export const parts = 2;

export default async function test(page, app, part) {
  console.log(`Step of part ${part}`);
  appendFileSync("ran.txt", `${part}\\n`);
  if (String(part) === process.env.FAILS) {
    throw new Error("The greeting is missing.");
  }
}
"""
FAKE_XVFB = """\
#!/bin/sh
[ "$1" = --help ] && exit 0
while [ "${1#--}" != "$1" ]; do
  case "$1" in --server-num=*) echo "$1" >> screens.txt ;; esac
  shift
done
exec "$@"
"""


@pytest.mark.skipif(
    shutil.which("node") is None or not sys.platform.startswith("linux"),
    reason="the parts run side by side in Node on Linux, with virtual screens",
)
@pytest.mark.parametrize("fails", ["", "1", "2"])
def test_the_parts_of_an_end_to_end_test_run_side_by_side_in_the_ci(
    projects: dict[str, Path], tmp_path: Path, fails: str
) -> None:
    # The walk through a large app takes minutes: ten of promptline's fifteen. Its parts
    # run on the one runner, each with a screen, an app and data of its own.
    commands = tmp_path / "bin"
    commands.mkdir()
    (commands / "xvfb-run").write_text(FAKE_XVFB, "utf-8")
    (commands / "xvfb-run").chmod(0o755)

    result = start_the_app(
        projects["electron-app"],
        tmp_path,
        IN_PARTS,
        CI="true",
        FAILS=fails,
        PATH=f"{commands}{os.pathsep}{os.environ['PATH']}",
    )

    assert result.returncode == bool(fails), result.stdout + result.stderr
    ran = (tmp_path / "ran.txt").read_text("utf-8").split()
    assert sorted(ran) == ["1", "2"]
    screens = (tmp_path / "screens.txt").read_text("utf-8").split()
    assert sorted(screens) == ["--server-num=119", "--server-num=139"]
    # What a part says stays together, and that of one that failed comes last, where the
    # flaky-test bot looks for the last step.
    said = [line for line in result.stdout.splitlines() if line.startswith("== Part")]
    assert len(said) == 2
    if fails:
        assert said[1] == f"== Part {fails} of 2 fails"
        assert result.stdout.rindex(f"Step of part {fails}") > result.stdout.index(
            f"Step of part {3 - int(fails)}"
        )
    else:
        assert "and part 2 of test/e2e.mjs passes." in result.stdout
    assert list((tmp_path / "temp").iterdir()) == []


@pytest.mark.skipif(shutil.which("node") is None, reason="the script runs in Node")
def test_the_whole_end_to_end_test_runs_in_one_app_outside_the_ci(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # On the screen of a developer, one part would take the focus of the other.
    result = start_the_app(projects["electron-app"], tmp_path, IN_PARTS)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "ran.txt").read_text("utf-8") == "0\n"
    assert "and test/e2e.mjs passes." in result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="the script runs in Node")
@pytest.mark.parametrize("parts", ['"two"', "0", "1.5"])
def test_an_end_to_end_test_names_a_whole_number_of_parts(
    projects: dict[str, Path], tmp_path: Path, parts: str
) -> None:
    result = start_the_app(
        projects["electron-app"], tmp_path, f"export const parts = {parts};\n"
    )

    assert result.returncode == 1
    assert "which is no number of parts." in result.stderr


# The files that only a Cloudflare Worker renders.
WORKER_FILES = [
    "wrangler.jsonc",
    "vitest.config.ts",
    "scripts/deploy-worker.sh",
    "src/greet.ts",
]


@pytest.mark.parametrize("kind", KINDS)
def test_only_cloudflare_builds_and_deploys_a_worker(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    worker = kind == "cloudflare-worker"
    for name in WORKER_FILES:
        assert (project / name).is_file() == worker, name
    # Both deliveries outside GitHub have the page of their one-time set-up, and an
    # Electron app the page of its installers.
    releases = project / "docs/releases.md"
    assert releases.is_file() == (
        kind in ("chrome-extension", "electron-app", "cloudflare-worker")
    )
    # Wrangler bundles a Worker, so tsc compiles nothing of it.
    assert (project / "tsconfig.build.json").is_file() == (
        kind in ("node-package", "chrome-extension", "electron-app")
    )
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert (settings["variables"]["PUBLISH_TO"] == "cloudflare-workers") == worker
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    deploys = "whose Workers Builds deploys the commit of the release"
    assert (deploys in contributing) == worker
    security = (project / "docs/security.md").read_text(encoding="utf-8")
    assert ("**Repository → Cloudflare.**" in security) == worker
    notes = (project / ".github/agents.project.md").read_text(encoding="utf-8")
    assert ("compatibility date in `wrangler.jsonc`" in notes) == worker
    governance = (project / "GOVERNANCE.md").read_text(encoding="utf-8")
    assert ("the Worker in the account of Cloudflare" in governance) == worker
    if not worker:
        return
    # No key of Cloudflare anywhere in GitHub: Cloudflare builds and deploys.
    assert "CLOUDFLARE" not in (project / ".github/repository.toml").read_text(
        encoding="utf-8"
    )
    for name, text in workflows(project).items():
        assert "CLOUDFLARE_API_TOKEN" not in text, name
    assert "Caller → package" not in security
    assert "The package is in `src/`" not in notes
    # The Worker has the name of the repository, which Workers Builds asks for.
    wrangler = (project / "wrangler.jsonc").read_text(encoding="utf-8")
    config = json.loads(re.sub(r"^//.*\n", "", wrangler, flags=re.MULTILINE))
    assert config["name"] == "demo-project"
    assert config["main"] == "src/index.ts"
    assert re.fullmatch(r"20\d\d-\d\d-\d\d", config["compatibility_date"])
    assert "wrangler secret put NAME" in wrangler
    # A private package, on the tools of the stack of a Worker, locked as the
    # blueprint locks them.
    package = json.loads((project / "package.json").read_text(encoding="utf-8"))
    stack = json.loads(
        (ROOT / "stacks/worker/package.json").read_text(encoding="utf-8")
    )
    assert package["private"] is True
    assert "exports" not in package
    assert "files" not in package
    assert package["devDependencies"] == stack["devDependencies"]
    # The overrides of the stack, such as the one that lifts ws above the version that
    # an advisory names until miniflare asks for it itself (repo-blueprint#1232).
    assert package.get("overrides") == stack.get("overrides")
    assert package["scripts"] == {
        "build": "wrangler deploy --dry-run --outdir dist",
        "deploy": "bash scripts/deploy-worker.sh",
        "dev": "wrangler dev",
        "typecheck": "wrangler types && tsc --project tsconfig.json",
        "test": "vitest run --coverage",
    }
    lock = json.loads((project / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["name"] == "demo-project"
    assert lock["packages"][""]["devDependencies"] == stack["devDependencies"]
    wrangler_lock = lock["packages"]["node_modules/wrangler"]
    assert wrangler_lock["integrity"].startswith("sha512-")
    # Every ws of the tools has the fix of GHSA-37g9-w4hg-h9qr, whether the override
    # or miniflare itself asks for it, in the stack and in the new Worker alike.
    stack_lock = json.loads(
        (ROOT / "stacks/worker/package-lock.json").read_text(encoding="utf-8")
    )
    for packages in (stack_lock["packages"], lock["packages"]):
        versions = [
            entry["version"]
            for path, entry in packages.items()
            if path.endswith("node_modules/ws")
        ]
        assert versions
        for version in versions:
            assert tuple(map(int, version.split("."))) >= (8, 23, 0), version
    # The types of the runtime and of the bindings, written anew before each check.
    tsconfig = json.loads((project / "tsconfig.json").read_text(encoding="utf-8"))
    assert tsconfig["compilerOptions"]["types"] == [
        "./worker-configuration.d.ts",
        "@cloudflare/vitest-plugin/types",
    ]
    # What Wrangler writes, and the secrets of wrangler dev, never reach git.
    ignored = (project / ".gitignore").read_text(encoding="utf-8").split("\n")
    for line in (
        "/.wrangler/",
        "/worker-configuration.d.ts",
        ".dev.vars",
        ".dev.vars.*",
        "!.dev.vars.example",
        ".env",
    ):
        assert line in ignored, line
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    assert "\nexport WRANGLER_SEND_METRICS=false\n" in check
    assert check.index("export WRANGLER_SEND_METRICS") < check.index('\nstep "Types"\n')
    assert "\nnpm run --silent build\n" in section_of(check, 'step "Worker"')
    assert '\nstep "Package"\n' not in check
    assert "npm pack" not in check
    assert "annotate node-test" not in check
    # The script that decides about the deploy and the set-up of the tests belong to
    # the blueprint, the configuration of the Worker to the project.
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert {"scripts/deploy-worker.sh", "vitest.config.ts"} <= set(owned.split("\n"))
    assert "wrangler.jsonc" not in owned
    text = releases.read_text(encoding="utf-8")
    for step in (
        "npx wrangler deploy",
        "`npm ci --ignore-scripts`",
        "`npm run deploy`",
        "npx wrangler secret put NAME",
        "`SKIP_DEPENDENCY_INSTALL`",
        "becomes a version without traffic",
    ):
        assert step in text, step
    assert "Chrome" not in text
    mkdocs = (project / "mkdocs.yml").read_text(encoding="utf-8")
    assert "\n  - Releases and Cloudflare: releases.md\n" in mkdocs
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert "npm run dev" in readme
    assert "[docs/releases.md](docs/releases.md)" in readme
    preview = (project / ".github/social-preview.html").read_text(encoding="utf-8")
    assert "Cloudflare Worker</div>" in preview
    assert "Container image" not in preview


def deploy_worker(
    folder: Path, subject: str | None, version: str, **variables: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """scripts/deploy-worker.sh of a Worker at version, in a repository whose commit
    has subject, or in a folder without git for None, with an npx that only records
    its arguments: the run and those arguments."""
    (folder / "package.json").write_text(
        json.dumps({"name": "demo", "version": version}), encoding="utf-8"
    )
    if subject is not None:
        for command in (
            ["init", "--quiet"],
            ["add", "--all"],
            ["commit", "--quiet", "--message", subject],
        ):
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.com",
                    "-c",
                    "commit.gpgsign=false",
                    *command,
                ],
                cwd=folder,
                check=True,
            )
    stubs = folder.parent / "stubs"
    stubs.mkdir(exist_ok=True)
    arguments = folder.parent / "npx.txt"
    (stubs / "npx").write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > '{arguments.as_posix()}'\n",
        encoding="utf-8",
        newline="\n",
    )
    (stubs / "npx").chmod(0o755)
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("WORKERS_CI")
    }
    done = subprocess.run(
        in_bash("scripts/deploy-worker.sh"),
        cwd=folder,
        env={**environment, "STUBS": stubs.as_posix(), **variables},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    called = []
    if arguments.exists():
        called = arguments.read_text(encoding="utf-8").splitlines()
    return done, called


# The variables that Workers Builds sets for a build of main.
ON_MAIN = {
    "WORKERS_CI": "1",
    "WORKERS_CI_BRANCH": "main",
    "WORKERS_CI_COMMIT_SHA": "0123456789abcdef0123456789abcdef01234567",
    "SKIP_DEPENDENCY_INSTALL": "1",
}


DEPLOY = ["--no", "--", "wrangler", "deploy", "--tag"]


UPLOAD = ["--no", "--", "wrangler", "versions", "upload", "--message"]


COMMIT_TAG = ["--tag", "0123456789ab"]


LONG = "feat: " + "a" * 120


@pytest.mark.skipif(BASH is None or NODE_JS is None, reason="the script runs in bash")
@pytest.mark.parametrize(
    ("subject", "version", "variables", "called", "said"),
    [
        # The merge of a release pull request goes live, also one whose title names
        # the branch of release-please as its scope.
        (
            "chore: release 1.2.3 (#40)",
            "1.2.3",
            ON_MAIN,
            [*DEPLOY, "v1.2.3", "--message", "Release 1.2.3"],
            "is the release 1.2.3: it goes live",
        ),
        (
            "chore(main): release 1.3.0 (#43)",
            "1.3.0",
            ON_MAIN,
            [*DEPLOY, "v1.3.0", "--message", "Release 1.3.0"],
            "it goes live",
        ),
        # A prerelease becomes a version without traffic, to try it first.
        (
            "chore(main): release 1.3.0-beta.2",
            "1.3.0-beta.2",
            ON_MAIN,
            [
                "--no",
                "--",
                "wrangler",
                "versions",
                "upload",
                "--tag",
                "v1.3.0-beta.2",
                "--message",
                "Prerelease 1.3.0-beta.2",
            ],
            "is the prerelease 1.3.0-beta.2: it becomes a version without traffic",
        ),
        # Every other commit becomes a version without traffic, with the reason.
        (
            "fix: answer a HEAD (#41)",
            "1.2.3",
            ON_MAIN,
            [*UPLOAD, "fix: answer a HEAD (#41)", *COMMIT_TAG],
            "because it is no release",
        ),
        (
            "chore: release 1.2.4 (#42)",
            "1.2.3",
            ON_MAIN,
            [*UPLOAD, "chore: release 1.2.4 (#42)", *COMMIT_TAG],
            "it names the release 1.2.4, but package.json has the version 1.2.3",
        ),
        (
            "chore: release 1.2.3 (#40)",
            "1.2.3",
            {**ON_MAIN, "WORKERS_CI_BRANCH": "release-please--branches--main"},
            [*UPLOAD, "chore: release 1.2.3 (#40)", *COMMIT_TAG],
            "on the branch release-please--branches--main, not on main",
        ),
        (
            "chore: release 1.2.3 (#40)",
            "1.2.3",
            {"WORKERS_CI": "1", "SKIP_DEPENDENCY_INSTALL": "true"},
            [*UPLOAD, "chore: release 1.2.3 (#40)"],
            "Workers Builds named no branch",
        ),
        (
            None,
            "1.2.3",
            ON_MAIN,
            [*UPLOAD, "A build of Workers Builds", *COMMIT_TAG],
            "checked out no history that names its commit",
        ),
        # A version keeps a short message.
        (LONG, "1.2.3", ON_MAIN, [*UPLOAD, LONG[:100], *COMMIT_TAG], "no release"),
    ],
)
def test_workers_builds_deploys_only_the_commit_of_a_release(
    projects: dict[str, Path],
    tmp_path: Path,
    subject: str | None,
    version: str,
    variables: dict[str, str],
    called: list[str],
    said: str,
) -> None:
    folder = tmp_path / "worker"
    (folder / "scripts").mkdir(parents=True)
    shutil.copy2(
        projects["cloudflare-worker"] / "scripts/deploy-worker.sh",
        folder / "scripts/deploy-worker.sh",
    )

    done, arguments = deploy_worker(folder, subject, version, **variables)

    assert done.returncode == 0, done.stderr
    assert arguments == called
    assert said in done.stdout
    assert "SKIP_DEPENDENCY_INSTALL" not in done.stderr


@pytest.mark.skipif(BASH is None or NODE_JS is None, reason="the script runs in bash")
@pytest.mark.parametrize("skip", ["", "0", "true"])
def test_workers_builds_warns_when_cloudflare_installs_with_scripts(
    projects: dict[str, Path], tmp_path: Path, skip: str
) -> None:
    # Cloudflare's own install runs install scripts unless the set-up skipped it.
    folder = tmp_path / "worker"
    (folder / "scripts").mkdir(parents=True)
    shutil.copy2(
        projects["cloudflare-worker"] / "scripts/deploy-worker.sh",
        folder / "scripts/deploy-worker.sh",
    )
    variables = {**ON_MAIN, "SKIP_DEPENDENCY_INSTALL": skip}

    done, arguments = deploy_worker(
        folder, "chore: release 1.2.3 (#40)", "1.2.3", **variables
    )

    assert done.returncode == 0, done.stderr
    assert arguments[:4] == DEPLOY[:4]
    warned = "::warning::Set the build variable SKIP_DEPENDENCY_INSTALL to 1"
    assert (warned in done.stderr) == (skip != "true")


@pytest.mark.skipif(BASH is None or NODE_JS is None, reason="the script runs in bash")
def test_npm_run_deploy_refuses_outside_workers_builds(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # On a laptop, even the commit of a release deploys nothing: only Cloudflare does.
    folder = tmp_path / "worker"
    (folder / "scripts").mkdir(parents=True)
    shutil.copy2(
        projects["cloudflare-worker"] / "scripts/deploy-worker.sh",
        folder / "scripts/deploy-worker.sh",
    )

    done, arguments = deploy_worker(folder, "chore: release 1.2.3 (#40)", "1.2.3")

    assert done.returncode == 1
    assert arguments == []
    assert "runs only there" in done.stderr
    assert "npx wrangler deploy deploys by hand" in done.stderr


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(
    NPM is None or NPX is None, reason="the Worker installs and runs with Node"
)
def test_the_worker_passes_its_checks_in_workerd(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # The real tools of the lock file, as scripts/check.sh runs them: the types that
    # Wrangler writes, the tests in workerd with every line covered, and the bundle.
    project = shutil.copytree(projects["cloudflare-worker"], tmp_path / "worker")
    environment = {**os.environ, "WRANGLER_SEND_METRICS": "false"}

    def npm(*arguments: str) -> subprocess.CompletedProcess[str]:
        assert NPM
        return subprocess.run(
            [NPM, *arguments],
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    assert NPM
    npm_ci(NPM, project)
    for script in ("typecheck", "test", "build"):
        done = npm("run", "--silent", script)
        assert done.returncode == 0, done.stdout + done.stderr
    assert (project / "worker-configuration.d.ts").is_file()
    assert "SF:src" in (project / "lcov.info").read_text(encoding="utf-8")
    assert (project / "dist/index.js").is_file()

    # A branch that no test takes fails the tests.
    greet = project / "src/greet.ts"
    code = greet.read_text(encoding="utf-8")
    returned = "  return `Hello, ${trimmed}!`;\n"
    assert returned in code
    greet.write_text(
        code.replace(
            returned, '  if (trimmed === "nobody") {\n    return "";\n  }\n' + returned
        ),
        encoding="utf-8",
        newline="\n",
    )
    uncovered = npm("run", "--silent", "test")
    assert uncovered.returncode != 0
    assert "Coverage" in uncovered.stdout + uncovered.stderr

    # A main module that doesn't exist fails the step Worker, as it would fail the
    # build of Cloudflare.
    wrangler = project / "wrangler.jsonc"
    wrangler.write_text(
        wrangler.read_text(encoding="utf-8").replace("src/index.ts", "src/main.ts"),
        encoding="utf-8",
        newline="\n",
    )
    assert npm("run", "--silent", "build").returncode != 0


def the_extension(project: Path, folder: Path) -> Path:
    """A copy of the extension of a project and of what checks and packs it."""
    for name in (
        "package.json",
        "extension",
        "store",
        "scripts/check-manifest.mjs",
        "scripts/package-extension.sh",
        "scripts/store-status.mjs",
    ):
        source = project / name
        if source.is_dir():
            shutil.copytree(source, folder / name)
        else:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, folder / name)
    return folder


def edit_json(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def check_manifest(folder: Path) -> subprocess.CompletedProcess[str]:
    assert NODE_JS
    return subprocess.run(
        [NODE_JS, "scripts/check-manifest.mjs"],
        cwd=folder,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def release_as(root: Path, version: str) -> None:
    """The versions that a release PR with `Release-As: <version>` writes."""
    for name in ("extension/manifest.json", "package.json"):
        edit_json(root / name, lambda data: data.update(version=version))


def without_languages(root: Path) -> None:
    """An extension whose manifest has its texts itself, and no listing."""
    shutil.rmtree(root / "extension/_locales")
    (root / "store/listing.en.md").unlink()


def listing_without(text: str, line: str) -> str:
    assert line in text
    return text.replace(line, "")


# Each change of a new extension that the check of its manifest finds, with what it
# says: the store would refuse it, hold it up in its review, or Chrome would disable
# the update until its user accepts it.
MANIFEST_PROBLEMS: list[tuple[str, Callable[[Path], object], str]] = [
    (
        "a permission without its reason",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest["permissions"].append("tabs"),
        ),
        "asks for tabs, which permissions of store/permissions.json gives no reason",
    ),
    (
        "a host of a content script without its reason",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(
                content_scripts=[{"matches": ["https://example.com/*"], "js": ["a.js"]}]
            ),
        ),
        "asks for https://example.com/*, which host_permissions of"
        " store/permissions.json gives no reason",
    ),
    (
        "an optional permission without its reason",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(optional_permissions=["tabs"]),
        ),
        "asks for tabs, which permissions of store/permissions.json gives no reason",
    ),
    (
        "an optional host without its reason",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(
                optional_host_permissions=["https://example.com/*"]
            ),
        ),
        "asks for https://example.com/*, which host_permissions of"
        " store/permissions.json gives no reason",
    ),
    (
        "a file that every page may load without its reason",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(
                web_accessible_resources=[
                    {"resources": ["page.js"], "matches": ["https://example.com/*"]}
                ]
            ),
        ),
        "asks for page.js, which web_accessible_resources of store/permissions.json"
        " gives no reason",
    ),
    (
        "a reason of a permission that the manifest doesn't ask for",
        lambda root: edit_json(
            root / "store/permissions.json",
            lambda allowed: allowed["permissions"].update(alarms="Wakes it up."),
        ),
        "names alarms, which extension/manifest.json doesn't ask for",
    ),
    (
        "a version other than that of package.json",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(version="0.0.1"),
        ),
        "has the version 0.0.1, package.json 0.0.0",
    ),
    (
        "a version that Chrome refuses",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(version="1.0.0.0.1"),
        ),
        "Chrome takes one to four numbers separated by dots",
    ),
    (
        "a prerelease of a release PR with Release-As",
        lambda root: release_as(root, "2.0.0-beta.1"),
        "a Chrome extension makes its prereleases only on the beta channel",
    ),
    (
        "Manifest V2",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(manifest_version=2),
        ),
        "has manifest_version 2",
    ),
    (
        "a key, which the store refuses",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(key="MIIB"),
        ),
        "has the key key",
    ),
    (
        "updates from elsewhere than the store",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(update_url="https://example.com/"),
        ),
        "has the key update_url",
    ),
    (
        "a default language that the extension doesn't speak",
        lambda root: edit_json(
            root / "extension/manifest.json",
            lambda manifest: manifest.update(default_locale="de"),
        ),
        "names the default_locale de, but extension/_locales/ has en",
    ),
    (
        "a description over the limit of the store",
        lambda root: edit_json(
            root / "extension/_locales/en/messages.json",
            lambda messages: messages["extDescription"].update(message="x" * 133),
        ),
        "has 133 characters in en; the store takes 132 at most",
    ),
    (
        "a name over the limit of the store",
        lambda root: edit_json(
            root / "extension/_locales/en/messages.json",
            lambda messages: messages["extName"].update(message="x" * 76),
        ),
        "has 76 characters in en; the store takes 75 at most",
    ),
    (
        "a name without its text",
        lambda root: edit_json(
            root / "extension/_locales/en/messages.json",
            lambda messages: messages.pop("extName"),
        ),
        "The name of extension/manifest.json has no text in en",
    ),
    (
        "a language without its listing",
        lambda root: shutil.copytree(
            root / "extension/_locales/en", root / "extension/_locales/de"
        ),
        "The extension speaks de, but store/listing.de.md is missing",
    ),
    (
        "a listing of a language that the extension doesn't speak",
        lambda root: shutil.copy2(
            root / "store/listing.en.md", root / "store/listing.fr.md"
        ),
        "store/listing.fr.md is the listing of a language that the extension"
        " doesn't speak",
    ),
    (
        "a listing that doesn't justify a permission",
        lambda root: (root / "store/listing.en.md").write_text(
            listing_without(
                (root / "store/listing.en.md").read_text(encoding="utf-8"),
                "- storage: ",
            ),
            encoding="utf-8",
        ),
        "store/listing.en.md doesn't justify storage",
    ),
    (
        "a listing without its justifications",
        lambda root: (root / "store/listing.en.md").write_text(
            "## Short description\n\nShort.\n", encoding="utf-8"
        ),
        'store/listing.en.md has no section "## Permission justifications"',
    ),
    (
        "a short description over the limit",
        lambda root: (root / "store/listing.en.md").write_text(
            "## Short description\n\n" + "x" * 133 + "\n\n"
            "## Permission justifications\n\n- storage: why.\n",
            encoding="utf-8",
        ),
        "The short description of store/listing.en.md has 133 characters",
    ),
    (
        "a listing without its short description",
        lambda root: (root / "store/listing.en.md").write_text(
            "## Permission justifications\n\n- storage: why.\n", encoding="utf-8"
        ),
        'store/listing.en.md has no text under "## Short description"',
    ),
    (
        "an extension without languages and without a listing",
        without_languages,
        "store/ has no listing",
    ),
    (
        "no allowlist",
        lambda root: (root / "store/permissions.json").unlink(),
        "store/permissions.json is missing",
    ),
    (
        "no manifest",
        lambda root: (root / "extension/manifest.json").unlink(),
        "extension/manifest.json is missing",
    ),
]


@WITH_NODE
@pytest.mark.parametrize(
    ("change", "problem"),
    [(change, problem) for _, change, problem in MANIFEST_PROBLEMS],
    ids=[name for name, _, _ in MANIFEST_PROBLEMS],
)
def test_the_check_of_the_manifest_finds_what_the_store_would_hold_up(
    projects: dict[str, Path],
    tmp_path: Path,
    change: Callable[[Path], object],
    problem: str,
) -> None:
    folder = the_extension(projects["chrome-extension"], tmp_path / "extension")
    fits = check_manifest(folder)
    assert fits.returncode == 0, fits.stdout
    assert "fits the Chrome Web Store" in fits.stdout

    change(folder)
    found = check_manifest(folder)

    assert found.returncode == 1
    assert problem in found.stdout


def rendered_file(name: str, kind: str = "", **answers: str) -> str:
    """The one template of this name, such as listing.en.md.jinja, or that of a kind
    where several have one, for the answers that it asks for: without the rest of the
    project, in no time."""
    (template,) = [
        path
        for path in (ROOT / "template").rglob("*.jinja")
        if path.name == name or f"%]{name.removesuffix('.jinja')}[%" in path.name
        if kind in path.name
    ]
    return (
        blueprint_environment()
        .get_template(template.relative_to(ROOT).as_posix())
        .render(**answers)
    )


@WITH_NODE
@pytest.mark.parametrize("over", [0, 1], ids=["at the limits", "over the limits"])
def test_a_new_extension_fits_the_store_whatever_the_length_of_its_name(
    projects: dict[str, Path], tmp_path: Path, over: int
) -> None:
    # The store takes a name of 75 characters and a description of 132: what fits stays
    # as it is, and a longer one is cut at a word, so that a new extension passes its
    # own check.
    folder = the_extension(projects["chrome-extension"], tmp_path / "extension")
    name = "a" + " b" * 37 + "c" * over
    description = "ab" + " c" * 65 + "d" * over
    for file, template in (
        ("extension/_locales/en/messages.json", "messages.json.jinja"),
        ("store/listing.en.md", "listing.en.md.jinja"),
    ):
        text = rendered_file(template, project_name=name, description=description)
        (folder / file).write_text(text, encoding="utf-8")

    found = check_manifest(folder)
    assert found.returncode == 0, found.stdout
    messages = json.loads(
        (folder / "extension/_locales/en/messages.json").read_text(encoding="utf-8")
    )
    shown_texts = [messages[key]["message"] for key in ("extName", "extDescription")]
    if over:
        assert shown_texts == ["a" + " b" * 36 + "…", "ab" + " c" * 64 + "…"]
    else:
        assert shown_texts == [name, description]


def package_extension(
    folder: Path,
    *arguments: str,
    epoch: str = "1767225600",
    stubs: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """scripts/package-extension.sh with an npm whose build writes the script of the
    worker, its source map and a hidden file, as tsc and an editor would, and these
    stubs besides, whose $PYTHON is the Python of the tests."""
    folder_of_stubs = folder.parent / "stubs"
    folder_of_stubs.mkdir(exist_ok=True)
    for name, script in {
        "npm": "mkdir -p extension/lib\n"
        "echo 'export {};' > extension/lib/background.js\n"
        "echo '{}' > extension/lib/background.js.map\n"
        "echo x > extension/.DS_Store\n",
        **(stubs or {}),
    }.items():
        (folder_of_stubs / name).write_text(
            f"#!/usr/bin/env bash\n{script}", encoding="utf-8", newline="\n"
        )
        (folder_of_stubs / name).chmod(0o755)
    return subprocess.run(
        in_bash("scripts/package-extension.sh", *arguments),
        cwd=folder,
        env={
            **os.environ,
            "STUBS": folder_of_stubs.as_posix(),
            "SOURCE_DATE_EPOCH": epoch,
            "PYTHON": Path(sys.executable).as_posix(),
        },
        capture_output=True,
        encoding="utf-8",
        # What a command prints in another encoding, so that a test shows its assertion.
        errors="replace",
        check=False,
    )


# python3 as the alias of the Microsoft Store on Windows: it runs no Python, prints a
# hint in the code page of Windows, which isn't UTF-8, and exits with 9009.
STORE_ALIAS = "printf '\\xfc\\n' >&2\nexit 9009\n"


@pytest.mark.skipif(BASH is None, reason="the script runs in bash")
def test_the_zip_is_written_with_the_first_command_that_runs_python(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # On Windows, python3 may be the alias of the store, which only prints a hint and
    # fails: the script takes the next command that runs Python 3, here python.
    folder = the_extension(projects["chrome-extension"], tmp_path / "extension")

    result = package_extension(
        folder, stubs={"python3": STORE_ALIAS, "python": 'exec "$PYTHON" "$@"\n'}
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "dist/demo-project-0.0.0.zip\n"
    assert (folder / "dist/demo-project-0.0.0.zip").is_file()


@pytest.mark.skipif(BASH is None, reason="the script runs in bash")
def test_the_zip_needs_a_command_that_runs_python(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    folder = the_extension(projects["chrome-extension"], tmp_path / "extension")

    result = package_extension(
        folder, stubs=dict.fromkeys(("python3", "python", "py"), STORE_ALIAS)
    )

    assert result.returncode == 1
    assert result.stderr == "Python 3 is missing, which writes the zip.\n"
    assert not (folder / "dist").exists()


@pytest.mark.skipif(BASH is None, reason="the script runs in bash")
def test_the_zip_of_the_store_is_the_same_for_the_same_commit(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    folder = the_extension(projects["chrome-extension"], tmp_path / "extension")
    manifest = (folder / "extension/manifest.json").read_bytes()
    # The configuration of tools and the sources of TypeScript stay out of the zip.
    for name in ("biome.jsonc", "biome.json", "tsconfig.json", "options.ts"):
        (folder / "extension" / name).write_text("{}\n", encoding="utf-8")

    first = package_extension(folder)
    assert first.returncode == 0, first.stderr
    assert first.stdout.strip() == "dist/demo-project-0.0.0.zip"
    zipped = folder / "dist/demo-project-0.0.0.zip"
    once = zipped.read_bytes()
    assert package_extension(folder).returncode == 0
    assert zipped.read_bytes() == once

    with zipfile.ZipFile(zipped) as archive:
        # The manifest at the root, without source maps and hidden files, in order,
        # each file at the time of the commit.
        assert archive.namelist() == [
            "_locales/en/messages.json",
            "lib/background.js",
            "manifest.json",
        ]
        assert {entry.date_time for entry in archive.infolist()} == {
            (2026, 1, 1, 0, 0, 0)
        }
        # Made by Unix, also on Windows, so that every system makes the same bytes.
        assert {entry.create_system for entry in archive.infolist()} == {3}
        assert archive.read("manifest.json") == manifest

    # Zip files hold no time before 1980.
    assert package_extension(folder, "early", epoch="0").returncode == 0
    with zipfile.ZipFile(folder / "early/demo-project-0.0.0.zip") as archive:
        assert archive.infolist()[0].date_time == (1980, 1, 1, 0, 0, 0)


@pytest.mark.skipif(BASH is None, reason="the script runs in bash")
def test_the_zip_of_a_beta_has_the_numbers_of_its_version_and_a_release_its_own(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    folder = the_extension(projects["chrome-extension"], tmp_path / "extension")

    beta = package_extension(folder, "assets", "1.3.0-beta.2")

    assert beta.returncode == 0, beta.stderr
    with zipfile.ZipFile(folder / "assets/demo-project-1.3.0-beta.2.zip") as archive:
        zipped = json.loads(archive.read("manifest.json"))
    assert (zipped["version"], zipped["version_name"]) == ("1.3.0", "1.3.0-beta.2")
    # The manifest of the repository stays as it is.
    source = json.loads((folder / "extension/manifest.json").read_text("utf-8"))
    assert source["version"] == "0.0.0"

    # A release has its version in the manifest, as the release bot writes it.
    release = package_extension(folder, "assets", "1.3.0")
    assert release.returncode == 1
    assert (
        "extension/manifest.json has the version 0.0.0, the release 1.3.0"
        in release.stderr
    )
    assert package_extension(folder, "assets", "next").returncode == 1

    (folder / "extension/manifest.json").unlink()
    missing = package_extension(folder)
    assert missing.returncode == 1
    assert "extension/manifest.json is missing" in missing.stderr


def store_status(
    tmp_path: Path, status: dict[str, Any], **variables: str
) -> tuple[subprocess.CompletedProcess[str], str, str]:
    """A run of scripts/store-status.mjs for the release v1.2.3 and this answer of the
    store: its result, its job summary and its outputs."""
    assert NODE_JS
    answer = tmp_path / "status.json"
    answer.write_text(json.dumps(status), encoding="utf-8")
    summary = tmp_path / "summary.md"
    output = tmp_path / "output"
    summary.write_text("", encoding="utf-8")
    output.write_text("", encoding="utf-8")
    script = tmp_path / "store-status.mjs"
    shutil.copy2(
        ROOT
        / "template/scripts"
        / "[% if project_type == 'chrome-extension' %]store-status.mjs[% endif %]",
        script,
    )
    result = subprocess.run(
        [NODE_JS, str(script)],
        env={
            **os.environ,
            "STATUS": str(answer),
            "TAG": "v1.2.3",
            "GITHUB_STEP_SUMMARY": str(summary),
            "GITHUB_OUTPUT": str(output),
            "DOCS": "https://example.org/releases.md",
            **variables,
        },
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return (
        result,
        summary.read_text(encoding="utf-8"),
        output.read_text(encoding="utf-8"),
    )


def revision(version: str, state: str) -> dict[str, Any]:
    return {"state": state, "distributionChannels": [{"crxVersion": version}]}


def days_ago(days: int) -> str:
    return (
        datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=days, hours=1)
    ).isoformat()


# What a run does for each state of the store, for the release v1.2.3: whether it
# delivers it, whether it fails for a person to act, and what it says.
STORE_STATES: list[tuple[str, dict[str, Any], dict[str, str], bool, bool, str]] = [
    ("a new item", {}, {}, True, False, "The release v1.2.3 goes to the Chrome"),
    (
        "an older version in the store",
        {"publishedItemRevisionStatus": revision("1.2.2", "PUBLISHED")},
        {},
        True,
        False,
        "| Published | 1.2.2 (PUBLISHED) |",
    ),
    (
        "the release in the store",
        {"publishedItemRevisionStatus": revision("1.2.3", "PUBLISHED")},
        {},
        False,
        False,
        "The store has v1.2.3 already",
    ),
    (
        "a higher version in the store",
        {"publishedItemRevisionStatus": revision("1.10.0", "PUBLISHED")},
        {},
        False,
        True,
        "Release a version above 1.10.0",
    ),
    (
        "an earlier version in review",
        {"submittedItemRevisionStatus": revision("1.2.2", "PENDING_REVIEW")},
        {"SUBMITTED_AT": days_ago(2), "SUBMITTED_FROM": "delivery"},
        False,
        False,
        "pending for 2 days, since the delivery on",
    ),
    (
        "the release in review",
        {"submittedItemRevisionStatus": revision("1.2.3", "PENDING_REVIEW")},
        {},
        False,
        False,
        "pending, since an unknown day",
    ),
    (
        "a review of more than seven days",
        {"submittedItemRevisionStatus": revision("1.2.2", "PENDING_REVIEW")},
        {"SUBMITTED_AT": days_ago(9), "SUBMITTED_FROM": "release"},
        False,
        True,
        "has taken 9 days, longer than 7",
    ),
    (
        "a review of seven days",
        {"submittedItemRevisionStatus": revision("1.2.2", "PENDING_REVIEW")},
        {"SUBMITTED_AT": days_ago(7), "SUBMITTED_FROM": "release"},
        False,
        False,
        "pending for 7 days, since the release on",
    ),
    (
        "the release rejected",
        {"submittedItemRevisionStatus": revision("1.2.3", "REJECTED")},
        {},
        False,
        True,
        "Google rejected v1.2.3",
    ),
    (
        "the release rejected, given by hand again",
        {"submittedItemRevisionStatus": revision("1.2.3", "REJECTED")},
        {"EXPLICIT": "true"},
        True,
        False,
        "The release v1.2.3 goes to the Chrome",
    ),
    (
        "an earlier submission rejected",
        {"submittedItemRevisionStatus": revision("1.2.2", "REJECTED")},
        {},
        True,
        False,
        "Google rejected the earlier submission 1.2.2",
    ),
    (
        "the release cancelled",
        {"submittedItemRevisionStatus": revision("1.2.3", "CANCELLED")},
        {},
        False,
        False,
        "was cancelled in the Developer Dashboard",
    ),
    (
        "the release cancelled, given by hand again",
        {"submittedItemRevisionStatus": revision("1.2.3", "CANCELLED")},
        {"EXPLICIT": "true"},
        True,
        False,
        "The release v1.2.3 goes to the Chrome",
    ),
    (
        "the release staged",
        {"submittedItemRevisionStatus": revision("1.2.3", "STAGED")},
        {},
        False,
        False,
        "in the state STAGED; nothing to deliver",
    ),
    (
        "a warned item",
        {"warned": True},
        {},
        True,
        True,
        "| Item | warned |",
    ),
    (
        "a taken-down item",
        {"takenDown": True},
        {},
        False,
        True,
        "| Item | taken down |",
    ),
    (
        "a taken-down item, with the tag of its fix",
        {"takenDown": True},
        {"EXPLICIT": "true"},
        True,
        True,
        "Google took the item down",
    ),
]


@WITH_NODE
@pytest.mark.parametrize(
    ("status", "variables", "deliver", "fails", "said"),
    [case[1:] for case in STORE_STATES],
    ids=[case[0] for case in STORE_STATES],
)
def test_the_state_of_the_store_decides_what_a_run_delivers(
    tmp_path: Path,
    status: dict[str, Any],
    variables: dict[str, str],
    deliver: bool,
    fails: bool,
    said: str,
) -> None:
    result, summary, output = store_status(tmp_path, status, **variables)

    assert result.returncode == (1 if fails else 0), result.stderr
    assert (output == "tag=v1.2.3\n") == deliver
    assert said in summary or said in result.stdout
    assert summary.startswith("### The Chrome Web Store\n")
    # A problem fails the run with its annotation and the page that says what to do.
    assert ("::error title=Chrome Web Store::" in result.stdout) == fails
    assert (
        "How to fix a problem of the store: https://example.org/releases.md"
        "#when-a-run-fails"
    ) in summary or not fails


def sign_in_with_the_refresh_token(
    tmp_path: Path, job: str, answer: str, code: int = 0
) -> workflow_steps.StepResult:
    """The sign-in to the store with the refresh token, in one of the two jobs that talk
    to the store, whose curl gets this answer of Google and ends with code."""
    return workflow_steps.run_step(
        tmp_path,
        "publish-store.yml",
        job,
        "Sign in to the Chrome Web Store API with the refresh token",
        env={
            "CWS_CLIENT_ID": "client-value-1",
            "CWS_CLIENT_SECRET": "secret-value-2",
            "CWS_REFRESH_TOKEN": "token-value-3",
            "TAG": "v1.2.3",
            "ANSWER": answer,
        },
        stubs={
            "curl": 'while (($#)); do [[ "$1" != --output ]] || out="$2"; shift; done\n'
            f'[[ -z "$ANSWER" ]] || printf %s "$ANSWER" > "$out"\nexit {code}'
        },
    )


@WITH_JQ
@pytest.mark.parametrize("job", ["status", "store"])
def test_the_refresh_token_gives_a_token_of_the_store_that_no_log_shows(
    tmp_path: Path, job: str
) -> None:
    done = sign_in_with_the_refresh_token(
        tmp_path, job, json.dumps({"access_token": "ya29.token", "expires_in": 3599})
    )

    assert done.returncode == 0, done.stdout + done.stderr
    # GitHub hides it from then on; the steps after it read it from its file.
    assert done.stdout == "::add-mask::ya29.token\n"
    assert (done.runner_temp / "authorization").read_text(encoding="utf-8") == (
        "Authorization: Bearer ya29.token\n"
    )
    assert not (done.runner_temp / "token.json").exists()


@WITH_JQ
@pytest.mark.parametrize("job", ["status", "store"])
@pytest.mark.parametrize(
    ("answer", "code", "said"),
    [
        ('{"error": "invalid_grant"}', 22, "(invalid_grant)"),
        ('{"error": "invalid_client"}', 22, "(invalid_client)"),
        # No answer at all, the page of a gateway, and an answer without a token.
        ("", 28, "(no answer)"),
        ("<html></html>", 22, "(no answer)"),
        ("{}", 0, "Google's answer holds no access token."),
    ],
    ids=["expired", "client", "no answer", "gateway", "no token"],
)
def test_a_refresh_token_that_google_refuses_says_what_to_do(
    tmp_path: Path, job: str, answer: str, code: int, said: str
) -> None:
    done = sign_in_with_the_refresh_token(tmp_path, job, answer, code)

    assert done.returncode == 1
    assert "::error" in done.stdout
    assert said in done.stdout
    if job == "status" and code:
        # The person who has to act finds it in the summary, with the page to follow.
        assert "- **Problem:** Google" in done.summary
        assert "docs/releases.md" in done.summary
    assert list(done.runner_temp.iterdir()) == []
    for value in ("client-value-1", "secret-value-2", "token-value-3"):
        assert value not in done.stdout + done.stderr + done.summary


# The sign-in without a stored secret: GitHub's OIDC token for one of Google's Security
# Token Service, and that one for a token of the service account.
OIDC_SIGN_IN = "Sign in to the Chrome Web Store API with GitHub's OIDC token"


OIDC_ANSWERS = {
    "actions.example": {"value": "the-oidc-token"},
    "sts.googleapis.com": {"access_token": "federated-token"},
    "iamcredentials.googleapis.com": {"accessToken": "ya29.store"},
}


# Answers each host by its file and writes down what it was asked, with the header that
# comes from a file of its own.
OIDC_CURL = """\
for word; do
  case "$word" in https://*) url="$word" ;; esac
done
while (($#)); do
  case "$1" in
    --output) out="$2" ;;
    --header) [[ "$2" != @* ]] || header="$(cat "${2#@}")" ;;
    --data-urlencode) [[ "$2" != subject_token@* ]] || sent="$(cat "${2#*@}")" ;;
  esac
  shift
done
host="${url#https://}" host="${host%%/*}"
printf '%s\\n' "$host|${header:-}|${sent:-}" >> "$STUB_CALLS"
[[ ! -f "$ANSWERS/$host" ]] || cp "$ANSWERS/$host" "$out"
[[ ! -f "$ANSWERS/$host.fails" ]] || exit 22
"""


def sign_in_without_a_secret(
    tmp_path: Path,
    job: str,
    answers: Mapping[str, object],
    refused: str = "",
    request_url: str = "https://actions.example/token",
) -> workflow_steps.StepResult:
    folder = tmp_path / "answers"
    folder.mkdir()
    for host, answer in {**OIDC_ANSWERS, **answers}.items():
        if answer is not None:
            (folder / host).write_text(json.dumps(answer), encoding="utf-8")
    if refused:
        (folder / f"{refused}.fails").touch()
    return workflow_steps.run_step(
        tmp_path,
        "publish-store.yml",
        job,
        OIDC_SIGN_IN,
        env={
            "PROVIDER": "projects/1/locations/global/workloadIdentityPools/p/providers/g",
            "SERVICE_ACCOUNT": "store@demo.iam.gserviceaccount.com",
            "ACTIONS_ID_TOKEN_REQUEST_URL": request_url,
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "the-request-token",
            "ANSWERS": folder.as_posix(),
        },
        stubs={"curl": OIDC_CURL},
    )


@WITH_JQ
@pytest.mark.parametrize("job", ["status", "store"])
def test_the_store_signs_in_without_a_stored_secret(tmp_path: Path, job: str) -> None:
    done = sign_in_without_a_secret(tmp_path, job, {})

    assert done.returncode == 0, done.stdout + done.stderr
    # Each token goes only to the one who trades it for the next.
    assert done.stubbed == [
        "actions.example|Authorization: bearer the-request-token|",
        "sts.googleapis.com||the-oidc-token",
        "iamcredentials.googleapis.com|Authorization: Bearer federated-token|",
    ]
    # Both tokens of Google are hidden before any other step can print them, and only
    # that of the store stays, in its file.
    assert done.stdout == "::add-mask::federated-token\n::add-mask::ya29.store\n"
    [kept] = done.runner_temp.iterdir()
    assert kept.name == "authorization"
    assert kept.read_text(encoding="utf-8") == "Authorization: Bearer ya29.store\n"


@WITH_JQ
@pytest.mark.parametrize("job", ["status", "store"])
@pytest.mark.parametrize(
    ("answers", "refused", "asked", "said"),
    [
        ({}, "actions.example", 1, "GitHub issued no OIDC token for the job."),
        ({"actions.example": {}}, "", 1, "GitHub's answer holds no OIDC token."),
        (
            {
                "sts.googleapis.com": {
                    "error": "unauthorized_client",
                    "error_description": "The condition rejects it.",
                }
            },
            "sts.googleapis.com",
            2,
            "turned the OIDC token of GitHub away (unauthorized_client: The condition"
            " rejects it.).",
        ),
        ({"sts.googleapis.com": {}}, "", 2, "Security Token Service holds no token."),
        (
            {"iamcredentials.googleapis.com": {"error": {"message": "Denied."}}},
            "iamcredentials.googleapis.com",
            3,
            "in CWS_SERVICE_ACCOUNT (Denied.).",
        ),
        (
            {"iamcredentials.googleapis.com": None},
            "iamcredentials.googleapis.com",
            3,
            "in CWS_SERVICE_ACCOUNT (no answer).",
        ),
        (
            {"iamcredentials.googleapis.com": {}},
            "",
            3,
            "holds no access token of the service account.",
        ),
    ],
    ids=[
        "no answer of GitHub",
        "no OIDC token",
        "another workflow",
        "no federated token",
        "no role",
        "no answer of Google",
        "no token of the store",
    ],
)
def test_a_sign_in_without_a_secret_that_fails_says_where(
    tmp_path: Path,
    job: str,
    answers: dict[str, object],
    refused: str,
    asked: int,
    said: str,
) -> None:
    done = sign_in_without_a_secret(tmp_path, job, answers, refused)

    assert done.returncode == 1
    assert len(done.stubbed) == asked
    assert "::error title=Chrome Web Store::" in done.stdout
    assert said in done.stdout
    assert said in done.summary
    # No token stays behind, and none that GitHub doesn't hide yet is in the log.
    assert list(done.runner_temp.iterdir()) == []
    assert "the-oidc-token" not in done.stdout + done.stderr + done.summary


def test_a_job_without_the_right_to_an_oidc_token_says_so(tmp_path: Path) -> None:
    done = sign_in_without_a_secret(tmp_path, "store", {}, request_url="")

    assert done.returncode == 1
    assert done.stubbed == []
    assert "the job needs the permission id-token: write." in done.stdout


# The zip of the release that goes to the store.

PROVENANCE_OF_THE_ZIP = (
    "attestation verify dist/demo-1.2.3.zip --repo o/r --signer-workflow"
    " o/r/.github/workflows/build-release.yml --source-ref refs/heads/main"
    " --deny-self-hosted-runners"
)


def take_the_zip(
    tmp_path: Path, zips: Mapping[str, str], *answers: Answer
) -> workflow_steps.StepResult:
    """The step that takes the zip of the release v1.2.3 for the store, after a download
    of these zips, each with the version in its manifest.json."""
    dist = tmp_path / "workspace/dist"
    dist.mkdir(parents=True)
    for name, version in zips.items():
        archive(dist / name, {"manifest.json": json.dumps({"version": version})})
    return workflow_steps.run_step(
        tmp_path,
        "publish-store.yml",
        "package",
        "Take the zip of the release and check its provenance",
        answers=[
            *answers,
            exact("release download v1.2.3 --pattern *.zip --dir dist"),
            exact(PROVENANCE_OF_THE_ZIP),
        ],
        env={"TAG": "v1.2.3"},
    )


@WITH_JQ
@WITH_UNZIP
def test_the_store_gets_the_attested_zip_of_the_release(tmp_path: Path) -> None:
    done = take_the_zip(tmp_path, {"demo-1.2.3.zip": "1.2.3"})

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.outputs == {"zip": "demo-1.2.3.zip"}
    # gh answers only a check that demands the isolated build, main and a runner of
    # GitHub.
    assert done.called("attestation verify") == [PROVENANCE_OF_THE_ZIP]


@WITH_JQ
@WITH_UNZIP
@pytest.mark.parametrize(
    ("zips", "answers", "said"),
    [
        (
            {"demo-1.2.3.zip": "1.2.3"},
            [Answer(r"attestation verify .*", code=1)],
            "carries no valid provenance of the isolated build of the release, so it"
            " stays off the store.",
        ),
        (
            {"demo-1.2.3.zip": "1.2.2"},
            [],
            "has the version 1.2.2; the release is 1.2.3.",
        ),
        (
            {"demo-1.2.3.zip": "1.2.3", "more.zip": "1.2.3"},
            [],
            "The release v1.2.3 has 2 zips; the store takes one.",
        ),
        ({}, [], "The release v1.2.3 has 0 zips; the store takes one."),
        (
            {},
            [
                Answer(
                    r"release download .*",
                    err="no assets match the file pattern\n",
                    code=1,
                )
            ],
            "The release v1.2.3 has no zip of the extension",
        ),
    ],
    ids=["no provenance", "another version", "two zips", "no file", "no zip"],
)
def test_the_store_gets_no_other_zip(
    tmp_path: Path, zips: dict[str, str], answers: list[Answer], said: str
) -> None:
    done = take_the_zip(tmp_path, zips, *answers)

    assert done.returncode == 1
    # Without the name of a zip, the job that uploads has nothing to upload.
    assert done.outputs == {}
    assert "::error title=Chrome Web Store::" in done.stdout
    assert said in done.summary


KEPT = (
    "api repos/o/r/actions/artifacts?name=chrome-web-store-v1.2.2&per_page=100"
    " --jq [.artifacts[].created_at] | max // empty"
)


PUBLISHED = "release view v1.2.2 --json publishedAt --jq .publishedAt"


@WITH_JQ
@pytest.mark.parametrize(
    ("artifacts", "outputs"),
    [
        # The last delivery of the version in review, whose artifact the run kept.
        (
            Answer(
                re.escape(KEPT),
                json={
                    "total_count": 2,
                    "artifacts": [
                        {"created_at": "2026-12-01T10:00:00Z"},
                        {"created_at": "2026-12-03T10:00:00Z"},
                    ],
                },
            ),
            {"at": "2026-12-03T10:00:00Z", "from": "delivery"},
        ),
        # Without one, and where GitHub fails the look, whose error gh prints with its
        # body, the release tells its own day.
        (
            Answer(re.escape(KEPT), json={"total_count": 0, "artifacts": []}),
            {"at": "2026-11-30T10:00:00Z", "from": "release"},
        ),
        (
            Answer(re.escape(KEPT), err="gh: Server Error (HTTP 502)\n", code=1),
            {"at": "2026-11-30T10:00:00Z", "from": "release"},
        ),
    ],
    ids=["a delivery", "no artifact", "an error of GitHub"],
)
def test_the_wait_for_a_review_counts_from_the_delivery_or_the_release(
    tmp_path: Path, artifacts: Answer, outputs: dict[str, str]
) -> None:
    done = ask_the_store(
        tmp_path,
        {"submittedItemRevisionStatus": revision("1.2.2", "PENDING_REVIEW")},
        artifacts,
        Answer(re.escape(PUBLISHED), "2026-11-30T10:00:00Z\n"),
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.outputs == outputs


@WITH_JQ
def test_an_item_without_a_version_in_review_asks_github_for_no_day(
    tmp_path: Path,
) -> None:
    done = ask_the_store(
        tmp_path, {"publishedItemRevisionStatus": revision("1.2.2", "PUBLISHED")}
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert (done.commands, done.outputs) == ([], {})


@WITH_JQ
@pytest.mark.parametrize(
    ("sign_in", "said"),
    [
        ("keyless", "the Developer Dashboard doesn't name the service account"),
        ("refresh-token", "CWS_EXTENSION_ID or CWS_PUBLISHER_ID names no item"),
    ],
)
def test_a_store_that_tells_no_status_fails_with_what_to_look_at(
    tmp_path: Path, sign_in: str, said: str
) -> None:
    done = ask_the_store(
        tmp_path, {"error": {"code": 403}}, sign_in=sign_in, curl="exit 22"
    )

    assert done.returncode == 1
    assert '{"error": {"code": 403}}' in done.stdout
    assert "::error title=Chrome Web Store::The store didn't tell" in done.stdout
    assert said in done.stdout
    assert done.commands == []


def ask_the_store(
    tmp_path: Path,
    status: Mapping[str, Any],
    *answers: Answer,
    sign_in: str = "keyless",
    curl: str = "",
) -> workflow_steps.StepResult:
    """The step that asks the store for the state of the item, whose curl gets status
    and then does what curl says."""
    return workflow_steps.run_step(
        tmp_path,
        "publish-store.yml",
        "status",
        "Ask the store for the state of the item",
        answers=answers,
        env={
            "SIGN_IN": sign_in,
            "ITEM": "https://chromewebstore.googleapis.com/v2/publishers/p/items/i",
        },
        stubs={
            "curl": 'while (($#)); do [[ "$1" != --output ]] || out="$2"; shift; done\n'
            f'cp "$RUNNER_TEMP/answer.json" "$out"\n{curl}'
        },
        files={
            "$RUNNER_TEMP/authorization": "Authorization: Bearer x\n",
            "$RUNNER_TEMP/answer.json": json.dumps(status),
        },
    )


LATEST_TAG = "release view --json tagName --jq .tagName"


def find_the_latest_release(
    tmp_path: Path, *answers: Answer, tag: str = ""
) -> workflow_steps.StepResult:
    return workflow_steps.run_step(
        tmp_path,
        "publish-store.yml",
        "status",
        "Find the latest release",
        answers=[
            *answers,
            Answer(
                r"release view v1\.2\.3 --json isDraft,isPrerelease .*", "release\n"
            ),
        ],
        env={"INPUT_TAG": tag},
        stubs={"sleep": workflow_steps.recording("sleep")},
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_store_gets_the_latest_release_or_the_tag_of_a_person(
    tmp_path: Path,
) -> None:
    down = Answer(re.escape(LATEST_TAG), err="HTTP 502\n", code=1, once=True)
    latest = find_the_latest_release(
        tmp_path / "latest", down, workflow_steps.exact(LATEST_TAG, "v1.2.3\n")
    )
    assert latest.returncode == 0, latest.stderr
    assert latest.outputs == {"tag": "v1.2.3", "explicit": ""}
    assert latest.stubbed == ["sleep 10"]

    given = find_the_latest_release(tmp_path / "given", tag="v1.2.3")
    assert given.returncode == 0, given.stderr
    assert given.outputs == {"tag": "v1.2.3", "explicit": "true"}
    assert LATEST_TAG not in given.commands


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_store_tells_an_outage_from_a_repository_without_a_release(
    tmp_path: Path,
) -> None:
    # An error of GitHub counted as no release: the run of a release ended green, and
    # the store didn't get it.
    none = find_the_latest_release(
        tmp_path / "none",
        Answer(re.escape(LATEST_TAG), err="release not found\n", code=1),
    )
    assert none.returncode == 0, none.stderr
    assert none.outputs == {}
    assert none.summary == "The repository has no release yet.\n"
    assert none.stubbed == []

    down = find_the_latest_release(
        tmp_path / "down", Answer(re.escape(LATEST_TAG), err="HTTP 502\n", code=1)
    )
    assert down.returncode == 1
    assert down.outputs == {}
    assert (
        "::error title=Chrome Web Store::GitHub didn't name the latest release"
        in down.stdout
    )
    assert down.stubbed == ["sleep 10", "sleep 20"]


STATE_OF_THE_TAG = r"release view v1\.2\.3 --json isDraft,isPrerelease .*"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("answer", "code", "said", "waits"),
    [
        (
            Answer(STATE_OF_THE_TAG, err="HTTP 502\n", code=1, once=True),
            0,
            "",
            ["sleep 10"],
        ),
        (
            Answer(STATE_OF_THE_TAG, err="HTTP 502\n", code=1),
            1,
            "GitHub didn't say whether the release v1.2.3 is public",
            ["sleep 10", "sleep 20"],
        ),
        # A person mistyped the tag of a start by hand.
        (
            Answer(STATE_OF_THE_TAG, err="release not found\n", code=1),
            1,
            "There is no release v1.2.3. Start the run again",
            [],
        ),
    ],
    ids=["for a moment", "an outage", "no such tag"],
)
def test_the_store_asks_for_the_state_of_the_tag_three_times(
    tmp_path: Path, answer: Answer, code: int, said: str, waits: list[str]
) -> None:
    # One 502 ended the run of a release with only the error of gh.
    done = find_the_latest_release(tmp_path, answer, tag="v1.2.3")

    assert done.returncode == code, done.stderr
    assert done.stubbed == waits
    assert (f"::error title=Chrome Web Store::{said}" in done.stdout) is bool(said)
    assert ("tag" in done.outputs) is not bool(said)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("state", "draft", "code", "said"),
    [
        ("release", False, 0, ""),
        # The tag that a person gave: a beta is for its testers alone.
        ("prerelease", False, 0, "The prerelease v1.2.3 stays off the store."),
        ("draft", True, 1, "::error::The release v1.2.3 is still a draft."),
    ],
)
def test_the_store_gets_no_prerelease_and_no_draft(
    tmp_path: Path, state: str, draft: bool, code: int, said: str
) -> None:
    release = {"isDraft": draft, "isPrerelease": state == "prerelease"}
    # The JSON of GitHub through the filter of the step where there is a jq, as on the
    # runners of the CI, and what the filter makes of it elsewhere.
    answer = (
        Answer(STATE_OF_THE_TAG, json=release)
        if JQ
        else Answer(STATE_OF_THE_TAG, f"{state}\n")
    )

    done = find_the_latest_release(tmp_path, answer, tag="v1.2.3")

    assert done.returncode == code, done.stderr
    assert said in done.stdout.splitlines() or not said
    assert ("tag" in done.outputs) == (state == "release")


@pytest.mark.parametrize(
    ("event", "run", "starts"),
    [
        ("schedule", {}, True),
        ("workflow_dispatch", {}, True),
        # The verification of a release that the release workflow published.
        (
            "workflow_run",
            {"event": "repository_dispatch", "conclusion": "success"},
            True,
        ),
        # One that it failed waits for the daily run, and that of the week or of a
        # person brings no release.
        (
            "workflow_run",
            {"event": "repository_dispatch", "conclusion": "failure"},
            False,
        ),
        ("workflow_run", {"event": "schedule", "conclusion": "success"}, False),
        (
            "workflow_run",
            {"event": "workflow_dispatch", "conclusion": "success"},
            False,
        ),
    ],
)
def test_the_store_workflow_starts_after_what_can_have_made_a_release(
    event: str, run: dict[str, str], starts: bool
) -> None:
    condition = condition_of(workflow_steps.job("publish-store.yml", "status"))
    after = workflow_steps.workflow("publish-store.yml")["on"]["workflow_run"]
    assert after["workflows"] == ["Release verification"]
    for target in ("chrome-web-store", "npm"):
        runs = job_expression(
            condition.replace("vars.PUBLISH_TO", f"'{target}'").replace(
                "github.event_name", f"'{event}'"
            )
        )
        assert runs(run) == (starts and target == "chrome-web-store"), target


def test_the_store_workflow_signs_in_alike_and_only_where_it_talks_to_the_store() -> (
    None
):
    store = workflow_steps.workflow("publish-store.yml")
    jobs = store["jobs"]
    assert list(jobs) == ["status", "package", "store"]
    # An item that Google warned fails the job status, and the release that may fix it
    # goes to the store all the same: GitHub skips a job after a failed one, unless its
    # condition asks for the state of the run.
    assert [condition_of(jobs[job_id]) for job_id in ("package", "store")] == [
        "${{ !cancelled() && needs.status.outputs.tag != '' }}",
        "${{ !cancelled() && needs.package.result == 'success' }}",
    ]
    # Only in a repository that delivers to the store; never in the blueprint itself
    # or a fork, which have no such variable.
    assert workflow_steps.condition_of(jobs["status"]).startswith(
        "vars.PUBLISH_TO == 'chrome-web-store' && ("
    )
    for job_id, job in jobs.items():
        harden = job["steps"][0]
        assert harden["uses"].startswith("step-security/harden-runner@"), job_id
        assert harden["with"]["egress-policy"] == "block", job_id
        assert harden["with"]["disable-sudo-and-containers"] is True, job_id
        assert job["runs-on"] == "ubuntu-24.04", job_id
    # The OIDC token only for the two jobs that sign in to Google, and the same
    # sign-in in both.
    assert {
        job_id for job_id, job in jobs.items() if "id-token" in job["permissions"]
    } == {"status", "store"}
    for name in (
        "Sign in to the Chrome Web Store API with GitHub's OIDC token",
        "Check the set-up of the environment",
    ):
        found = [
            step["run"]
            for job in jobs.values()
            for step in job["steps"]
            if step.get("name") == name
        ]
        assert len(found) == (2 if "OIDC" in name else 1), name
        assert len(set(found)) == 1, name
    # The package of the store is the one that the release attests: the job checks
    # its provenance with what may only read, and the job that uploads it runs no
    # code of the repository and reaches only Google.
    assert jobs["package"]["permissions"] == {
        "contents": "read",
        "attestations": "read",
    }
    package = script_of(
        jobs["package"], "Take the zip of the release and check its provenance"
    )
    assert "gh attestation verify" in package
    assert '--signer-workflow "$GH_REPO/.github/workflows/build-release.yml"' in package
    assert "--source-ref refs/heads/main --deny-self-hosted-runners" in package
    uses = [step.get("uses", "") for step in jobs["store"]["steps"]]
    assert not any(use.startswith("actions/checkout@") for use in uses)
    hosts = jobs["store"]["steps"][0]["with"]["allowed-endpoints"].split()
    assert all(re.fullmatch(r"[a-z0-9-]+\.googleapis\.com:443", host) for host in hosts)
    assert jobs["store"]["environment"]["name"] == "chrome-web-store"
    assert jobs["status"]["environment"] == {
        "name": "chrome-web-store",
        "deployment": False,
    }


@pytest.mark.parametrize(
    ("slug", "provider"),
    [
        ("demo-project", "demo-project"),
        # Google takes 4 to 32 characters, and keeps the names from gcp- for itself.
        ("zap", "chrome-zap"),
        ("x", "chrome-x"),
        ("gcp-notes", "chrome-gcp-notes"),
        ("a" * 31 + "-b", "a" * 31),
    ],
)
def test_the_set_up_of_the_store_names_a_provider_that_google_takes(
    slug: str, provider: str
) -> None:
    text = rendered_file(
        "releases.md.jinja",
        kind="chrome-extension",
        owner="octo-org",
        project_slug=slug,
        project_name=HOSTILE_NAME,
    )

    assert re.findall(r"providers create-oidc (\S+) ", text) == [provider]
    assert set(re.findall(r"github/providers/([^\s\"`]+)", text)) == {provider}
    # Between double quotes the shell would put in the value of a variable, or run what
    # stands between backticks; and Google shows up to 32 characters.
    [shown_name] = re.findall(
        r'--workload-identity-pool github --display-name "(.*)" \\\n', text
    )
    assert shown_name == "Demo Quoted & <Tagged> USER Proj"


# The set-up of the environment of the store that each run checks first: which way it
# signs in, and what it says is missing.
STORE_SET_UPS: list[tuple[str, dict[str, str], str | None, list[str]]] = [
    (
        "the sign-in without a stored secret",
        {
            "CWS_WORKLOAD_IDENTITY_PROVIDER": (
                "projects/123/locations/global/workloadIdentityPools/github/providers/demo"
            ),
            "CWS_SERVICE_ACCOUNT": "chrome-web-store@demo.iam.gserviceaccount.com",
        },
        "keyless",
        [],
    ),
    (
        "a secret left from the refresh token",
        {
            "CWS_WORKLOAD_IDENTITY_PROVIDER": (
                "projects/123/locations/global/workloadIdentityPools/github/providers/demo"
            ),
            "CWS_SERVICE_ACCOUNT": "chrome-web-store@demo.iam.gserviceaccount.com",
            "CWS_REFRESH_TOKEN": "token-value-3",
        },
        "keyless",
        [
            "::warning title=Chrome Web Store::The sign-in needs the secret"
            " CWS_REFRESH_TOKEN no more: delete it with gh secret delete"
            " CWS_REFRESH_TOKEN --env chrome-web-store"
        ],
    ),
    (
        "a provider by the ID of the project",
        {
            "CWS_WORKLOAD_IDENTITY_PROVIDER": "//iam.googleapis.com/projects/demo",
            "CWS_SERVICE_ACCOUNT": "chrome-web-store@demo.iam.gserviceaccount.com",
        },
        None,
        ["::error::The variable CWS_WORKLOAD_IDENTITY_PROVIDER is missing or names"],
    ),
    (
        "the refresh token",
        {
            "CWS_CLIENT_ID": "client-value-1",
            "CWS_CLIENT_SECRET": "secret-value-2",
            "CWS_REFRESH_TOKEN": "token-value-3",
        },
        "refresh-token",
        [],
    ),
    (
        "neither way",
        {"CWS_CLIENT_ID": "client-value-1"},
        None,
        [
            "::error::The secret CWS_CLIENT_SECRET of the environment chrome-web-store"
            " is missing, and so are the variables of the sign-in without a stored"
            " secret"
        ],
    ),
]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("given", "sign_in", "said"),
    [case[1:] for case in STORE_SET_UPS],
    ids=[case[0] for case in STORE_SET_UPS],
)
def test_each_run_checks_the_set_up_of_the_store_first(
    tmp_path: Path, given: dict[str, str], sign_in: str | None, said: list[str]
) -> None:
    names = [
        "CWS_CLIENT_ID",
        "CWS_CLIENT_SECRET",
        "CWS_REFRESH_TOKEN",
        "CWS_WORKLOAD_IDENTITY_PROVIDER",
        "CWS_SERVICE_ACCOUNT",
    ]
    result = workflow_steps.run_step(
        tmp_path,
        "publish-store.yml",
        "status",
        "Check the set-up of the environment",
        env={
            **dict.fromkeys(names, ""),
            "CWS_EXTENSION_ID": "abcdefghijklmnopabcdefghijklmnop",
            "CWS_PUBLISHER_ID": "publisher",
            "ITEM": "https://chromewebstore.googleapis.com/v2/publishers/p/items/i",
            **given,
        },
    )

    assert result.returncode == (0 if sign_in else 1), result.stdout
    if sign_in:
        assert result.outputs["sign-in"] == sign_in
    for text in said:
        assert text in result.stdout
    # Nothing of a secret reaches the log.
    for value in ("client-value-1", "secret-value-2", "token-value-3"):
        assert value not in result.stdout + result.stderr


def submit_answer(
    tmp_path: Path, answer: dict[str, Any], step: str = "Submit the release for review"
) -> workflow_steps.StepResult:
    """The step that submits the release for review, with a store that answers the
    publish with this error, for the zip of a manifest that asks for a permission and
    a host and speaks two languages."""
    workspace = tmp_path / "workspace"
    (workspace / "dist").mkdir(parents=True)
    with zipfile.ZipFile(workspace / "dist/demo-1.2.3.zip", "w") as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(
                {
                    "manifest_version": 3,
                    "version": "1.2.3",
                    "permissions": ["storage"],
                    "host_permissions": ["https://example.com/*"],
                }
            ),
        )
        archive.writestr("_locales/de/messages.json", "{}")
        archive.writestr("_locales/en/messages.json", "{}")
    (tmp_path / "answer.json").write_text(json.dumps(answer), encoding="utf-8")
    curl = (
        "while [[ $# -gt 0 ]]; do\n"
        '  [[ "$1" == --output ]] && cp "$ANSWER" "$2"\n'
        "  shift\n"
        "done\n"
        "exit 22\n"
    )
    return workflow_steps.run_step(
        tmp_path,
        "publish-store.yml",
        "store",
        step,
        env={
            "TAG": "v1.2.3",
            "ZIP": "dist/demo-1.2.3.zip",
            "ITEM": "https://chromewebstore.googleapis.com/v2/publishers/p/items/i",
            "UPLOAD": "https://chromewebstore.googleapis.com/upload",
            "ANSWER": (tmp_path / "answer.json").as_posix(),
        },
        stubs={"curl": curl},
        workspace=workspace,
    )


@WITH_JQ
@WITH_UNZIP
def test_a_submission_without_what_the_dashboard_lacks_says_what_to_fill_in(
    tmp_path: Path,
) -> None:
    result = submit_answer(
        tmp_path,
        {
            "error": {
                "code": 400,
                "status": "INVALID_ARGUMENT",
                "details": [{"reason": "INVALID_ITEM_METADATA"}],
            }
        },
    )

    # The stderr of the step names a command that it can't find, with the code 127.
    assert result.returncode == 1, result.stderr
    assert "(INVALID_ITEM_METADATA): the Developer Dashboard lacks" in result.summary
    assert "asks for https://example.com/*, storage and speaks de, en" in (
        result.summary
    )
    assert "gh workflow run publish-store.yml -f tag=v1.2.3" in result.summary


@WITH_JQ
def test_a_submission_that_the_store_refuses_names_its_reason(tmp_path: Path) -> None:
    result = submit_answer(
        tmp_path, {"error": {"code": 403, "status": "PERMISSION_DENIED"}}
    )

    assert result.returncode == 1, result.stderr
    assert "refused to submit v1.2.3 for review (PERMISSION_DENIED)" in result.summary
    assert "INVALID_ITEM_METADATA" not in result.summary


@WITH_JQ
@pytest.mark.parametrize(
    ("message", "fix"),
    [
        (
            "The version of the package must be higher than the published version.",
            "the store takes only a version above the one it has",
        ),
        ("Invalid manifest.", "run node scripts/check-manifest.mjs"),
        (
            "The item is pending review.",
            "the item takes no new package until Google has decided",
        ),
        ("Something else.", "its answer is in the log above"),
    ],
    ids=["version", "manifest", "review", "unknown"],
)
def test_an_upload_that_the_store_refuses_says_why_and_what_fixes_it(
    tmp_path: Path, message: str, fix: str
) -> None:
    result = submit_answer(
        tmp_path,
        {"error": {"code": 400, "status": "FAILED_PRECONDITION", "message": message}},
        "Upload the zip",
    )

    assert result.returncode == 1
    assert "- **Problem:** The store refused dist/demo-1.2.3.zip" in result.summary
    assert message in result.summary
    assert fix in result.summary
    assert "::error title=Chrome Web Store::" in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("manifest", "zips", "passes"),
    [
        ({"manifest_version": 3, "version": "1.3.0"}, 1, True),
        ({"manifest_version": 3, "version": "1.2.0"}, 1, False),
        ({"manifest_version": 2, "version": "1.3.0"}, 1, False),
        ({"manifest_version": 3, "version": "1.3.0"}, 2, False),
    ],
)
@pytest.mark.parametrize("version", ["1.3.0", "1.3.0-beta.2"])
def test_the_build_of_a_release_attaches_one_zip_of_its_version(
    tmp_path: Path, manifest: dict[str, Any], zips: int, passes: bool, version: str
) -> None:
    # The package script of the project, in place: it writes the zips to check.
    writer = "\n".join(
        f'python3 -c \'import sys, zipfile; zipfile.ZipFile(sys.argv[1], "w")'
        f'.writestr("manifest.json", sys.argv[2])\' "$1/demo-{number}.zip"'
        f" '{json.dumps(manifest)}'"
        for number in range(zips)
    )
    assets = tmp_path / "assets"
    assets.mkdir()
    result = workflow_steps.run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Package the Chrome extension",
        env={"VERSION": version, "ASSETS": assets.as_posix()},
        stubs={
            "npm": workflow_steps.recording("npm"),
            "python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n',
        },
        files={"scripts/package-extension.sh": writer + "\n"},
    )

    assert result.returncode == (0 if passes else 1), result.stderr
    assert "npm ci --ignore-scripts" in result.stubbed
    if not passes:
        assert "The release needs one zip with the manifest.json of Manifest V3" in (
            result.stdout
        )


@WITH_JQ
@pytest.mark.parametrize(
    ("manifest", "zips", "weekly", "said"),
    [
        (
            {"manifest_version": 3, "version": "1.3.0"},
            1,
            "false",
            "PASS ./demo-1.3.0-beta.2.zip holds the manifest.json of Manifest V3 and"
            " the version 1.3.0 at its root",
        ),
        (
            {"manifest_version": 3, "version": "1.2.0"},
            1,
            "false",
            "FAIL ./demo-1.3.0-beta.2.zip has no manifest.json of Manifest V3 and the"
            " version 1.3.0 at its root",
        ),
        (
            {},
            0,
            "false",
            "FAIL The release has no single zip of the extension for the Chrome Web Store",
        ),
        (
            {},
            0,
            "true",
            "::notice::The release is older than the zip of the extension",
        ),
    ],
)
def test_the_check_of_a_release_finds_the_zip_of_the_extension(
    tmp_path: Path, manifest: dict[str, Any], zips: int, weekly: str, said: str
) -> None:
    # The part of the verification for the Chrome Web Store, for the beta
    # 1.3.0-beta.2, whose manifest has the numbers of its version.
    script = script_of(
        workflow_steps.workflow("verify-release.yml"),
        "Verify the release as its users can",
    )
    # The runner hands the script over without the indentation of its block.
    branch = script[script.index("\n  chrome-web-store)\n") + 1 :]
    branch = branch[: branch.index("\n    ;;\n") + len("\n    ;;\n")]
    (tmp_path / "check.sh").write_text(
        'pass() { echo "PASS $1"; }\nfail() { echo "FAIL $1"; }\n'
        'version="1.3.0-beta.2"\ncase chrome-web-store in\n' + branch + "esac\n",
        encoding="utf-8",
        newline="\n",
    )
    for number in range(zips):
        with zipfile.ZipFile(
            tmp_path / f"demo-1.3.0-beta.{number + 2}.zip", "w"
        ) as zipped:
            zipped.writestr("manifest.json", json.dumps(manifest))
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "python3").write_text(
        f'#!/usr/bin/env bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    (stubs / "python3").chmod(0o755)

    result = subprocess.run(
        in_bash((tmp_path / "check.sh").as_posix()),
        cwd=tmp_path,
        env={**os.environ, "STUBS": stubs.as_posix(), "WEEKLY": weekly},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert said in result.stdout
