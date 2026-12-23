"""Tests of reference.py, which writes the reference pages of the website from
copier.yml, the workflows and the settings as code of the template, against the
blueprint itself and against repositories of a few files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from shared import load_yaml

import reference
from reference import Name, Question

ROOT = Path(__file__).parents[1]

COPIER = """\
_subdirectory: template

# After the first copy, these belong to the project.
_skip_if_exists:
  - /README.md
  - "/*.py"

# The name stands as it is in a docstring.
project_name:
  type: str
  help: The name of the project, such as "Demo"
  validator: >-
    [% if not project_name.strip() %]Name the project.[% elif '*/' in project_name %]Write it without */.[% endif %]

project_type:
  type: str
  help: The kind of project.
  choices:
    Python package (PyPI): python-package
    Repository without a build: generic

owner_of:
  type: yaml
  when: false
  default:
    account: Octo-Org

owner:
  type: str
  help: The owner
  default: "{= owner_of.account =}"
  validator: >-
    [% if owner != owner_of.account %]Only {= owner_of.account =} or {= owner =}.[% endif %]

python_package:
  type: str
  help: The package
  default: "{= project_name | lower | regex_replace('[^a-z0-9]+', '_') | trim('_') =}"
  when: "{= project_type == 'python-package' =}"

discussions:
  type: bool
  help: Use discussions
  default: true

# Derived from the answers.

stack:
  type: str
  when: false
  default: >-
    [%- if project_type == 'python-package' -%]python
    [%- else -%]generic[%- endif -%]
"""

RELEASE = """\
name: Release

# The release. It delivers where the repository variable PUBLISH_TO says. Nothing else.
# https://github.com/Dennis-Otto/repo-blueprint

on: push

env:
  WHERE: ${{ vars.PUBLISH_TO }}

jobs:
  release:
    environment:
      name: release
    steps:
      - env:
          KEY: ${{ secrets.APP_KEY }}
          TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: echo
  report:
    environment: reports
    steps:
      - run: echo ${{ secrets.APP_KEY }}
"""

LINT = """\
name: Lint

on: pull_request

jobs:
  lint:
    steps:
      - run: echo ${{ secrets.LOOSE_KEY }} ${{ vars.EXTRA }}
"""

SETTINGS = """\
[repository]
name = "demo"

[variables]
PUBLISH_TO = "{= publish_to =}"
[%- if release_app %]
APP_NAME = "{= release_app =}"
[%- endif %]
OTHER = "fixed"

[[rulesets]]
NOT_A_VARIABLE = "x"

[environments.release]
secrets = [{= (["APP_KEY"] if release_app else []) | map('to_json') | join(', ') =}]

[environments.issue-assistant]
secrets = ["AI_TOKEN"]
"""

ABOUT = {
    "PUBLISH_TO": "Where the release delivers. It follows the kind.",
    "APP_NAME": "The name of the app.",
    "OTHER": "Another variable.",
    "EXTRA": "A variable of your own.",
    "APP_KEY": "The key of the app.",
    "AI_TOKEN": "The token of the AI.",
    "LOOSE_KEY": "A secret of the repository.",
    "GITHUB_TOKEN": "The token of GitHub.",
}


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A blueprint of a few files, with the descriptions of its names."""
    write(
        tmp_path,
        {
            "copier.yml": COPIER,
            ".github/workflows/release.yml": RELEASE,
            ".github/workflows/lint.yml": LINT,
            ".github/workflows/ci-python.yml": "name: CI (python)\n",
            "template/.github/workflows/release.yml.jinja": "",
            "template/.github/workflows/ci.yml.jinja": "",
            "template/.github/workflows/[% if stack == 'python' %]lint.yml[% endif %].jinja": "",
            "template/.github/repository.toml.jinja": SETTINGS,
        },
    )
    monkeypatch.setattr(reference, "ABOUT", ABOUT)
    return tmp_path


# ---------------------------------------------------------------- the blueprint


def test_the_committed_pages_say_what_their_sources_say() -> None:
    written = reference.pages(ROOT)
    kinds = [
        path.relative_to(ROOT) for path in sorted((ROOT / reference.KINDS).glob("*.md"))
    ]
    assert len(kinds) == 20
    assert set(written) == {
        reference.QUESTIONS,
        reference.VARIABLES,
        reference.OWNED,
        *reference.READMES.values(),
        *kinds,
        reference.ROLLOUT,
    }
    assert reference.stale(ROOT, written) == [], (
        "python3 reference.py writes the reference pages anew"
    )


def test_the_registry_names_every_repository_that_follows_the_blueprint() -> None:
    registry = reference.fleet((ROOT / reference.FLEET).read_text(encoding="utf-8"))
    assert registry.owner == "Dennis-Otto"
    names = {item.name: item for item in registry.members}
    # player-switch-for-autodarts, the Chrome extension that follows it since 0.8.8.
    assert names["player-switch-for-autodarts"].kind == "chrome-extension"
    assert names["player-switch-for-autodarts"].canary
    # repo-pager, the first real repository of the Cloudflare Worker kind.
    assert names["repo-pager"].kind == "cloudflare-worker"
    assert names["repo-pager"].canary
    # Each canary with the answers of its repository, of its kind; and only these.
    answers = sorted(path.stem for path in (ROOT / "tests/answers").glob("*.yml"))
    assert answers == sorted(name for name, item in names.items() if item.canary)
    for name in answers:
        text = (ROOT / f"tests/answers/{name}.yml").read_text(encoding="utf-8")
        assert f"\nproject_type: {names[name].kind}\n" in text, name
        assert f"\nowner: {registry.owner}\n" in text, name
    # The kinds are those of copier.yml.
    choices = next(
        question.spec["choices"]
        for question in reference.questions(
            (ROOT / reference.COPIER).read_text(encoding="utf-8")
        )
        if question.name == "project_type"
    )
    assert reference.kinds_of(ROOT, registry) == sorted(choices.values())
    # The website shows the showcase of the README.
    for page, readme in (("index.md", "README.md"), ("index.de.md", "README.de.md")):
        text = (ROOT / "docs" / page).read_text(encoding="utf-8")
        assert f'--8<-- "{readme}:made-with"' in text


