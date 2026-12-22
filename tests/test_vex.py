"""Tests of the OpenVEX document of a release, from the advisories that osv-scanner.toml accepts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from blueprint import cli
from blueprint.vex import OPENVEX, openvex

ACCEPTED = """\
# Advisories that OSV-Scanner should not report.

[[IgnoredVulns]]
id = "GHSA-g6cj-pr64-35w5"
reason = "cryptography 48.0.1: test-only dependency; not shipped."

[[IgnoredVulns]]
id = "GHSA-2gx3-rcp4-g85q"
"""


def document() -> Any:
    text = openvex("Dennis-Otto/demo", "v1.3.0", "2026-10-08T03:00:00Z", ACCEPTED)
    assert text is not None
    assert text.endswith("\n")
    return json.loads(text)


def test_every_accepted_advisory_does_not_affect_the_release() -> None:
    vex = document()

    assert vex["@context"] == OPENVEX
    assert vex["timestamp"] == "2026-10-08T03:00:00Z"
    assert vex["@id"] == (
        "https://github.com/Dennis-Otto/demo/releases/download/v1.3.0/demo.openvex.json"
    )
    statements = vex["statements"]
    assert [s["vulnerability"]["name"] for s in statements] == [
        "GHSA-g6cj-pr64-35w5",
        "GHSA-2gx3-rcp4-g85q",
    ]
    for statement in statements:
        assert statement["status"] == "not_affected"
        assert statement["products"] == [
            {
                "@id": "pkg:github/Dennis-Otto/demo@v1.3.0",
                "identifiers": {"purl": "pkg:generic/demo@1.3.0"},
            }
        ]


@pytest.mark.parametrize(
    ("repo", "tag", "version", "purl"),
    [
        # The version of the release, which its SBOMs name, without the v of its tag.
        ("Dennis-Otto/demo", "v1.3.0", None, "pkg:generic/demo@1.3.0"),
        ("Dennis-Otto/demo", "v2.0.0-beta.1", None, "pkg:generic/demo@2.0.0-beta.1"),
        # The version that the build gives, whatever the tag says.
        ("Dennis-Otto/demo", "demo-v1.3.0", "1.3.0", "pkg:generic/demo@1.3.0"),
        # Scanners name the release in lowercase.
        ("Dennis-Otto/Demo.App", "v1.0.0", None, "pkg:generic/demo.app@1.0.0"),
        ("o/r", "v1.0.0+build.7", None, "pkg:generic/r@1.0.0%2Bbuild.7"),
    ],
)
def test_the_release_is_the_product_that_scanners_name_from_its_sbom(
    repo: str, tag: str, version: str | None, purl: str
) -> None:
    # Grype names the root of an SBOM pkg:generic/<name>@<version>, as syft wrote it
    # in build-release.yml, and applies a statement only to the product of that name.
    text = openvex(repo, tag, "2026-10-08T03:00:00Z", ACCEPTED, version)
    assert text is not None
    for statement in json.loads(text)["statements"]:
        (product,) = statement["products"]
        assert product["@id"] == f"pkg:github/{repo}@{tag}"
        assert product["identifiers"] == {"purl": purl}


def test_the_reason_becomes_the_statement_of_its_impact() -> None:
    first, second = document()["statements"]

    assert (
        first["impact_statement"]
        == "cryptography 48.0.1: test-only dependency; not shipped."
    )
    # An entry without a reason still says why it is there.
    assert "osv-scanner.toml" in second["impact_statement"]


@pytest.mark.parametrize("accepted", ["", "# Nothing accepted.\n"])
def test_without_accepted_advisories_there_is_no_document(accepted: str) -> None:
    assert openvex("o/r", "v1.0.0", "2026-10-08T03:00:00Z", accepted) is None


def test_an_acceptance_that_ended_says_nothing_of_the_release() -> None:
    # OSV-Scanner reports an advisory again from the day of its ignoreUntil on, so the
    # release no longer says that it doesn't affect it.
    def accepted(*days: str) -> str:
        return "".join(
            f'[[IgnoredVulns]]\nid = "GHSA-{number}"\nignoreUntil = {day}\n'
            for number, day in enumerate(days, start=1)
        )

    def named(*days: str) -> list[str]:
        text = openvex("o/r", "v1.0.0", "2026-10-08T03:00:00Z", accepted(*days))
        assert text is not None
        return [s["vulnerability"]["name"] for s in json.loads(text)["statements"]]

    assert named("2026-10-08", "2026-10-09", "2026-10-10T00:00:00Z") == [
        "GHSA-2",
        "GHSA-3",
    ]
    ended = accepted("2026-10-07", "2026-10-08T12:00:00Z")
    assert openvex("o/r", "v1.0.0", "2026-10-08T03:00:00Z", ended) is None


def test_the_command_line_writes_the_document(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    accepted = tmp_path / "osv-scanner.toml"
    accepted.write_text(ACCEPTED, encoding="utf-8")
    arguments = ["vex", "Dennis-Otto/demo", "v1.3.0", "2026-10-08T03:00:00Z"]

    assert cli.main([*arguments, "--file", str(accepted)]) == 0
    assert json.loads(capsys.readouterr().out) == document()
    # The version of the build, which its SBOMs name.
    assert cli.main([*arguments, "--file", str(accepted), "--version", "1.3.0-rc"]) == 0
    (statement, _) = json.loads(capsys.readouterr().out)["statements"]
    assert statement["products"][0]["identifiers"] == {
        "purl": "pkg:generic/demo@1.3.0-rc"
    }

    # Without the file, nothing is written.
    assert cli.main([*arguments, "--file", str(tmp_path / "missing.toml")]) == 0
    assert capsys.readouterr().out == ""
