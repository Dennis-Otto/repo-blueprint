# A project writes about its releases between two marked lines of CONTRIBUTING.md

- Status: accepted
- Date: 2026-11-01

## Context

`## Releases` of `CONTRIBUTING.md` belongs to the blueprint, and each of its paragraphs is one line. issue-assistant, player-switch-for-autodarts and homedarts-for-autodarts each wrote a sentence of their own into its first paragraph, so every change of that paragraph in the blueprint conflicted in all three, and an update with a conflict waits for a person and stops the Rollout there.

One of those sentences only repaired another: player-switch-for-autodarts is a Node package that sets `PUBLISH_TO` to `none` in `.github/repository.project.toml`, but its guide said that a release "delivers it to npm", because `publish_to` follows the kind of project alone. `SECURITY.md`, the settings and the answers of the Best Practices said the same.

## Options

1. A file of the project, `.github/contributing.project.md`, that the guide links, as `AGENTS.md` links `.github/agents.project.md`. It can never conflict, but every repository gets a link to a page that is mostly empty, and a reader takes two clicks to the release guide that the sentence names.
2. An answer of Copier that holds the text. The guide stays one page and never differs from what the blueprint renders, but a sentence then lives in a YAML file, and a change of a word needs `copier update --data`.
3. Two marked lines in `## Releases`, as HTML comments. An update merges line by line, and the lines around the text never change, so it keeps the text; an empty part shows nothing on the page.
4. For the delivery, a sentence that hedges: "delivers it as `PUBLISH_TO` says". It is never wrong, and it tells nobody anything.

## Decision

Option 3, and an answer for the delivery.

- **The part** is what lies between the two lines of `PART_START` and `PART_END` (`RELEASES_START` and `RELEASES_END` since the amendment of 2026-11-28) in `blueprint/ownership.py`, which `template/CONTRIBUTING.md.jinja` writes at the end of `## Releases`. Not right after the first paragraph, where the sentences of the projects were: a merge that adds lines right after a line that both sides changed marks a conflict, even when both changed it the same, so the update that brings the part would have stopped the Rollout at issue-assistant. Tests run a real `copier update` on the guide: the update that brings the part to a repository with a sentence in the paragraph, and one that changes the paragraphs on both sides of a filled part.
- **The notice of [0092](0092-a-pull-request-hears-when-it-changes-a-file-of-the-blueprint.md) leaves the part alone.** The file stays on the list, as a change of any other line can conflict. The step of *lint* and the report of the PR coach read the diff of the file, and a change whose every line lies between the two marked lines isn't a change of a file of the blueprint, also with `BLUEPRINT_OWNERSHIP=fail`. A change of a marked line, or a diff that GitHub finds too long to show, still counts.
- **A sentence that holds for a whole kind goes into the template:** that repositories receive the release of an action as a Dependabot pull request is true of every action, so the guide of that kind says it, in the words of issue-assistant, whose update then merges without a conflict and leaves it no change of its own.
- **`publish_package`** is the answer for the delivery, as [0096](0096-a-package-answers-whether-it-publishes.md) decides: no makes `publish_to` `none`, and `PUBLISH_TO`, the guide, `SECURITY.md`, the answers of the Best Practices, `package.json` and the README of a new project all follow from it.

## Consequences

Existing repositories move their sentences once, in a pull request after the update that brings the marked lines; that change gets the notice, as it changes the paragraph, and the next ones don't. A project with `publish_package` no also drops `PUBLISH_TO` from `.github/repository.project.toml`, once `copier update --data publish_package=false` has set it.

A project can still damage the part, by deleting a marked line. The change then gets the notice like any other, and the next update leaves the deletion as it is.

The part is one place in one file, on purpose. A second one is a new line in `blueprint/ownership.py` and in this record, not a mechanism that any Markdown file can use.

## Amendment of 2026-11-28: a second part, about the checks

`## Checks` had no place for the text of a project, so paperless-sync and paperless-unified-search kept their paragraphs about the end-to-end tests right after the code block of the section, the line at which the blueprint then added a paragraph of its own: the update that brought it conflicted in both. That paragraph also said what `composer.json` requires, a file of the project that an update never writes, so it held only in a new app.