def test_every_variable_and_secret_of_the_blueprint_has_a_description() -> None:
    flows = [
        reference.workflow(path.name, path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / reference.WORKFLOWS).glob("*.yml"))
    ]
    settings = (ROOT / reference.SETTINGS).read_text(encoding="utf-8")
    found = reference.names_of(flows, settings)
    assert set(found) == set(reference.ABOUT)
    # The variables that the issue and the workflow comments name, and the release app.
    for name in (
        "ISSUE_ASSISTANT_AI",
        "UPSTREAM_AUTOMERGE",
        "ANTHROPIC_API_KEY",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "RELEASE_AUTOMATION_CLIENT_ID",
        "RELEASE_AUTOMATION_PRIVATE_KEY",
    ):
        assert name in found
    assert found["RELEASE_AUTOMATION_PRIVATE_KEY"].environments >= {"release"}
    assert found["CLAUDE_CODE_OAUTH_TOKEN"].listed


def test_every_question_of_the_blueprint_is_on_its_page() -> None:
    page = (ROOT / reference.QUESTIONS).read_text(encoding="utf-8")
    for question in reference.questions(
        (ROOT / reference.COPIER).read_text(encoding="utf-8")
    ):
        assert f"### `{question.name}`\n" in page
    assert "- `/README.md`\n" in page


def test_the_website_shows_the_reference_pages() -> None:
    config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    for path in (reference.QUESTIONS, reference.VARIABLES):
        assert path.relative_to("docs").as_posix() in config


# ---------------------------------------------------------------- Markdown


def test_text_shows_as_it_is() -> None:
    assert reference.plain("a_b *c* [d] `e` | <f> \\") == (
        "a\\_b \\*c\\* \\[d\\] \\`e\\` \\| &lt;f> \\\\"
    )
    # An address is code, without the punctuation of the sentence after it.
    assert reference.plain("Such as https://octo.example/a_b/, or none.") == (
        "Such as `https://octo.example/a_b/`, or none."
    )
    assert reference.prose("run `copier update` for *all*") == (
        "run `copier update` for \\*all\\*"
    )
    assert reference.code("a`b") == "``a`b``"
    assert reference.code("`a") == "`` `a ``"
    assert reference.code("plain") == "`plain`"
    assert reference.anchor("PUBLISH_TO") == "publish_to"
    assert reference.sentence("The kind") == "The kind."
    assert reference.sentence("Iv23li…") == "Iv23li…"
    assert reference.listed(["a"]) == "a"
    assert reference.listed(["a", "b", "c"]) == "a, b and c"


# ---------------------------------------------------------------- comments


def test_comments_become_paragraphs_without_their_addresses() -> None:
    lines = [
        "name: X",
        "",
        "# One line",
        "# and the next.",
        "#",
        "# A second one.",
        "# https://github.com/Dennis-Otto/repo-blueprint",
        "key: value",
        "  # Inside, about BETA. Not this one.",
        "  other: 1",
    ]
    assert reference.comment_above(lines, 7) == [
        "One line and the next.",
        "A second one.",
    ]
    assert reference.comment_above(lines, 0) == []
    assert reference.comment_above(lines, 1) == []
    assert reference.comments("\n".join(lines)) == [
        "One line and the next.",
        "A second one.",
        "Inside, about BETA. Not this one.",
    ]
    assert reference.paragraphs(["#", "# Text", "#"]) == ["Text"]


def test_the_sentences_that_name_a_variable() -> None:
    said = [
        "Where the variable BETA is true, betas come. BETAS are no BETA_X.",
        "Without `BETA`, none come. Other text.",
    ]
    assert reference.sentences_naming("BETA", said) == [
        "Where the variable BETA is true, betas come.",
        "Without `BETA`, none come.",
    ]
    assert reference.quoted("With BETA_X and BETA set to *on*.", "BETA") == (
        "With BETA\\_X and `BETA` set to \\*on\\*."
    )


# ---------------------------------------------------------------- the questions


def test_the_questions_with_their_comments_in_their_order() -> None:
    found = reference.questions(COPIER)
    assert [question.name for question in found] == [
        "project_name",
        "project_type",
        "owner_of",
        "owner",
        "python_package",
        "discussions",
        "stack",
    ]
    assert found[0].comment == ["The name stands as it is in a docstring."]
    assert found[0].asked
    assert not found[2].asked
    # A blank line parts a comment from the key below it.
    assert found[-1].comment == []
    assert reference.keys(COPIER)["_skip_if_exists"] == [
        "After the first copy, these belong to the project."
    ]


