---
description: Every question of the Copier template of Repo Blueprint, with its default, when Copier asks it and the answers it refuses, the values worked out from the answers and the files that belong to a project.
---

# The questions of Copier

<!-- reference.py writes this page from copier.yml: change copier.yml and run python3 reference.py. -->

Copier asks these 27 questions when it copies the blueprint, in this order, and keeps the answers in `.copier-answers.yml`, so that `copier update` asks only a new question. `--data name=value` gives an answer without the question, also later: `uvx --from copier==9.19.1 copier update --defaults --vcs-ref=:current: --data name=value`, on a branch and merged in a pull request as [the FAQ](../faq.md) shows, changes an answer of an existing repository, and the defaults of Copier's [settings file](https://copier.readthedocs.io/en/stable/settings/) answer the questions that stay the same for all of your repositories, as [your own account](../own-account.md) shows. A default that is a template of Copier comes from the answers before it, in the delimiters of the blueprint: `{= … =}` for a value and `[% … %]` for a block.

- [`project_name`](#project_name): The name of the project, such as "Paperless Sync"
- [`project_slug`](#project_slug): The name of the repository; owner.github.io, such as dennis-otto.github.io, for the website of the owner itself
- [`description`](#description): One sentence that says what the project does
- [`project_type`](#project_type): The kind of project
- [`owner`](#owner): The GitHub account or organization of the repository, such as octo-org
- [`author`](#author): The maintainer, named in the license and the governance
- [`copyright`](#copyright): The copyright of the license, years and holder; several separated by semicolons
- [`license`](#license): The license
- [`python_package`](#python_package): The name of the Python package or module
- [`ha_domain`](#ha_domain): The domain of the integration in Home Assistant
- [`nextcloud_app_id`](#nextcloud_app_id): The id of the Nextcloud app, 32 characters at most
- [`nextcloud_namespace`](#nextcloud_namespace): The PHP namespace of the app, under OCA
- [`publish_package`](#publish_package): Publish the package on the registry of its kind, npm or PyPI, with every release; no for a package that nobody installs from there, such as a private one
- [`languages`](#languages): The languages of the code, which CodeQL analyzes (it has no PHP)
- [`discussions`](#discussions): Use GitHub Discussions for questions, ideas and the announcements of releases
- [`successor`](#successor): The owner has designated a successor through GitHub's account successor setting, who can take over the repository
- [`homepage`](#homepage): The website of the project; by default the one that the Docs workflow publishes on GitHub Pages; empty for none, which leaves GitHub Pages off
- [`topics`](#topics): The topics of the repository, separated by commas; up to 20, each of lowercase letters, digits and hyphens
- [`sponsor`](#sponsor): The GitHub Sponsors account of the sponsor button; empty for none
- [`release_app`](#release_app): The GitHub App of the owner that opens the release and update pull requests, by the name in its address (github.com/apps/NAME); empty to register one after the copy, as the checklist shows
- [`release_app_client_id`](#release_app_client_id): The Client ID of the release app, on its settings page, such as Iv23li…
- [`release_app_id`](#release_app_id): The App ID of the release app, the number on its settings page
- [`renovate_runner`](#renovate_runner): Who runs Renovate, which opens the updates of the dependencies
- [`issue_assistant_ai`](#issue_assistant_ai): Let an AI engine, Claude, analyze each new issue, with its token as a secret of the environment issue-assistant
- [`sample_code`](#sample_code): Start with sample code and tests; an existing repository that takes the blueprint answers no
- [`test_workflows`](#test_workflows): Other workflows of the repository that run tests, by their names and separated by commas, whose failed jobs the flaky-test bot runs once more, whose fixes the fix bot commits and whose runs of a replaced commit the bot for replaced commits cancels, though naming one doesn't make its check required; empty for none
- [`test_marker`](#test_marker): The text before the name of each test or step in the logs of the tests that pytest doesn't run, such as "Browser step:", by which the flaky-test bot names the test that failed; empty for none

## The questions

### `project_name`

The name of the project, such as "Paperless Sync".

The name and the description stand as they are in a docstring of Python, a comment of TypeScript and the CDATA of appinfo/info.xml, which """, \*/ and \]\]> would end, and a backslash would start an escape there; the other files escape them.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Name the project. Write the name without """, \*/, \]\]>, backslashes and line breaks, which would end or break the code that names it.
- **Default:** none: Copier asks for it

### `project_slug`

The name of the repository; owner.github.io, such as dennis-otto.github.io, for the website of the owner itself.

A name without such a letter, such as one in Japanese, gives no default: Copier asks with an empty line then. An empty default would be one that the validator refuses, at which Copier stops with every answer lost instead of asking.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Use lowercase letters, digits and hyphens, or the name of the website of an owner, such as dennis-otto.github.io. Rename an existing repository with another name first: GitHub leads its old address to the new one.
- **Default:** a template of Copier, from the answers before it:

```text
{= (latin_name | lower | regex_replace('[^a-z0-9]+', '-') | trim('-')) or UNSET =}
```

### `description`

One sentence that says what the project does.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Describe the project in one sentence. Write the description without """, \*/, \]\]>, backslashes and line breaks, which would end or break the code that quotes it.
- **Default:** none: Copier asks for it

### `project_type`

The kind of project.

- **Type:** one of the choices
- **Asked:** always
- **Default:** none: Copier asks for it

| Answer | What Copier shows |
| --- | --- |
| `home-assistant` | Home Assistant integration (Python, HACS) |
| `nextcloud-app` | Nextcloud app (PHP, App Store) |
| `github-action` | GitHub Action (Python, composite) |
| `python-package` | Python package (PyPI) |
| `node-package` | Node package (TypeScript, npm) |
| `chrome-extension` | Chrome extension (Manifest V3, Chrome Web Store) |
| `electron-app` | Electron app (TypeScript, installers for Windows, macOS and Linux) |
| `cloudflare-worker` | Cloudflare Worker (TypeScript, Workers Builds) |
| `container` | Container image (GHCR) |
| `generic` | Repository without a build (docs, configuration, scripts) |

### `owner`

The GitHub account or organization of the repository, such as octo-org.

No default: each owner names their account, or sets it once for all of their repositories in the defaults of Copier's settings file.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Name the GitHub account or organization of the repository, such as octo-org.
- **Default:** none: Copier asks for it

### `author`

The maintainer, named in the license and the governance.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Name the maintainer.
- **Default:** a template of Copier, from the answers before it:

```text
[% if owner == blueprint_owner.account %]{= blueprint_owner.author =}
[% else %]{= owner =}
[% endif %]
```

### `copyright`

The copyright of the license, years and holder; several separated by semicolons.

- **Type:** text
- **Asked:** always
- **Default:** `{= '%Y' | strftime =} {= author =}`, a template of Copier

### `license`

The license.

- **Type:** one of the choices
- **Asked:** always
- **Default:** a template of Copier, from the answers before it:

```text
[% if project_type == 'nextcloud-app' %]AGPL-3.0-or-later
[% else %]MIT
[% endif %]
```

| Answer | What Copier shows |
| --- | --- |
| `MIT` | MIT |
| `MIT-0` | MIT No Attribution (MIT-0), which the Nextcloud App Store doesn't take |
| `BSD-3-Clause` | BSD 3-Clause |
| `Apache-2.0` | Apache 2.0 |
| `GPL-3.0-or-later` | GPL 3.0 or later |
| `AGPL-3.0-or-later` | AGPL 3.0 or later |

### `python_package`

The name of the Python package or module.

A name of Python starts with a letter: py\_ before a slug that starts with a digit, such as py\_2fa\_helper for 2FA Helper, and before a word of Python, such as py\_import.

- **Type:** text
- **Asked:** only when `project_type in ['python-package', 'github-action', 'home-assistant']`
- **When Copier refuses an answer, it says:** Use lowercase letters, digits and underscores. Take another name, such as py\_`python_package`: `python_package` is a word of Python, which no code can import.
- **Default:** a template of Copier, from the answers before it:

```text
{= ('py_' if project_slug | regex_search('^[0-9]') or project_slug in python_keywords else '') ~ project_slug | replace('-', '_') =}
```

### `ha_domain`

The domain of the integration in Home Assistant.

- **Type:** text
- **Asked:** only when `project_type == 'home-assistant'`
- **When Copier refuses an answer, it says:** Use lowercase letters, digits and underscores. Take another domain, such as py\_`ha_domain`: `ha_domain` is a word of Python, which Home Assistant can't import.
- **Default:** `{= python_package =}`, a template of Copier

### `nextcloud_app_id`

The id of the Nextcloud app, 32 characters at most.

The App Store takes an id of 32 characters at most, from a lowercase letter to a letter or a digit, as the schema of appinfo/info.xml says: app\_ before a slug that starts with a digit or has one character only, such as app\_2fa\_helper.

- **Type:** text
- **Asked:** only when `project_type == 'nextcloud-app'`
- **When Copier refuses an answer, it says:** Use 2 to 32 lowercase letters, digits and underscores, from a letter to a letter or a digit, as the App Store takes them.
- **Default:** a template of Copier, from the answers before it:

```text
{= (('' if project_slug | regex_search('^[a-z][a-z0-9-]*[a-z0-9]$') else 'app_') ~ project_slug | replace('-', '_'))[:32] | trim('_') =}
```

### `nextcloud_namespace`

The PHP namespace of the app, under OCA.

Each word with a capital first letter, and its other letters as they are: PaperlessSync stays PaperlessSync and iCal Sync becomes ICalSync, where the filter title would lower the inner capitals; App before a name that starts with a digit; and the words of the repository for a name without a letter of English.

- **Type:** text
- **Asked:** only when `project_type == 'nextcloud-app'`
- **When Copier refuses an answer, it says:** Use a name of PHP in CamelCase, such as PaperlessSync or Files\_Sharing: a capital letter, then letters, digits and underscores.
- **Default:** a template of Copier, from the answers before it:

```text
[% for word in (latin_name | regex_replace('[^A-Za-z0-9]+', ' ')).split() or project_slug.split('-') %]
[% if loop.first and word | regex_search('^[0-9]') %]App
[% endif %]{= word[:1] | upper ~ word[1:] =}
[% endfor %]
```

### `publish_package`

Publish the package on the registry of its kind, npm or PyPI, with every release; no for a package that nobody installs from there, such as a private one.

A package goes to the registry of its kind, unless nobody installs it from there, such as a private one that only its releases carry. publish\_to follows this answer, and with it the variable PUBLISH\_TO and every document that speaks of the delivery (decision 0096).

- **Type:** yes or no
- **Asked:** only when `project_type in ['node-package', 'python-package']`
- **Default:** yes

### `languages`

The languages of the code, which CodeQL analyzes (it has no PHP).

- **Type:** several of the choices
- **Asked:** always
- **Default:** a template of Copier, from the answers before it:

```text
[%- if project_type in ['home-assistant', 'github-action', 'python-package'] -%][python]
[%- elif project_type in ['node-package', 'chrome-extension', 'electron-app', 'cloudflare-worker', 'nextcloud-app'] -%][javascript-typescript]
[%- else -%][]
[%- endif -%]
```

| Answer | What Copier shows |
| --- | --- |
| `python` | Python |
| `javascript-typescript` | JavaScript or TypeScript |
| `go` | Go |
| `java-kotlin` | Java or Kotlin |
| `ruby` | Ruby |
| `rust` | Rust |

### `discussions`

Use GitHub Discussions for questions, ideas and the announcements of releases.

- **Type:** yes or no
- **Asked:** always
- **Default:** yes

### `successor`

The owner has designated a successor through GitHub's account successor setting, who can take over the repository.

- **Type:** yes or no
- **Asked:** always
- **Default:** no

### `homepage`

The website of the project; by default the one that the Docs workflow publishes on GitHub Pages; empty for none, which leaves GitHub Pages off.

The website that the Docs workflow publishes on GitHub Pages, at the address that mkdocs.yml names: the README, the About box of the repository, the issue forms and the manifest of an integration or an app link it.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Name the address of the website, such as `https://octo-org.github.io/demo/`, or leave it empty.
- **Default:** a template of Copier, from the answers before it:

```text
https://{= owner | lower =}.github.io/
[% if project_slug != (owner | lower) ~ '.github.io' %]{= project_slug =}/
[% endif %]
```

### `topics`

The topics of the repository, separated by commas; up to 20, each of lowercase letters, digits and hyphens.

The topics of the repository on GitHub, with those of each kind by default: HACS lists an integration only with topics, and its check asks for them.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Separate up to 20 topics by commas, each of 50 characters at most, with lowercase letters, digits and hyphens, such as home-assistant. HACS lists an integration only with topics, and its check asks for them: name at least one, such as home-assistant.
- **Default:** a template of Copier, from the answers before it:

```text
[%- if project_type == 'home-assistant' -%]home-assistant, hacs, hacs-integration, home-assistant-integration, home-assistant-custom-component, homeassistant
[%- elif project_type == 'nextcloud-app' -%]nextcloud, nextcloud-app
[%- elif project_type == 'github-action' -%]github-actions, github-action
[%- elif project_type == 'python-package' -%]{= 'python, pypi' if publish_package else 'python' =}
[%- elif project_type == 'node-package' -%]{= 'typescript, nodejs, npm' if publish_package else 'typescript, nodejs' =}
[%- elif project_type == 'chrome-extension' -%]chrome-extension, browser-extension, manifest-v3
[%- elif project_type == 'electron-app' -%]electron, desktop-app, typescript
[%- elif project_type == 'cloudflare-worker' -%]cloudflare-workers, cloudflare, typescript
[%- elif project_type == 'container' -%]docker, container, ghcr
[%- endif -%]
```

### `sponsor`

The GitHub Sponsors account of the sponsor button; empty for none.

Empty for every other owner than the blueprint's: most have no page on GitHub Sponsors, whose address then leads to their profile, where nobody can give anything.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Name a GitHub account, or leave it empty.
- **Default:** a template of Copier, from the answers before it:

```text
[% if owner == blueprint_owner.account %]{= owner =}
[% endif %]
```

### `release_app`

The GitHub App of the owner that opens the release and update pull requests, by the name in its address (github.com/apps/NAME); empty to register one after the copy, as the checklist shows.

The GitHub App of the release and update pull requests, whose token starts their checks, signs the release tags and runs the bots. Empty for none yet: the checklist then points to app register, which registers one and names it in a pull request.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Name the app as its address does, github.com/apps/NAME, with lowercase letters, digits and hyphens, or leave it empty.
- **Default:** a template of Copier, from the answers before it:

```text
[% if owner == blueprint_owner.account %]{= blueprint_owner.release_app =}
[% endif %]
```

### `release_app_client_id`

The Client ID of the release app, on its settings page, such as Iv23li…

An app of another owner has no default for its two IDs, as with the name of the repository above: UNSET, which Copier knows from 9.11 on.

- **Type:** text
- **Asked:** only when `release_app != ''`
- **When Copier refuses an answer, it says:** Copy the Client ID from the settings page of the app, such as Iv23li…; the App ID is the number next to it.
- **Default:** a template of Copier, from the answers before it:

```text
[% if release_app == blueprint_owner.release_app %]{= blueprint_owner.release_app_client_id =}
[% elif release_app %]{= UNSET =}
[% endif %]
```

### `release_app_id`

The App ID of the release app, the number on its settings page.

- **Type:** text
- **Asked:** only when `release_app != ''`
- **When Copier refuses an answer, it says:** Copy the App ID, a number, from the settings page of the app.
- **Default:** a template of Copier, from the answers before it:

```text
[% if release_app == blueprint_owner.release_app %]{= blueprint_owner.release_app_id =}
[% elif release_app %]{= UNSET =}
[% endif %]
```

### `renovate_runner`

Who runs Renovate, which opens the updates of the dependencies.

Who runs Renovate, which opens the updates of the dependencies: a workflow of the repository itself, as the release app; the Mend Renovate app, which the owner installs; or the Renovate workflow of the blueprint, which runs it for every repository of the blueprint's owner and only for them. Each choice says for itself whom it isn't for, so that nobody can select it: Copier asks the validator of a question about an answer of --data and of an update, but not about a selected choice.

- **Type:** one of the choices
- **Asked:** always
- **When Copier refuses `self`, it says:** the workflow of the blueprint (hub) runs for every repository of Dennis-Otto already, and a second Renovate would fight it over the branches
- **When Copier refuses `mend`, it says:** the workflow of the blueprint (hub) runs for every repository of Dennis-Otto already, and a second Renovate would fight it over the branches
- **When Copier refuses `hub`, it says:** it runs only for the repositories of Dennis-Otto: take self or mend
- **Default:** a template of Copier, from the answers before it:

```text
[% if owner == blueprint_owner.account %]hub
[% else %]self
[% endif %]
```

| Answer | What Copier shows |
| --- | --- |
| `self` | A Renovate workflow in this repository, as the release app (self) |
| `mend` | The Mend Renovate app, which the owner installs (mend) |
| `hub` | The Renovate workflow of the blueprint, for the repositories of its owner (hub) |

### `issue_assistant_ai`

Let an AI engine, Claude, analyze each new issue, with its token as a secret of the environment issue-assistant.

The issue assistant labels the issues and answers its commands without AI; with AI, the engine of .github/issue-assistant/config.toml, Claude, also analyzes each new issue, with its secret in the environment issue-assistant, and the README of a new repository shows the badge of the issue assistant.

- **Type:** yes or no
- **Asked:** always
- **Default:** yes

### `sample_code`

Start with sample code and tests; an existing repository that takes the blueprint answers no.

A repository made from the sample answers no once its own code replaced the sample; the update then deletes those files, which docs/faq.md says how to take back.

- **Type:** yes or no
- **Asked:** always
- **Default:** yes

### `test_workflows`

Other workflows of the repository that run tests, by their names and separated by commas, whose failed jobs the flaky-test bot runs once more, whose fixes the fix bot commits and whose runs of a replaced commit the bot for replaced commits cancels, though naming one doesn't make its check required; empty for none.

The flaky-test bot and the fix bot watch the CI and Docker E2E of every repository; a repository whose other workflows run tests, such as visual tests, names them here.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Name each workflow as the name: line of its file does, with letters, digits, spaces and ( ) . \_ / - only, and separate them by commas.
- **Default:** empty

### `test_marker`

The text before the name of each test or step in the logs of the tests that pytest doesn't run, such as "Browser step:", by which the flaky-test bot names the test that failed; empty for none.

The flaky-test bot names the tests that pytest lists as failed in the log of a job. Other tests, such as the browser tests of a Docker E2E, write a line of their own as each test or step starts: the bot names the one that the log names last before the failure, and takes the first exception after that line as the error.

- **Type:** text
- **Asked:** always
- **When Copier refuses an answer, it says:** Write the text as the log writes it, with letters, digits, spaces and : ( ) . \_ / # > = - only, and at least one that isn't a space.
- **Default:** empty

## The values that Copier works out

Copier never asks these and doesn't keep them in `.copier-answers.yml`: the files of the template read them, and Copier works them out from the answers at every copy and update.

### `latin_name`

The name in the letters of English, which the names of a repository, of a package and of a namespace of PHP are made of: Müller gives Mueller and Café gives Cafe, where leaving out such a letter would tear the name apart. The last pair of the list takes away the accents that macOS writes after their letter. Never asked and not stored.

- **Type:** text
- **Default:** a template of Copier, from the answers before it:

```text
[%- set name = namespace(text=project_name) -%]
[%- for letters, latin in [
  ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ß', 'ss'),
  ('[ÀÁÂÃÅĀĂĄ]', 'A'), ('[àáâãåāăą]', 'a'), ('Æ', 'Ae'), ('æ', 'ae'), ('[ÇĆČ]', 'C'), ('[çćč]', 'c'),
  ('[ĎĐÐ]', 'D'), ('[ďđð]', 'd'), ('[ÈÉÊËĒĖĘĚ]', 'E'), ('[èéêëēėęě]', 'e'), ('Ğ', 'G'), ('ğ', 'g'),
  ('[ÌÍÎÏĪĮİ]', 'I'), ('[ìíîïīįı]', 'i'), ('Ł', 'L'), ('ł', 'l'), ('[ÑŃŇ]', 'N'), ('[ñńň]', 'n'),
  ('[ÒÓÔÕØŌŐ]', 'O'), ('[òóôõøōő]', 'o'), ('Œ', 'Oe'), ('œ', 'oe'), ('Ř', 'R'), ('ř', 'r'),
  ('[ŚŞŠȘ]', 'S'), ('[śşšș]', 's'), ('[ŢŤȚ]', 'T'), ('[ţťț]', 't'), ('Þ', 'Th'), ('þ', 'th'),
  ('[ÙÚÛŪŮŰ]', 'U'), ('[ùúûūůű]', 'u'), ('[ÝŸ]', 'Y'), ('[ýÿ]', 'y'), ('[ŹŻŽ]', 'Z'), ('[źżž]', 'z'),
  ('[\u0300-\u036f]', ''),
] -%]
[%- set name.text = name.text | regex_replace(letters, latin) -%]
[%- endfor -%] {= name.text =}
```

### `blueprint_owner`

The owner of this blueprint, whose own repositories keep its name and its release app as their defaults; every other owner names their own. A fork of the blueprint names its owner here. Never asked and not stored.

- **Type:** YAML
- **Default:** these values, as YAML:

```yaml
account: Dennis-Otto
author: Dennis Otto
release_app: dennis-otto-release-automation
release_app_client_id: Iv23liP9PIEHOV74AiIA
release_app_id: '4739928'
```

### `python_keywords`

The words of Python itself, which no code can import. Never asked and not stored.

- **Type:** YAML
- **Default:** `[and, as, assert, async, await, break, class, continue, def, del, elif, else, except, finally, for, from, global, if, import, in, is, lambda, nonlocal, not, or, pass, raise, return, try, while, with, yield]`

### `stack`

- **Type:** text
- **Default:** a template of Copier, from the answers before it:

```text
[%- if project_type == 'home-assistant' -%]home-assistant
[%- elif project_type == 'nextcloud-app' -%]php
[%- elif project_type in ['github-action', 'python-package'] -%]python
[%- elif project_type in ['node-package', 'chrome-extension', 'electron-app', 'cloudflare-worker'] -%]node
[%- elif project_type == 'container' -%]container
[%- else -%]generic
[%- endif -%]
```

### `publish_to`

- **Type:** text
- **Default:** a template of Copier, from the answers before it:

```text
[%- if project_type in ['node-package', 'python-package'] and not publish_package -%]none
[%- elif project_type == 'home-assistant' -%]hacs
[%- elif project_type == 'nextcloud-app' -%]nextcloud-appstore
[%- elif project_type == 'github-action' -%]github-action
[%- elif project_type == 'python-package' -%]pypi
[%- elif project_type == 'node-package' -%]npm
[%- elif project_type == 'chrome-extension' -%]chrome-web-store
[%- elif project_type == 'electron-app' -%]installers
[%- elif project_type == 'cloudflare-worker' -%]cloudflare-workers
[%- elif project_type == 'container' -%]ghcr
[%- else -%]none
[%- endif -%]
```

### `codeql_languages`

The languages CodeQL analyzes, besides the workflows; it has no PHP.

- **Type:** text
- **Default:** a template of Copier, from the answers before it:

```text
[%- set found = [] -%]
[%- for language in ['python', 'javascript-typescript', 'go', 'java-kotlin', 'ruby', 'rust'] if language in languages -%]
[%- set _ = found.append(language) -%]
[%- endfor -%] [{= (found + ['actions']) | join(', ') =}]
```

### `ci_workflow`

The workflow of the checks: the stack's, or one with the action's own test run.

- **Type:** text
- **Default:** a template of Copier, from the answers before it:

```text
[% if project_type == 'github-action' %]github-action
[% else %]{= stack =}
[% endif %]
```

### `python_version`

Home Assistant needs the newest Python; actions run on the runner's Python 3.12.

- **Type:** text
- **Default:** a template of Copier, from the answers before it:

```text
[% if stack == 'home-assistant' %]3.14
[% else %]3.12
[% endif %]
```

### `release_type`

How the release bot finds the version: Python and Node in their manifests, the others in version.txt, with the version in other files kept equal.

- **Type:** text
- **Default:** a template of Copier, from the answers before it:

```text
[%- if project_type == 'python-package' -%]python
[%- elif stack == 'node' -%]node
[%- else -%]simple
[%- endif -%]
```

### `schedule_slot`

The slot of the schedules of this repository, so that the scheduled workflows of the repositories of one owner don't all start in the same minute and wait for the same runners (decision 0083): includes/replace.jinja moves each weekly schedule of a workflow of the blueprint by as many days, and every one by 8 minutes for each. The blueprint keeps its own times, slot 0; a repository of .github/fleet.toml takes its place in the Rollout, so that each has a day of its own; any other one a slot from the hash of its name.

- **Type:** a number
- **Default:** a template of Copier, from the answers before it:

```text
[%- set fleet -%]
[% include ".github/fleet.toml" %]
[%- endset -%]
[%- set slot = namespace(value=((owner ~ '/' ~ project_slug) | hash('md5'))[:8] | int(base=16) % 28) -%]
[%- if owner == blueprint_owner.account and project_slug == 'repo-blueprint' -%]
[%- set slot.value = 0 -%]
[%- elif ('\nowner = "' ~ owner ~ '"\n') in fleet -%]
[%- for entry in fleet.split('[[repository]]')[1:] if ('\nname = "' ~ project_slug ~ '"\n') in entry -%]
[%- set slot.value = entry | regex_search('\nrollout = [0-9]+\n') | trim | replace('rollout = ', '') | int -%]
[%- endfor -%]
[%- endif -%] {= slot.value =}
```

## The files of a project

After the first copy, these belong to the project: an update never overwrites them. Renovate keeps the dependency manifests of the project current. The patterns follow .gitignore: those without a slash would match at any depth, so the files of the root start with one. template/AGENTS.md.jinja lists them for coding agents, and a test keeps both lists equal.

<details markdown>
<summary>The 65 patterns of the files of a project</summary>

- `/README.md`
- `/CHANGELOG.md`
- `/version.txt`
- `/.release-please-manifest.json`
- `/mkdocs.yml`
- `/docs/index.md`
- `/docs/security.md`
- `/docs/releases.md`
- `.github/issue-assistant/project.md`
- `.github/issue-assistant/config.project.toml`
- `.github/agents.project.md`
- `/docs/decisions`
- `.github/ISSUE_TEMPLATE/bug_report.yml`
- `.github/ISSUE_TEMPLATE/feature_request.yml`
- `.github/ISSUE_TEMPLATE/question.yml`
- `.github/ISSUE_TEMPLATE/config.yml`
- `.github/DISCUSSION_TEMPLATE/q-a.yml`
- `.github/DISCUSSION_TEMPLATE/ideas.yml`
- `.github/labels.toml`
- `.github/labeler.yml`
- `/.markdownlint.jsonc`
- `.github/cspell-words.txt`
- `.github/renovate.json5`
- `.github/renovate-accepted.json5`
- `.github/a11y-accepted.toml`
- `/osv-scanner.toml`
- `.github/findings.toml`
- `.github/dependency-review.yml`
- `.github/social-preview.html`
- `/scripts/screenshots.sh`
- `/scripts/release-assets.sh`
- `.github/screenshots-paths.txt`
- `.github/repository.project.toml`
- `.github/checks.project.toml`
- `.github/bestpractices.project.toml`
- `.github/workflows/action-test.yml`
- `/.lycheeignore`
- `/pyproject.toml`
- `/requirements-dev.in`
- `/requirements-dev.txt`
- `/requirements-test.in`
- `/requirements-test.txt`
- `/requirements-fuzz.in`
- `/requirements-fuzz.txt`
- `/fuzz`
- `/composer.json`
- `/composer.lock`
- `/package.json`
- `/package-lock.json`
- `/extension`
- `/store`
- `/electron-builder.yml`
- `/wrangler.jsonc`
- `/Dockerfile`
- `/action.yml`
- `/hacs.json`
- `/src`
- `/lib`
- `/app`
- `/appinfo`
- `/img`
- `/custom_components`
- `/tests`
- `/test`
- `/*.py`

</details>