- **The second part** is what lies between `CHECKS_START` and `CHECKS_END` in `blueprint/ownership.py`, which `template/CONTRIBUTING.md.jinja` writes in `## Checks` between the paragraph about the hook and the one about the dev container, the one place of the section around which no repository of `.github/fleet.toml` wrote. Not right after the paragraph about the extensions, where the paragraphs of both Paperless apps are, nor at the end of the section, where issue-assistant has its own: lines that an update adds where a repository added its own conflict, as `downstream.py` showed for issue-assistant. `PARTS` lists both parts, and a diff gets no notice when each of its changed lines lies inside one of them; a diff that runs from one part across a line of the blueprint into the other still counts.
- **A sentence of the blueprint says only what is true in every repository.** Where a file of the project decides it, such as `composer.json`, `composer.lock`, `appinfo/info.xml`, `pyproject.toml` or `requirements-test.txt`, the sentence names that file instead of what a new project finds in it. Such a sentence changes in place, as one line, so that the update that rewords it merges.

Existing repositories move their own paragraphs about the checks into the part in a pull request of their own, after a release with the part has reached them; that move gets the notice once, as it changes lines of the blueprint's section.

## Amendment of 2026-12-06: six parts in `CONTRIBUTING.md` and `SUPPORT.md`

The update of v1.28.4 stopped at seven conflicts in five repositories ([#1245](https://github.com/Dennis-Otto/repo-blueprint/issues/1245)). Each came from a project's own lines right next to a line of the blueprint that the release changed: bullets after the last rule of `## Requirements for changes`, a reworded line of `SUPPORT.md`, a sentence after its paragraph about the issue assistant, and an entry of a project at the end of a list in `.github/zizmor.yml`.

- **Four more parts.** `CONTRIBUTING.md` gets one at the end of `## Requirements for changes` and one at the end of `## Website`; `SUPPORT.md` one below its first paragraphs, before `## What happens with your issue`, and one between the paragraph about the issue assistant and its list. `PARTS` in `blueprint/ownership.py` holds the pairs of each file, and a test fails when a start mark of the template has no pair there, so a new part can't miss the notice. The step of the check *lint* passes the diff of both files.
- **A blank line on each side of every part.** The requirements part sits after a blank line below the last bullet, where three repositories have bullets of their own: the blank line keeps a change of that bullet apart from the part. No part sits right next to a line that a repository of `.github/fleet.toml` wrote or changed, nor at the end of `SUPPORT.md`, where it would conflict in the update that brings it.
- **What is the same for a kind is the blueprint's.** `SUPPORT.md` says that a release ships the fix to the Nextcloud App Store where it does, and asks for what a bug report of a Nextcloud app, a GitHub Action or a Home Assistant integration needs, so that no app rewords those lines.
- **`.github/zizmor.yml` stays the blueprint's alone.** zizmor reads one configuration, so a part there would mean a second file or marks inside YAML lists. A workflow of the project accepts its own finding at its line with `# zizmor: ignore[<audit>]` and the reason, which the check *zizmor* already said. This covers ignores only; other configuration of an audit for a project would get an issue of its own.
- **No migration moves a project's lines.** The text is the project's, and only a person knows where it belongs: each repository moves its lines into the parts once, after the update that brings them.

## Amendment of 2026-12-22: parts in `SECURITY.md`, `GOVERNANCE.md` and `.gitignore`

A comparison of the files that the blueprint renders with those on `main` of the eight repositories that follow it found the lines that projects still write into them. homedarts-for-autodarts, issue-assistant, paperless-sync and paperless-unified-search each have sections of their own in `SECURITY.md`, about what a report is about and about their secrets, and each reworded the paragraph about the decisions in `GOVERNANCE.md` to say what they weigh. homedarts-for-autodarts, both Paperless apps and player-switch-for-autodarts added patterns at the end of `.gitignore`: every project makes files of its own, and `AGENTS.md` told them never to change that file here.

- **Three more parts, nine in all.** One at the end of `## Reporting a vulnerability` of `SECURITY.md`, one at the end of `## Decisions` of `GOVERNANCE.md` and one in `.gitignore`, whose two lines start with `#`. `marks()` in `blueprint/ownership.py` writes both kinds of comments, and the step of the check *lint* passes the diff of all five files.
- **No part where a repository has its lines today.** Each of the four wrote its sections right above `## How the project keeps itself secure` and its patterns at the end of `.gitignore`, so a part there would conflict in the update that brings it. In `.gitignore` the part comes before the patterns of the kind of project: a `!` in it takes back a pattern of every repository, such as `credentials*.json`, and none of the kind, such as `/dist/`, which no project keeps in Git.
- **`REUSE.toml` gets none.** REUSE reads a `REUSE.toml` in each folder, so files under another license have their own next to them, as [updates](../features/updates.md) says.

As before, no migration moves the lines of a project.