def test_a_value_of_the_template_shows_as_its_default_or_as_code() -> None:
    values: dict[str, Any] = {
        "owner_of": {"account": "Octo-Org", "id": 1},
        "x": "{= y =}",
    }
    assert reference.looked_up("owner_of.account", values) == "Octo-Org"
    assert reference.looked_up("owner_of.missing", values) is None
    assert reference.looked_up("owner_of.account.deeper", values) is None
    assert reference.looked_up("owner_of.id", values) is None
    assert reference.looked_up("x", values) is None
    assert reference.looked_up("x.y", values) is None
    assert reference.rendered(
        "Only {= owner_of.account =} or {= owner | lower =}, not *.", values
    ) == ("Only Octo-Org or `owner | lower`, not \\*.")
    assert reference.refusals(
        "[% if a %]Name it.[% elif b %]Not {= owner_of.account =}.[% endif %]", values
    ) == ("Name it. Not Octo-Org.")


def test_the_facts_of_a_question() -> None:
    assert reference.kind_of({"type": "str"}) == "text"
    assert reference.kind_of({}) == "text"
    assert reference.kind_of({"type": "bool"}) == "yes or no"
    assert reference.kind_of({"type": "float"}) == "float"
    assert reference.kind_of({"choices": {}}) == "one of the choices"
    assert reference.kind_of({"choices": {}, "multiselect": True}) == (
        "several of the choices"
    )
    assert reference.default_of({}) == ("none: Copier asks for it", None)
    assert reference.default_of({"default": True}) == ("yes", None)
    assert reference.default_of({"default": False}) == ("no", None)
    assert reference.default_of({"default": ""}) == ("empty", None)
    assert reference.default_of({"default": "MIT"}) == ("`MIT`", None)
    assert reference.default_of({"default": "{= owner =}"}) == (
        "`{= owner =}`, a template of Copier",
        None,
    )
    long = "[% if a %]" + "x" * 60 + "[% else %]y[% endif %]"
    assert reference.default_of({"default": long}) == (
        "a template of Copier, from the answers before it:",
        f"```text\n[% if a %]{'x' * 60}\n[% else %]y\n[% endif %]\n```",
    )
    assert reference.default_of({"default": {"account": "Octo", "id": "1"}}) == (
        "these values, as YAML:",
        "```yaml\naccount: Octo\nid: '1'\n```",
    )
    assert reference.when_of({}) == "always"
    assert reference.when_of({"when": "{= kind == 'a' =}"}) == (
        "only when `kind == 'a'`"
    )
    assert reference.when_of({"when": "kind"}) == "only when `kind`"


def test_a_choice_that_isnt_for_everyone_says_so_on_the_page() -> None:
    question = Question(
        "runner",
        {
            "type": "str",
            "choices": {
                "This repository": "self",
                "The owner's *own*": {
                    "value": "hub",
                    "validator": "[% if owner != a.name %]only for {= a.name =}[% endif %]",
                },
                "Anyone's": {"value": "mend"},
            },
        },
        [],
    )
    assert reference.question_section(question, {"a": {"name": "Octo"}}) == [
        "### `runner`",
        "",
        "- **Type:** one of the choices",
        "- **Asked:** always",
        "- **When Copier refuses `hub`, it says:** only for Octo",
        "- **Default:** none: Copier asks for it",
        "",
        "| Answer | What Copier shows |",
        "| --- | --- |",
        "| `self` | This repository |",
        "| `hub` | The owner's \\*own\\* |",
        "| `mend` | Anyone's |",
        "",
    ]


def test_a_section_of_a_question() -> None:
    question = Question(
        "license",
        {
            "type": "str",
            "help": "The license",
            "default": "[% if a %]" + "x" * 60 + "[% endif %]",
            "choices": {"MIT | the short one": "MIT"},
            "validator": "[% if not license %]Name one.[% endif %]",
        },
        ["Why it is asked."],
    )
    assert reference.question_section(question, {}) == [
        "### `license`",
        "",
        "The license.",
        "",
        "Why it is asked.",
        "",
        "- **Type:** one of the choices",
        "- **Asked:** always",
        "- **When Copier refuses an answer, it says:** Name one.",
        "- **Default:** a template of Copier, from the answers before it:",
        "",
        f"```text\n[% if a %]{'x' * 60}\n[% endif %]\n```",
        "",
        "| Answer | What Copier shows |",
        "| --- | --- |",
        "| `MIT` | MIT \\| the short one |",
        "",
    ]
    worked_out = Question("stack", {"type": "str", "when": False, "default": "x"}, [])
    assert reference.question_section(worked_out, {}) == [
        "### `stack`",
        "",
        "- **Type:** text",
        "- **Default:** `x`",
        "",
    ]


def described(page: str) -> str:
    """The description in the front matter of page, as MkDocs and Zensical read it:
    a mapping of YAML between two lines of three dashes at the start of the page."""
    assert page.startswith("---\n")
    front, end, _ = page[4:].partition("\n---\n")
    assert end
    meta = load_yaml(front)
    assert isinstance(meta, dict)
    assert set(meta) == {"description"}
    description = meta["description"]
    assert isinstance(description, str)
    return description


def test_the_page_of_the_questions() -> None:
    page = reference.questions_page(COPIER)
    assert described(page).startswith("Every question of the Copier template")
    assert "Copier asks these 5 questions" in page
    assert "- [`project_name`](#project_name): The name of the project" in page
    assert "- **When Copier refuses an answer, it says:** Name the project." in page
    assert "Write it without \\*/." in page
    assert "Only Octo-Org or `owner`." in page
    assert "- **Asked:** only when `project_type == 'python-package'`" in page
    asked, _, worked_out = page.partition("## The values that Copier works out")
    assert "### `stack`" in worked_out
    assert "### `owner_of`" in worked_out
    assert "### `stack`" not in asked
    assert "account: Octo-Org" in worked_out
    assert page.endswith(
        "## The files of a project\n\n"
        "After the first copy, these belong to the project.\n\n"
        "<details markdown>\n"
        "<summary>The 2 patterns of the files of a project</summary>\n\n"
        "- `/README.md`\n- `/*.py`\n\n</details>\n"
    )


