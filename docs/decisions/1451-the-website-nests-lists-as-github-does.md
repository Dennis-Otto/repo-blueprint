# The website nests lists as GitHub does

- Status: accepted, follows up [1117](1117-the-anchors-of-the-website-come-from-a-markdown-extension-of-the-blueprint.md)
- Date: 2026-12-22

## Context

GitHub counts a line to an item of a list from the column of the text of the item on: two columns after a `-`, three after `1.`. markdownlint asks for the same, two columns for a list in a list (MD007), and the pages of every repository are written so. Python-Markdown, which builds the websites with MkDocs and with Zensical, counts a line to an item only from four columns on. So the website of each repository showed a list in a list flat, on the level of the outer one, and a paragraph, a picture or a block of code of an item ended its list: the numbers after it began at 1 again, or the items after it became text.

The ten repositories have some 460 items of lists in lists, the most in the pages of promptline (247), homedarts-for-autodarts (86), the blueprint (47) and repo-pager (32). GitHub nests every one of them, and the website nested nearly none.

## Options

1. **Four columns in every page,** with `MD007` at `indent: 4`. GitHub reads four columns as well, and markdownlint can fix the marker of an item, so the fix bot could carry it into every repository. But it moves only the markers of lists of bullets: a list below `1.` stays as it is, since `MD007` leaves it out, and so do the paragraphs, the pictures and the code of an item, which end its list all the same. Every repository would get a red update and a commit across its pages, and every author would have to know a rule that GitHub doesn't have.
2. **`tab_length: 2` for Python-Markdown,** as the package mdx_truly_sane_lists sets it. It counts everywhere, not only in lists: a line indented by two columns becomes code.
3. **A hook of MkDocs that rewrites the Markdown.** Zensical runs no hooks (decisions [0146](0146-every-website-moves-to-zensical-before-the-maintenance-of-material-for-mkdocs-ends.md) and 1117).
4. **The Markdown extension of the blueprint,** `.github/github_anchors.py`, which both generators load already.

## Decision

Option 4. The extension gets a preprocessor, `GitHubLists`. It runs after those that take the blocks of code and of HTML out of the page, follows the items of the lists line by line as CommonMark describes them, and moves what is inside an item to the columns of Python-Markdown, four for each level. It adds an empty line where GitHub starts an item without one: right after a paragraph, and after an item further in. An admonition, a tab and a footnote, whose content is four columns further in, nest the same way. A line outside of every list stays as it is.

It stays in the file of the anchors, because a new file of Python in `.github/` needs an entry in the configuration of the tools of some repositories, and an update that brings one stops there ([1410](1410-downstream-is-a-required-check.md)).

`MD007` keeps its two columns, so no page changes and no check of a repository turns red.

## Consequences

- A page reads on the website as on GitHub, without an indentation of its own. Over the 876 pages of Markdown in the ten repositories, 85 come out otherwise, each as GitHub nests it: 74 had lost levels or items, and in 11 a picture, code or a paragraph moved into its item. In 6,000 random pages of nested lists with paragraphs, code and pictures, the levels and the texts of all items are those of markdown-it, a parser of CommonMark; before, 5,380 of these pages differed.
- A page that was written for Python-Markdown, with four columns, reads as before, since GitHub reads four as well.
- A list in a quote (`>`) and one inside a block of HTML stay as Python-Markdown reads them.