# ---------------------------------------------------------------- the variables


def test_the_parts_of_a_workflow() -> None:
    flow = reference.workflow("release.yml", RELEASE)
    assert flow.title == "Release"
    assert set(flow.jobs) == {"release", "report"}
    empty = reference.workflow("empty.yml", "")
    assert (empty.title, dict(empty.jobs)) == ("empty.yml", {})
    assert list(reference.strings_of({"a": [{"b": 1}, "c"]})) == ["a", "b", "1", "c"]
    assert reference.environment_of({"environment": {"name": "release"}}) == "release"
    assert reference.environment_of({"environment": "pypi"}) == "pypi"
    assert reference.environment_of({}) is None
    # The reusable workflows of the issue assistant read the secrets that a job
    # passes them in the caller's environment issue-assistant.
    called = {
        "uses": "Dennis-Otto/issue-assistant/.github/workflows/"
        f"reusable-issue-assistant.yml@{'a' * 40} # v1.6.1"
    }
    assert reference.environment_of(called) == "issue-assistant"
    assert reference.environment_of({"uses": "./.github/workflows/x.yml"}) is None


def test_which_repositories_have_a_workflow() -> None:
    scope = reference.scopes(
        [
            "release.yml.jinja",
            "[% if stack == 'php' %]upstream.yml[% endif %].jinja",
            "ci.yml.jinja",
        ]
    )
    assert scope == {
        "release.yml": None,
        "upstream.yml": "stack == 'php'",
        "ci.yml": None,
    }
    assert reference.scope_of("release.yml", scope) == "every repository"
    assert reference.scope_of("upstream.yml", scope) == "where `stack == 'php'`"
    assert reference.scope_of("ci-python.yml", scope) == (
        "where `ci_workflow == 'python'`"
    )
    assert reference.scope_of("rollout.yml", scope) == "the blueprint alone"
    assert reference.scope_of("ci-python.yml", {}) == "the blueprint alone"


def test_the_settings_as_code_of_the_template() -> None:
    variables, secrets = reference.settings_of(SETTINGS)
    assert variables == {
        "PUBLISH_TO": '"{= publish_to =}"',
        "APP_NAME": '"{= release_app =}"',
        "OTHER": '"fixed"',
    }
    assert secrets == {"APP_KEY": ["release"], "AI_TOKEN": ["issue-assistant"]}


def test_every_name_with_its_workflows_environments_and_comments() -> None:
    flows = [
        reference.workflow("lint.yml", LINT),
        reference.workflow("release.yml", RELEASE),
    ]
    found = reference.names_of(flows, SETTINGS)
    assert set(found) == set(ABOUT)
    assert found["PUBLISH_TO"].kind == "vars"
    assert found["PUBLISH_TO"].workflows == ["release.yml"]
    assert found["PUBLISH_TO"].setting == '"{= publish_to =}"'
    assert found["PUBLISH_TO"].said == [
        ("release.yml", "It delivers where the repository variable PUBLISH_TO says.")
    ]
    # A name of the workflow's env, outside every job, has no environment.
    assert found["PUBLISH_TO"].environments == set()
    assert found["APP_KEY"].environments == {"release", "reports"}
    assert found["APP_KEY"].listed
    assert found["LOOSE_KEY"].environments == {None}
    assert not found["LOOSE_KEY"].listed
    assert found["AI_TOKEN"].workflows == []
    assert found["APP_NAME"].kind == "vars"


def test_a_name_that_starts_another_is_not_read_in_its_job() -> None:
    text = LINT.replace("secrets.LOOSE_KEY", "secrets.LOOSE_KEY_FILE")
    flow = reference.workflow(
        "lint.yml", text + "        env:\n          A: ${{ secrets.APP }}\n"
    )
    more = reference.workflow("release.yml", RELEASE.replace("APP_KEY", "APP_LONG"))

    found = reference.names_of([flow, more], "")

    assert found["APP"].environments == {None}
    assert found["APP_LONG"].environments == {"release", "reports"}


def test_who_sets_a_name() -> None:
    answers = ["publish_to", "release_app", "release_app_client_id"]
    assert reference.set_by(Name("GITHUB_TOKEN", "secrets"), answers) == (
        "GitHub, for every run of a workflow"
    )
    client = Name("ID", "vars", setting='"{= release_app_client_id =}"')
    assert reference.set_by(client, answers) == (
        "the settings as code: `.github/repository.toml` sets it, from"
        " [`release_app_client_id`](questions.md#release_app_client_id), and the"
        " settings bot applies it; `.github/repository.project.toml` can set another"
        " value"
    )
    fixed = reference.set_by(Name("FIXED", "vars", setting='"x"'), answers)
    assert fixed.startswith("the settings as code: `.github/repository.toml` sets it,")
    assert reference.set_by(Name("MINE", "vars"), answers).startswith(
        "you, where you want it: in `[variables]`"
    )
    assert reference.set_by(Name("KEY", "secrets", environments={None}), answers) == (
        "you, as a secret of the repository: `gh secret set KEY`"
    )
    one = Name("KEY", "secrets", environments={"release", None}, listed=True)
    assert reference.set_by(one, answers) == (
        "you, as a secret of the environment `release`, which only `main` may use:"
        " `gh secret set KEY --env release`, as the checklist shows"
    )
    two = Name("KEY", "secrets", environments={"release", "pypi"})
    assert reference.set_by(two, answers) == (
        "you, as a secret of the environments `pypi` and `release`, which only `main`"
        " may use: `gh secret set KEY --env pypi` and"
        " `gh secret set KEY --env release`"
    )
    # The prompt of gh reads one line, and a private key has several.
    key = Name("APP_PRIVATE_KEY", "secrets", environments={"signing"})
    assert "`gh secret set APP_PRIVATE_KEY --env signing < KEY_FILE`" in (
        reference.set_by(key, answers)
    )


def test_the_page_of_the_variables(repository: Path) -> None:
    page = reference.pages(repository)[reference.VARIABLES]
    # The description holds a colon and a space, which plain YAML reads as the start
    # of a second key: MkDocs then showed the front matter as a heading of the page,
    # and Zensical refused to build it.
    assert described(page).endswith(
        "settings as code set: what it does, who sets it and which workflows read it."
    )
    variables, _, secrets = page.partition("## Secrets")
    assert "- [`PUBLISH_TO`](#publish_to): Where the release delivers." in variables
    assert "### `EXTRA`" in variables
    assert "### `APP_KEY`" in secrets
    assert (
        "- **Read by:** [`release.yml`]"
        "(https://github.com/Dennis-Otto/repo-blueprint/blob/main/.github/workflows/"
        "release.yml) (Release, every repository)"
    ) in page
    assert "(Lint, where `stack == 'python'`)" in page
    assert "- **Read by:** no workflow" in page
    assert (
        "What the workflows say of it:\n\n- `release.yml`: It delivers where the"
        " repository variable `PUBLISH_TO` says.\n"
    ) in page
    assert page.endswith("\n")
    assert not page.endswith("\n\n")


def test_a_name_without_a_description_or_a_description_without_a_name(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    about = {key: value for key, value in ABOUT.items() if key != "EXTRA"}
    monkeypatch.setattr(reference, "ABOUT", {**about, "GONE": "Nothing uses it."})
    with pytest.raises(reference.PageError) as raised:
        reference.pages(repository)
    assert str(raised.value) == (
        "describe EXTRA in ABOUT of reference.py, which a workflow or the settings as"
        " code use; remove GONE from ABOUT of reference.py, which nothing uses"
    )


ASSISTANT_WORKFLOW = """\
name: Discussion assistant

# Answers new discussions. https://github.com/Dennis-Otto/issue-assistant

on: discussion

jobs:
  answer:
    steps:
      - env:
          KEY: ${{ secrets.NEW_AI_KEY }}
          EXTRA: ${{ vars.EXTRA }}
        run: echo
"""


def test_a_release_of_the_issue_assistant_needs_no_person(repository: Path) -> None:
    # A release of the assistant brings a workflow with a secret that ABOUT doesn't
    # know, and the sync writes the pages anew without a person.
    write(repository, {".github/workflows/discussion.yml": ASSISTANT_WORKFLOW})
    assert reference.workflow("discussion.yml", ASSISTANT_WORKFLOW).of_assistant
    assert not reference.workflow("release.yml", RELEASE).of_assistant
    page = reference.pages(repository)[reference.VARIABLES]
    described = reference.ASSISTANT_NAME.format(
        kind="secret", address=reference.ASSISTANT
    )
    assert f"### `NEW_AI_KEY`\n\n{described}\n" in page
    assert (
        "- [`NEW_AI_KEY`](#new_ai_key): A secret that the workflows of the [issue"
        " assistant](https://github.com/Dennis-Otto/issue-assistant) read, from a"
        " release of the assistant that the Issue assistant sync took over.\n"
    ) in page
    # A name that a workflow of the blueprint reads as well keeps its description.
    assert "### `EXTRA`\n\nA variable of your own.\n" in page
    variable = ASSISTANT_WORKFLOW.replace("secrets.NEW_AI_KEY", "vars.NEW_AI_MODE")
    write(repository, {".github/workflows/discussion.yml": variable})
    page = reference.pages(repository)[reference.VARIABLES]
    assert "### `NEW_AI_MODE`\n\nA variable that the workflows of the" in page


def test_only_the_workflows_of_the_assistant_may_bring_a_new_name(
    repository: Path,
) -> None:
    # The Lint workflow names the assistant inside a job, not in the comment at its top.
    lint = LINT.replace(
        "    steps:\n",
        "    steps:\n      # https://github.com/Dennis-Otto/issue-assistant\n",
    ).replace("vars.EXTRA", "vars.EXTRA }} ${{ secrets.NEW_AI_KEY")
    assert not reference.workflow("lint.yml", lint).of_assistant
    write(
        repository,
        {
            ".github/workflows/lint.yml": lint,
            ".github/workflows/discussion.yml": ASSISTANT_WORKFLOW,
        },
    )
    with pytest.raises(reference.PageError, match="describe NEW_AI_KEY in ABOUT"):
        reference.pages(repository)
    # So may the settings as code, whose names always need a description.
    write(
        repository,
        {
            ".github/workflows/lint.yml": LINT,
            "template/.github/repository.toml.jinja": SETTINGS
            + '\n[environments.discussions]\nsecrets = ["NEW_AI_KEY"]\n',
        },
    )
    with pytest.raises(reference.PageError, match="describe NEW_AI_KEY in ABOUT"):
        reference.pages(repository)


def test_a_release_of_the_assistant_may_drop_its_names(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = dict.fromkeys(reference.ASSISTANT_NAMES, "Of the assistant.")
    monkeypatch.setattr(reference, "ABOUT", {**ABOUT, **names})
    page = reference.pages(repository)[reference.VARIABLES]
    assert not any(f"`{name}`" in page for name in reference.ASSISTANT_NAMES)


def test_the_fix_bot_writes_the_pages_anew() -> None:
    from blueprint.coach import Catalog
    from blueprint.fixes import fixers

    catalog = Catalog.load(ROOT)
    step = "Tests, with every line and branch covered"
    entry = catalog.step(step)
    assert entry is not None
    assert "{python} reference.py" in entry.autofix
    assert (step, "{python} reference.py") in fixers(catalog, ROOT, None)


def test_the_names_of_the_assistant_are_those_of_its_workflows() -> None:
    assert set(reference.ABOUT) >= reference.ASSISTANT_NAMES
    text = (ROOT / reference.WORKFLOWS / "issue-assistant.yml").read_text(
        encoding="utf-8"
    )
    assert reference.workflow("issue-assistant.yml", text).of_assistant
    for name in reference.ASSISTANT_NAMES:
        assert f".{name}" in text


# ---------------------------------------------------------------- the command


def test_the_command_writes_the_pages_and_checks_them(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert reference.main(["--check"], repository) == 1
    assert capsys.readouterr().err == (
        "reference.py: docs/reference/questions.md differs from its sources;"
        " python3 reference.py writes it anew\n"
        "reference.py: docs/reference/variables.md differs from its sources;"
        " python3 reference.py writes it anew\n"
        "reference.py: template/.github/blueprint/owned.txt.jinja differs from its"
        " sources; python3 reference.py writes it anew\n"
    )
    assert reference.main([], repository) == 0
    assert capsys.readouterr().out == (
        "reference.py: wrote docs/reference/questions.md\n"
        "reference.py: wrote docs/reference/variables.md\n"
        "reference.py: wrote template/.github/blueprint/owned.txt.jinja\n"
    )
    written = (repository / reference.VARIABLES).read_bytes()
    assert b"\r" not in written
    assert reference.main([], repository) == 0
    assert (
        capsys.readouterr().out == "Every reference page says what its sources say.\n"
    )
    assert reference.main(["--check"], repository) == 0
    assert (
        capsys.readouterr().out == "Every reference page says what its sources say.\n"
    )
    (repository / reference.QUESTIONS).write_text("old\n", encoding="utf-8")
    assert reference.main(["--check"], repository) == 1
    assert "questions.md differs" in capsys.readouterr().err


def test_the_command_names_what_keeps_it_from_writing(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repository / "copier.yml").write_text("a: [\n", encoding="utf-8")
    assert reference.main([], repository) == 2
    assert capsys.readouterr().err.startswith("reference.py: ")
    (repository / "copier.yml").unlink()
    assert reference.main(["--check"], repository) == 2
    assert "copier.yml" in capsys.readouterr().err


# ---------------------------------------------------------------- the fleet

REGISTRY = """\
owner = "Octo-Org"

[[repository]]
name = "alpha"
kind = "generic"
rollout = 2
canary = true
title = "Alpha"
what = "a website"
pitch = "the pages of Alpha."
title_de = "Alpha"
what_de = "eine Website"
pitch_de = "die Seiten von Alpha."

[[repository]]
name = "beta.io"
kind = "node-package"
rollout = 1
canary = false
title = "Beta"
what = "a package"
pitch = "the code of Beta."
title_de = "Beta"
what_de = "ein Paket"
pitch_de = "der Code von Beta."
"""

ENTRY = {
    "name": "alpha",
    "kind": "generic",
    "rollout": 1,
    "canary": True,
    "title": "Alpha",
    "what": "a website",
    "pitch": "the pages of Alpha.",
    "title_de": "Alpha",
    "what_de": "eine Website",
    "pitch_de": "die Seiten von Alpha.",
}


def one(name: str, kind: str = "generic", canary: bool = True) -> reference.Member:
    return reference.member({**ENTRY, "name": name, "kind": kind, "canary": canary}, "")


def fleet_of(*members: reference.Member) -> reference.Fleet:
    return reference.Fleet("Octo-Org", members)


def test_the_registry_with_each_repository_in_its_order() -> None:
    registry = reference.fleet(REGISTRY)
    assert registry.owner == "Octo-Org"
    alpha, beta = registry.members
    assert alpha == reference.Member(
        name="alpha",
        kind="generic",
        rollout=2,
        canary=True,
        title={"en": "Alpha", "de": "Alpha"},
        what={"en": "a website", "de": "eine Website"},
        pitch={"en": "the pages of Alpha.", "de": "die Seiten von Alpha."},
    )
    assert (beta.name, beta.rollout, beta.canary) == ("beta.io", 1, False)
    assert registry.url(beta) == "https://github.com/Octo-Org/beta.io"
    assert registry.badge(alpha) == (
        "[![OpenSSF Scorecard]"
        "(https://api.scorecard.dev/projects/github.com/Octo-Org/alpha/badge)]"
        "(https://scorecard.dev/viewer/?uri=github.com/Octo-Org/alpha)"
    )
    assert registry.dashboard == "https://octo-org.github.io/repo-blueprint/dashboard/"


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("owner = [", "Invalid"),
        ("[[repository]]\nname = 'a'\n", "names no owner"),
        ("owner = 'a b'\n", "names no owner"),
        ("owner = 'o'\n", "names no [[repository]]"),
        ("owner = 'o'\nrepository = []\n", "names no [[repository]]"),
        ("owner = 'o'\nrepository = 'a'\n", "names no [[repository]]"),
        ("owner = 'o'\nrepository = [1]\n", "repository 1 is no table"),
        (
            REGISTRY.replace('name = "beta.io"', 'name = "alpha"'),
            "names a repository twice",
        ),
        (
            REGISTRY.replace("rollout = 1", "rollout = 2"),
            "the places in the Rollout are 1 to 2, each once",
        ),
        (
            REGISTRY.replace("rollout = 1", "rollout = 3"),
            "the places in the Rollout are 1 to 2, each once",
        ),
    ],
)
def test_a_registry_that_names_no_fleet(text: str, error: str) -> None:
    with pytest.raises(reference.PageError, match=re.escape(error)) as raised:
        reference.fleet(text)
    assert str(raised.value).startswith(".github/fleet.toml")


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"title": None}, "missing ['title'], unknown []"),
        ({"stars": 1}, "missing [], unknown ['stars']"),
        ({"rollout": True}, "rollout is no int of its own"),
        ({"rollout": 0}, "rollout is no int of its own"),
        ({"canary": 1}, "canary is no bool of its own"),
        ({"pitch_de": ""}, "pitch_de is no str of its own"),
        ({"name": "a/b"}, "'a/b' is no name of a repository"),
        ({"pitch": "the pages"}, "pitch and pitch_de end with a full stop"),
        ({"pitch_de": "die Seiten"}, "pitch and pitch_de end with a full stop"),
    ],
)
def test_a_repository_of_the_registry_with_every_field(
    change: dict[str, Any], error: str
) -> None:
    entry = {**ENTRY, **change}
    entry = {key: value for key, value in entry.items() if value is not None}
    with pytest.raises(reference.PageError, match=re.escape(error)) as raised:
        reference.member(entry, "here")
    assert str(raised.value).startswith("here")
    # A false canary is a canary of its own.
    assert not reference.member({**ENTRY, "canary": False}, "here").canary


def test_a_number_and_a_list_in_a_sentence() -> None:
    assert reference.count(2, "en") == "Two"
    assert reference.count(12, "en") == "Twelve"
    assert reference.count(6, "de") == "Sechs"
    assert reference.count(13, "de") == "13"
    assert reference.joined(["a"], "de") == "a"
    assert reference.joined(["a", "b"], "de") == "a und b"
    assert reference.joined(["a", "b", "c"], "en") == "a, b and c"


def test_the_showcase_of_the_readme() -> None:
    registry = reference.fleet(REGISTRY)
    assert reference.showcase(registry, "en") == (
        "Two public repositories follow the blueprint, each with code of its own and"
        " the checks and bots of the blueprint; every release of the blueprint"
        " reaches them as a pull request:\n"
        "\n"
        "- **[Alpha](https://github.com/Octo-Org/alpha)**, a website: the pages of"
        f" Alpha. {registry.badge(registry.members[0])}\n"
        "- **[Beta](https://github.com/Octo-Org/beta.io)**, a package: the code of"
        f" Beta. {registry.badge(registry.members[1])}\n"
        "\n"
        "[The dashboard](https://octo-org.github.io/repo-blueprint/dashboard/) shows"
        " each of them at a glance: the release of the blueprint it is on, its checks,"
        " its releases and its Scorecard.\n"
    )
    german = reference.showcase(registry, "de")
    assert german.startswith("Zwei öffentliche Repositorys folgen dem Blueprint,")
    assert "\n- **[Beta](https://github.com/Octo-Org/beta.io)**, ein Paket: der" in (
        german
    )
    assert "zeigt jedes davon auf einen Blick" in german
    # One repository, in the singular.
    alone = fleet_of(one("alpha"))
    assert reference.showcase(alone, "en").startswith(
        "One public repository follows the blueprint, with code of its own"
    )
    assert "reaches it as a pull request:\n" in reference.showcase(alone, "en")
    assert "shows it at a glance" in reference.showcase(alone, "en")
    assert reference.showcase(alone, "de").startswith(
        "Ein öffentliches Repository folgt dem Blueprint,"
    )
    assert "zeigt es auf einen Blick" in reference.showcase(alone, "de")
    # Many, by their number.
    many = fleet_of(*(one(f"r{index}") for index in range(13)))
    assert reference.showcase(many, "en").startswith("13 public repositories")
    assert reference.showcase(many, "en").count("\n- **[Alpha](") == 13


def test_the_real_repositories_of_a_kind() -> None:
    registry = fleet_of(
        one("alpha"),
        one("beta", "node-package", canary=False),
        one("gamma"),
        one("delta", "node-package"),
        one("epsilon", "container", canary=False),
    )
    # None of the kind: the Variants make one.
    assert reference.real_repositories(registry, "python-package", "en") == (
        reference.WORDS["en"]["none"] + "\n"
    )
    assert reference.real_repositories(registry, "python-package", "de").startswith(
        "Noch folgt kein öffentliches Repository dieser Art dem Blueprint."
    )
    # One, which no canary tries.
    assert reference.real_repositories(registry, "container", "en") == (
        "[Alpha](https://github.com/Octo-Org/epsilon) is made from the blueprint:"
        " the pages of Alpha.\n"
    )
    assert reference.real_repositories(registry, "container", "de") == (
        "[Alpha](https://github.com/Octo-Org/epsilon) ist aus dem Blueprint"
        " entstanden: die Seiten von Alpha.\n"
    )
    # Many, and the canaries among them.
    assert reference.real_repositories(registry, "generic", "en") == (
        "These public repositories of this kind are made from the blueprint:\n"
        "\n"
        "- **[Alpha](https://github.com/Octo-Org/alpha)**: the pages of Alpha.\n"
        "- **[Alpha](https://github.com/Octo-Org/gamma)**: the pages of Alpha.\n"
        "\n"
        "The Variants workflow tries every pull request of the blueprint that"
        " changes what the answers of Alpha and Alpha render on them, before it"
        " merges.\n"
    )
    german = reference.real_repositories(registry, "node-package", "de")
    assert german.startswith(
        "Diese öffentlichen Repositorys dieser Art sind aus dem Blueprint"
        " entstanden:\n\n- **[Alpha](https://github.com/Octo-Org/beta)**: die Seiten"
    )
    assert german.endswith(
        "\n\nDer Workflow Variants probiert jeden Pull Request des Blueprints, der"
        " ändert, was die Antworten von Alpha rendern, mit ihnen aus, bevor er"
        " gemergt wird.\n"
    )


def test_a_part_between_its_marks() -> None:
    marks = reference.snippet("made-with")
    assert marks == (
        "<!-- --8<-- [start:made-with] -->\n",
        "<!-- --8<-- [end:made-with] -->\n",
    )
    text = f"# A\n\n{marks[0]}\nold\n\n{marks[1]}\nend\n"
    assert reference.with_part(text, marks, "\nnew\n\n", Path("README.md")) == (
        f"# A\n\n{marks[0]}\nnew\n\n{marks[1]}\nend\n"
    )
    for broken in (f"# A\n{marks[0]}old\n", f"# A\n{marks[1]}old\n", "# A\n"):
        with pytest.raises(reference.PageError) as raised:
            reference.with_part(broken, marks, "new\n", Path("docs/a.md"))
        assert str(raised.value) == (
            "docs/a.md has no part between <!-- --8<-- [start:made-with] -->"
            " and <!-- --8<-- [end:made-with] -->"
        )


def test_the_order_of_the_rollout() -> None:
    registry = reference.fleet(REGISTRY)
    text = "env:\n          ORDER: old names\n          TAG: v1\n"
    assert reference.rollout_order(text, registry) == (
        "env:\n          ORDER: beta.io alpha\n          TAG: v1\n"
    )
    for broken in ("env:\n", text + text, "  ORDER: old\n"):
        with pytest.raises(reference.PageError, match="no one line ORDER:"):
            reference.rollout_order(broken, registry)


def fleet_repository(root: Path) -> None:
    """A blueprint with a registry and every file that names its repositories."""
    readme = "# R\n\n{}\nold\n\n{}\n## More\n"
    page = "## A\n\n{}\nold\n{}\nHow\n"
    files = {
        ".github/fleet.toml": REGISTRY,
        "README.md": readme.format(*reference.snippet("made-with")),
        "README.de.md": readme.format(*reference.snippet("made-with")),
        ".github/workflows/rollout.yml": "env:\n          ORDER: old\n",
    }
    for kind in ("generic", "node-package", "python-package"):
        for suffix in (".md", ".de.md"):
            text = page.format(*reference.snippet("real-repository"))
            files[f"docs/kinds/{kind}{suffix}"] = text
    write(root, files)


def test_the_files_that_name_the_repositories_of_the_registry(tmp_path: Path) -> None:
    # A copy of the blueprint without a registry has none.
    assert reference.fleet_pages(tmp_path) == {}
    fleet_repository(tmp_path)
    written = reference.fleet_pages(tmp_path)
    registry = reference.fleet(REGISTRY)
    assert written[Path("README.md")] == (
        "# R\n\n<!-- --8<-- [start:made-with] -->\n\n"
        + reference.showcase(registry, "en")
        + "\n<!-- --8<-- [end:made-with] -->\n\n## More\n"
    )
    assert reference.showcase(registry, "de") in written[Path("README.de.md")]
    assert written[Path("docs/kinds/node-package.md")] == (
        "## A\n\n<!-- --8<-- [start:real-repository] -->\n\n"
        + reference.real_repositories(registry, "node-package", "en")
        + "\n<!-- --8<-- [end:real-repository] -->\n\nHow\n"
    )
    assert "Noch folgt kein" in written[Path("docs/kinds/python-package.de.md")]
    assert written[reference.ROLLOUT] == "env:\n          ORDER: beta.io alpha\n"
    assert len(written) == 9
    # Written once, they say what the registry says.
    for path, text in written.items():
        (tmp_path / path).write_text(text, encoding="utf-8")
    assert reference.stale(tmp_path, reference.fleet_pages(tmp_path)) == []


def test_a_repository_of_a_kind_without_a_page(tmp_path: Path) -> None:
    fleet_repository(tmp_path)
    (tmp_path / "docs/kinds/node-package.md").unlink()
    with pytest.raises(reference.PageError) as raised:
        reference.fleet_pages(tmp_path)
    assert str(raised.value) == (
        ".github/fleet.toml: the kind node-package of beta.io has no page"
        " docs/kinds/node-package.md"
    )


def test_the_command_writes_the_files_of_the_registry(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet_repository(repository)
    assert reference.main([], repository) == 0
    out = capsys.readouterr().out
    assert "reference.py: wrote README.md\n" in out
    assert "reference.py: wrote .github/workflows/rollout.yml\n" in out
    assert reference.main(["--check"], repository) == 0
    # A registry that names no fleet stops it, as a page that it can't write.
    (repository / ".github/fleet.toml").write_text("owner = 'o'\n", encoding="utf-8")
    assert reference.main(["--check"], repository) == 2
    assert capsys.readouterr().err == (
        "reference.py: .github/fleet.toml names no [[repository]]\n"
    )
