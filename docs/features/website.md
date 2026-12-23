# Website, diagrams and screenshots

The website of the documentation, and the diagrams and screenshots that keep themselves current.

## Website

The documentation in `docs/` as a website with search and a light and a dark theme, which follows the system until the reader picks one, in English and, with German pages such as `index.de.md` next to the English ones, in German:

- **Checked:** every pull request builds it strictly, on Linux, and so does `scripts/check.sh` on your machine once the tools of its preview are installed. After the build:
  - lychee checks every link and anchor, also those written in HTML, without the network.
  - `blueprint.py site-check` checks what the hooks of the website promise: a sitemap in every folder of pages, the 404 page, no page that loads more than 1,200 KB at once, and every picture of the Markdown on its page.
  - `scripts/check-site.sh` adds the checks of the project.
- **Published:** every change of `main` publishes the build of that check on GitHub Pages, with what a hook writes into `site/.well-known/`, with the fonts and scripts that it downloads kept in a cache for a week, signs its provenance, which `gh attestation verify` checks, and asks the published website for the home page of each language.
- **Pinned downloads:** the fonts, Roboto and Roboto Mono, come from `.github/mkdocs-blueprint-fonts.css`, not from the stylesheet of Google Fonts, which may change at any time, and only a website with a remaining `mermaid` block downloads the release of Mermaid that draws it; the build checks each of these files against its sha256 in `.github/mkdocs-blueprint-pins.toml`, as it downloads it and in the cache of the week, and fails on one that differs, and Renovate moves Mermaid together with its sha256.
- **Accessible,** as WCAG 2.2 AA asks: axe-core checks each page in both themes, at the width of a desktop and of a phone, where a page that scrolls sideways fails too.
  - It opens the pages that a pull request or a push to `main` changes, and every page each week. A page that leads to another address is checked as it shows before it leaves.
  - A new serious or critical violation fails the check, unless `.github/a11y-accepted.toml` accepts it with its reason.
- **Quick on a phone:**
  - Pictures load as the reader comes to them, and one of each theme only in its theme. A GIF with an MP4 beside it plays as that video.
  - Diagrams are pictures instead of Mermaid, and the release of Mermaid that draws a remaining `mermaid` block is pinned.
  - A picture that the README shows from `main` of its own repository, such as `https://github.com/OWNER/NAME/raw/main/screenshots/settings.png`, comes from the checkout, so that the pull request that adds a screenshot shows it on its website too. One that git doesn't track fails the build.
  - The index of the search, the largest file of a page, loads once the reader goes to the search, and nothing that a page needs only later, such as the script that enlarges a picture, holds up its first paint. The picture that shows first comes beside the stylesheets.
  - A PNG from 10 KB on shows as a WebP with the same pixels, about half as large, which the build makes and keeps in its cache. The repository and GitHub keep the PNG, so the screenshot bot has nothing more to do.
  - Nothing moves while a page loads: each picture has its place before it is there, also the one for a phone in a `<picture>`, and the text keeps its lines when Roboto takes the place of the font of the system.
- **Found:** a search on the website finds the pages that a reader needs first, such as the guide and the questions and answers, before the others, and the changelog and the decision records last; a page of the project changes its rank with `search: boost:` in its front matter. Search engines get one address for the start page of each language, that of its folder ([decision 1475](../decisions/1475-a-page-of-a-website-loads-first-what-its-reader-sees.md)).
- **By keyboard alone,** also on a narrow window, such as that of a laptop whose reader enlarges the page: the button of the menu, its sections and the way back take the focus and tell a screen reader whether they are open, Enter, the space bar and Escape work them, and what is in focus never hides in a closed menu or behind the header.
- **In the language of each page** for the search and search engines, with a description and the date of its newest file for each page, the full addresses of its languages, and a page without a translation kept from search engines.
- **Anchors as on GitHub:** a heading has the anchor that GitHub gives it on the page of the file, so that a link to it works in both places, in every language: a no-break space, which French puts before `?`, `!`, `:` and `;`, is dropped, two spaces make two hyphens, also around inline HTML such as `<br>`, and an emoji such as `:dart:` counts with its name. An id that a page gives a heading itself, `{#id}`, stays, and a repeated heading gets `_1`, `_2`, where GitHub writes `-1`, `-2`. The Markdown extension of `.github/github_anchors.py` hands the slugify of `toc` the text of each heading as GitHub reads it, and Zensical loads it as MkDocs does, which the strict build checks with a link of GitHub's form to [decision 1117](../decisions/1117-the-anchors-of-the-website-come-from-a-markdown-extension-of-the-blueprint.md#de-quoi-ai-je-besoin).
- **Lists as on GitHub:** a list in a list, and a paragraph, a picture or a block of code in an item, belong to the item from the column of its text on, two columns after a `-` and three after `1.`, as GitHub reads them and markdownlint asks for. Python-Markdown wants four: it showed the inner list on the level of the outer one, and ended the list at the paragraph. A list right after a line of text is a list as well. The same extension reads every page this way, so no page needs an indentation of its own for the website ([decision 1451](../decisions/1451-the-website-nests-lists-as-github-does.md)).
- **A preview for every link:** the home page of each language shows the designed `.github/social-preview.png` of the repository when a link to the website is shared in a chat or on a social network, the same picture that GitHub shows for a link to the repository; every other page shows a card with its own title, which Material draws in the CI, and `blueprint.py site-check` fails when a page names a picture of the website for its card that the website doesn't have.
- **A map for AI assistants,** `llms.txt` as [llmstxt.org](https://llmstxt.org/) asks for it, which the hooks write from the menu at every build: the name and the description of the website, a section for each part of the menu, and each page with its description and its page in every further language, never a decision record, which `blueprint.py site-check` and lychee check, with a `docs/llms.txt` of the project in its place.
- **Header and footer:** the badges stay on GitHub; a header that shows the version of the latest release, which the hooks read from git at the build, so that no page has the reader's browser ask the API of GitHub, which `blueprint.py site-check` checks, and a footer with links to the owner on GitHub, to their website with all of their projects and to GitHub Sponsors, as `.github/FUNDING.yml` names it, in the language of the page, unless `mkdocs.yml` sets `extra.social`.
- **A page *Automation*,** which the hooks write from `.github/workflows/` at every build, in English and German: every workflow in a fold of its own, which a link or the search opens, so that the page stays short on a phone, which `blueprint.py site-check` checks, with the comment at its top and what starts it, each schedule in words, the checks that `main` requires, and the environments and secrets that it uses, and a `docs/automation.md` of the project in its place.

**A wrong or an old address leads on:** the 404 page says that there is no page at the address, links to the home page of each language of the website and points to the search. The blueprint has its words in English, German, Dutch, French and Spanish; a website in another language gets them in English. The pages end in `.html`, so an address in the style of folders, such as `faq/` or `faq`, which most websites of MkDocs have and which people guess, leads on to `faq.html` when that is a page. A 404 page of the project's own, in an override of the theme, stays as it is.

More languages work the same way, such as `/de/`, `/nl/` and `/fr/` once `mkdocs.yml` names them: a page that one of them hasn't translated stays a copy of the English page that names no versions, whichever other language translated it; the report of a pull request links a changed page at its address, `nl/faq.html` for `docs/faq.nl.md`; and the hints at the spelling and the style leave out a page in a language that they can't read.

A page whose front matter isn't a mapping of YAML stops the build, such as a description with a colon and a space and no quotes: MkDocs would show it as text at the top of the page, and Zensical refuses the page.

**Steps that outlive the generator:** the page *Automation*, what the website does to each page, the sitemaps and `llms.txt` are steps of `blueprint.py`, not of MkDocs, so that the move to another generator keeps them ([decision 0166](../decisions/0166-the-steps-of-a-website-that-need-no-generator-are-steps-of-blueprint-py.md)). The hooks take them in every build, and a build with another generator takes them around it:

```sh
python3 .github/blueprint.py website automation build --site-name "My project" --repository https://github.com/owner/name --language en --language de
python3 .github/blueprint.py website pages site --site-url https://owner.github.io/name/ --repository https://github.com/owner/name
python3 .github/blueprint.py website finish site --site-url https://owner.github.io/name/ --nav mkdocs.yml
```

- **The first** writes the page *Automation* of each language and the pictures of its diagrams into `build`, a copy of `docs/` that the generator builds, never into `docs/` itself, and nothing where the project has its own `docs/automation.md`.
- **The second** fits every page of `site` as the hooks fit it: its pictures and videos, no badges, a description from its first paragraph unless its front matter has one, `noindex` where the front matter says so, the full addresses of its versions in other languages, the preview of the repository on the home page and the version of the latest release in the header. It fails on a picture that git doesn't track, and a second run changes nothing.
- **The third** takes every page whose head says `noindex` out of both sitemaps, copies the sitemap of a website in several languages into every folder of pages, and writes `llms.txt` from the menu of each language, unless the website has one.

With `--nav mkdocs.yml`, the menu comes from the `nav` of `mkdocs.yml`, with the file that its `INHERIT` names and the `nav_translations` of the i18n plugin, and the page *Automation* joins it as the hooks add it. In its place, `--menu menu.json` takes a menu of another source, which names the default language and, for each language, the name of the website, its `summary`, the `label` of a further language and its `items`: a page with its `title`, `url`, `address` and `description`, a section with its `title` and `children`:

```json
{
  "default": "en",
  "languages": {
    "en": {
      "name": "My project",
      "summary": "What it does",
      "items": [
        {"title": "Home", "url": "index.html", "address": "https://owner.github.io/name/", "description": "Where it starts"},
        {"title": "Guides", "children": [
          {"title": "Install", "url": "install.html", "address": "https://owner.github.io/name/install.html"}
        ]}
      ]
    },
    "de": {"name": "Mein Projekt", "label": "Deutsch", "items": []}
  }
}
```

**How:** MkDocs 1.6 with the Material theme; `mkdocs.yml`, `docs.yml`, `.github/mkdocs_blueprint.py`, `blueprint/website.py`, `.github/a11y/`.

**The move to Zensical:** Renovate holds the website below MkDocs 2 until every website moves to Zensical, before the maintenance of Material ends on 5 May 2027 ([decision 0146](../decisions/0146-every-website-moves-to-zensical-before-the-maintenance-of-material-for-mkdocs-ends.md)). A trial build measures the move ([decision 0160](../decisions/0160-a-trial-build-with-zensical-measures-the-move.md)): `bash scripts/zensical-trial.sh 0.1.6` builds a copy of the latest commit with that release of Zensical and the steps of `blueprint.py`, and sums up the warnings and what `site-check` finds, without touching the checkout.

## Diagrams that fix themselves

Every diagram as a picture that every reader sees, also in the GitHub app, the stores and e-mails, which draw no Mermaid: a Mermaid source in `docs/diagrams/`, drawn as an SVG for the light and one for the dark theme, which the website shows as well, in the theme that the reader switches to, so that a page with a diagram loads no Mermaid; the check *diagrams* draws the pictures anew in every pull request that changes a diagram or adds a `mermaid` block, and the diagram bot commits the sources and pictures onto its branch; on `main`, a pull request of the diagram bot fixes what is still missing and merges itself; `bash scripts/diagrams.sh --extract` turns the `mermaid` blocks of existing Markdown into sources and their pictures.

**How:** `scripts/diagrams.sh` with mermaid-cli, `lint.yml`, `after-checks.yml`, `diagrams.yml`.

The GitHub app, HACS, the Nextcloud App Store, PyPI and the e-mails of GitHub draw no Mermaid and show a `mermaid` block as code. So every diagram is a picture of its source, and the bots keep it that way without a person.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-the-diagrams-fix-themselves.dark.svg">
  <img src="../images/diagrams/how-the-diagrams-fix-themselves.svg" alt="How the diagrams fix themselves: A pull request that adds a mermaid block or changes a diagram, and Renovate with a new version of mermaid-cli, run the check diagrams, which draws the diagrams anew. On a branch of the repository, the diagram bot commits the sources and pictures onto the branch, and the checks run again; a fork keeps the failing check, which says the command. After the merge, and every week, main is drawn too: when a diagram is not yet a picture of its source, one pull request from bot/diagrams fixes it and merges itself. So every reader sees every diagram.">
</picture>

- **A pull request fixes itself:** when a pull request from a branch of the repository adds a `mermaid` block or changes a source, the check *diagrams* runs `bash scripts/diagrams.sh --extract`, and the diagram bot commits the sources and pictures it made onto the branch, as the release app, with a comment that names the pages it changed. The checks of that commit pass. The bot runs once a runner of After the checks is free, which can take a while when Actions has a queue, and says in a comment when it can't commit, such as without the private key of the release app. A pull request from a fork gets the failing check, whose summary lists the files and the command.
- **A warning before the push:** where Docker runs, `scripts/check.sh` names a source that a page shows and that the branch changed without its two pictures, by the merge base with the default branch, and says to run `bash scripts/diagrams.sh` before the push, so that the check *diagrams* passes at once and no second round of checks follows. Without Docker, it says that the bot draws them after the push. It only warns and fails nothing, and in a shallow clone or without the default branch it says nothing.
- **`main` fixes itself:** after every change of `main` that touches a diagram or adds a `mermaid` block, and every week, the Diagrams workflow draws every diagram of `main`. When something is missing, such as the blocks of a repository right after the update of the blueprint, it keeps one pull request from the branch `bot/diagrams` with the fix, which merges itself once every check passes, and closes it when `main` is fixed otherwise. A failed run opens an issue, which the weekly run closes once the bot passes again.
- **A new renderer draws anew:** Renovate keeps the image of mermaid-cli in `scripts/diagrams.sh` current; the check draws the pictures again on its branch, and the diagram bot commits them, so the update still merges on its own.
- **Nothing but diagrams:** the bot runs no code of a pull request. It commits only sources in `docs/diagrams/`, SVG pictures in `docs/images/diagrams/` and pages of Markdown, by plain paths, onto the very commit that the check drew, and only for a branch of the repository.

## Screenshots that renew themselves

The pictures of the project, renewed by a bot only when a change shows: after a change of what they show, after every release and every week, the screenshot bot runs `scripts/screenshots.sh` without secrets and keeps one pull request with the pictures that look different, which merges itself; a new repository starts with a script that renders the social preview and photographs its website and, by its kind, its integration in Home Assistant or its app in Nextcloud, each in Docker and in both themes.

**How:** `scripts/screenshots.sh`, `.github/screenshots-paths.txt`, `.github/screenshots.toml`, `screenshot-bot.yml`.

The pictures of a project, in its README, on its website and in the stores, show it as it was when someone last took them. The screenshot bot takes them again whenever what they show can have changed, and changes a file only when its pixels change.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-the-screenshots-renew-themselves.dark.svg">
  <img src="../images/diagrams/how-the-screenshots-renew-themselves.svg" alt="How the screenshots renew themselves: After a change of main that touches a file of .github/screenshots-paths.txt and every week, the plan of the screenshot bot starts a run by hand, and after every release but a beta the release bot starts one, as the branch bot and a person do; without scripts/screenshots.sh, the bot renders nothing. The runs by hand render one at a time, the newest main. Each shard that .github/screenshots.toml names renders its pictures of that commit side by side, without secrets, and each picture whose pixels stayed the same keeps its committed file. When pixels changed, the job collect puts the shards together, and when main changed none of these files while they rendered, one pull request from bot/screenshots holds the new pictures, the files that the settings name and the width and height that the pages name for the pictures, and merges itself once every check passes; when main looks as rendered, the bot closes it. When main changed one of them meanwhile, as when the pull request before merged, or when the pull request conflicts with main later, the bot renders main anew: by itself, or started by the branch bot. So every picture shows the project as it is.">
</picture>

- **A script turns it on:** every repository has the Screenshots workflow (`screenshot-bot.yml`), which renders nothing until the project has `scripts/screenshots.sh`. The script renders the pictures in place, wherever the documentation, the stores or the social preview take them from; a new repository starts with one that renders the social preview, `.github/social-preview.png`, and photographs what it makes, as the next point says. `.github/screenshots-paths.txt` lists the files whose change can change the pictures, as the paths of a workflow. Both belong to the project, so an update of the blueprint leaves them alone.
- **What a new repository photographs:** the home page of its website, which the script builds with the tools in `.venv-docs`. A Home Assistant integration also gets its page in a Home Assistant in Docker, set up by its config flow, and a Nextcloud app the app in the settings of a Nextcloud in Docker, with the app enabled.
  - Each picture comes as `docs/images/screenshots/<name>.png` in the light theme and `<name>.dark.png` in the dark one, for a `<picture>`.
  - The Chromium of the social preview's image takes it, with Playwright, hash-pinned in `.github/screenshots-browser-requirements.txt`, which Renovate moves together with the image.
  - The same code renders the same pixels: the server and the browser share a Docker network without a way out, the clock of the browser stands still, its window is 1280×800, and the letters have gray edges.
  - A project adds its own pictures to the function `shoot()`.
- **When it renders:** after a change of `main` that touches a file of the list, the script, the list or the settings, and once a week, its plan starts a run by hand, as the branch bot and a person do, and after every release, whose version a picture may show, its verification starts one ([decision 0173](../decisions/0173-only-a-run-that-published-a-release-starts-its-followers.md)). The runs by hand render one at a time, and one that waits gives way to a newer one, so a render that waited renders `main` as it is then. It runs the script without secrets, with a token that only reads, with Docker, with the whole history, so that the website shows the date of each page as published, and with the tools of the website in `.venv-docs`, as `CONTRIBUTING.md` sets them up, for a script that photographs its pages.
- **Settings:** without `.github/screenshots.toml`, one job renders every picture, and the bot takes only pictures. [The keys of that file](#the-keys-of-githubscreenshotstoml) render in shards, take further files and limit the hosts and the time. A key that the bot doesn't know, or a value that it can't take, fails the run, with what is wrong.
- **Only pixels count:** `blueprint.py screenshots keep` compares each picture that the script changed with the one of `main` by its pixels, frame by frame for an animation, and gives each one that looks the same its committed file back, so a new encoder, browser or runner changes no file. The time that each frame shows doesn't count, and a fully transparent pixel has no color.
- **What nobody sees is no change** ([decision 0169](../decisions/0169-what-nobody-sees-is-no-change-and-frames-point-at-what-changed.md)): a pixel counts as changed only when one of its colors lies more than 24 of 255 beyond the colors of the same place and its eight neighbors in the other picture, and the average of the three by three pixels around it more than 10 beyond the averages there.
  - No change: the shades that a GIF picks from its palette, and the edges of letters that a new browser draws in other shades or a pixel further.
  - A change: a moved button, another word, even a 6 for a 5, and another color.
  - What the threshold misses: a line one pixel wide that changes its shade by 30 of 255 or less, and a stroke that grows or moves by a pixel beside a stroke as dark, such as an I that becomes an l in a small font.
- **What changed, in red** ([decision 0131](../decisions/0131-keep-draws-the-difference-of-every-picture-with-frames-for-a-phone.md)): for each picture whose pixels changed while its size and frames stayed, `keep` also draws a picture of the difference, as a PNG at `diff/<path>`, such as `diff/docs/images/hero.webp.png`.
  - Each changed pixel is red over the new picture behind a thin veil, so that its text stays readable; for an animation, over the pair of frames with the most changed pixels.
  - A red frame around each place of change keeps even a change of a single pixel in sight when a phone shows the picture scaled down.
  - More than 12 frames become one around them all. When the frames together would cover more than a fifth of the picture, the table says *changed all over*, and the picture has no frame.
- **Before and after, in one picture** ([decision 0149](../decisions/0149-a-comparison-shows-the-place-of-a-change-before-and-after-of-one-frame.md)): beside the difference, `keep` writes a comparison at `comparison/<path>`. It shows the place of the change before and after, at the size of the pictures, with the same red frame around each change, side by side or one above the other, whichever a phone held upright shows larger. The table of the pull request names the frame of an animation, such as *changed, most in frame 12 of 25*.
- **For other tools:** `report.json` in the artifact of the run names each changed picture with `diff`, `comparison`, `frame`, `frames`, `pixels`, `box` and `all_over`, and under `unseen` each one whose pixels differ only so that nobody sees it. The visual checks of a repository can show these pictures instead of drawing their own, with `comparison()` of `blueprint/screenshots.py`. The pull request commits nothing of `diff/` or `comparison/`.

A picture of a difference, as the code of `keep` draws it: the dashboard of the repositories, and the same dashboard an hour later, after a workflow of one repository failed:

![The picture of the difference that keep draws of the dashboard of the repositories and of the dashboard an hour later, after a workflow of one repository failed: the whole dashboard in its own colors behind a thin veil, the changed pixels of its time and of the mark of the workflow in red, each place of change in a red frame that stays in sight when a phone shows the picture scaled down.](../images/screenshots-difference.png)

- **One pull request that merges itself:** when pixels changed, the bot keeps one pull request from `bot/screenshots`, *docs: update the screenshots*, as the release app, with a table of the pictures and the share of the pixels that changed in each. It merges itself once every check passes, and the bot closes it when `main` looks as rendered without it.
  - It gives way to a pull request or a release that is about to merge, for a day at most, and its auto-merge stays off once you turned it off ([decision 1476](../decisions/1476-a-bot-turns-auto-merge-on-once-and-new-pictures-give-way.md)).
  - When `main` changed one of its pictures or pages while they rendered, the bot leaves its branch as it is and renders `main` anew. When it conflicts with `main` later, the branch bot starts the bot, which builds it anew ([decision 0118](../decisions/0118-a-bot-whose-pull-request-conflicts-builds-it-anew-at-once.md)).
  - A changed social preview gets a reminder to upload it under **Settings → General → Social preview**.
  - Without the release app, the run warns and keeps the pictures as an artifact for three days.
- **Sizes that follow the pictures:** a page can name the width and the height of a picture, as `![Text](address){ width="660" height="788" }` in Markdown or `<img src="address" width="660" height="788">` in HTML, so that it doesn't shift while it loads. When a picture comes out at another size, the bot corrects those numbers in the same pull request, on the pages at the top of the repository and in `docs/`, and a table in the description names each correction.
  - A page that named the whole picture names the whole new one; any other keeps its width and gets the height of the new shape. A sharper file of the same shape changes nothing.
  - A width alone, a size in percent, an address of another repository and anything else in doubt stay as they are.
- **Nothing but pictures:** the job with the release app runs nothing of the script. It takes PNG, JPEG, GIF and WebP files whose content starts as their kind does, and the text of the files that the settings on `main` name, by plain paths, outside `.git` and the workflows.
  - It leaves out every other file that the script changed, which the description of the pull request names, a picture too whose name has other characters than letters, digits, dots, underscores and hyphens, such as `icon@2x.png`.
  - Of a picture, only the numbers of its header reach a page, so nothing of the script does.
  - A picture whose writing broke off fails the run with its path, and a failed run keeps an issue of the bot-health bot open until a run passes again.
- **On your machine:** `bash scripts/screenshots.sh`, then `python3 .github/blueprint.py screenshots restore`, which gives every picture that looks the same its committed file back, lists the others and corrects the sizes on the pages, as the bot does. It compares the pixels with Pillow, which `python3 -m pip install --require-hashes -r .github/screenshots-requirements.txt` installs.

### The keys of .github/screenshots.toml

The file belongs to the project ([decision 0120](../decisions/0120-the-screenshot-bot-renders-in-shards-takes-named-files-and-blocks-other-hosts.md), [decision 0124](../decisions/0124-the-wait-asks-each-host-on-its-own-port-and-a-project-limits-its-render.md)):

- **`shards`,** such as `["en-1", "en-2", "de-1", "de-2"]`, render side by side, each on a runner of its own with its name in `SCREENSHOTS_SHARD`, all of them the same commit. Each renders and deletes only its own pictures, and the job *collect* puts them together for the one pull request, which takes every shard or none.
- **`files`,** such as `["docs/demo/timeline.json"]`, are the files besides pictures that the script renders, by their exact paths outside `.git` and `.github`, as text in UTF-8: data that nothing runs, such as a recording that a page plays, never code, a manifest or a configuration.
- **`hosts`,** such as `["ghcr.io:443"]`, are the hosts that the jobs that render may reach besides those of their own steps. With them, Harden-Runner blocks every other one, and the job stops when it can't ([decision 0134](../decisions/0134-a-job-stops-when-harden-runner-doesnt-block.md)). Without them, it only records the traffic.
- **`skip_wait`,** such as `["launchpad.net:443"]`, leaves hosts of `hosts` out of the wait for Harden-Runner before the script runs: a host that often keeps a runner waiting, which the script needs only later and tries again by itself.
- **`timeout_minutes`,** such as `21`, is the time limit of the script, in whole minutes from 1 to 45, and 45 without it. At the limit, the script gets a SIGINT, about 7.5 seconds later a SIGTERM, and about 2.5 seconds later its end, so it has about ten seconds to stop its demo and say where it waited.
- **`failure_folder`,** such as `"tests/e2e/artifacts"`, is the folder that a failed shard keeps for a person to see, as the artifact `failed-render-<shard>-attempt-<attempt>` for seven days. The pull request never takes it.

### The blueprint's own pictures

After a release that changed what they show, as `.github/docs-pictures/paths.txt` lists it, and on demand, the Docs pictures workflow runs `scripts/docs-pictures.sh` and keeps one pull request from `bot/pictures`, *docs: renew the pictures*, in the same way.

- **The recording of `copier copy`:** VHS records the terminal in real time, so each run gives it other frames and colors. The tape therefore also takes a picture of each screen on which it waits, and the committed GIF and video stay while those pictures do ([decision 0145](../decisions/0145-the-recording-of-copier-copy-renews-itself-only-when-a-screen-changes.md)).
- **The dashboard,** as `dashboard.py` renders it from one day of its data in `.github/docs-pictures/dashboard.json`, so that the picture changes with the layout of the page and not with each run ([decision 0156](../decisions/0156-the-picture-of-the-dashboard-shows-a-day-of-fixed-data.md)).
- **Pages of GitHub that no longer change,** as a reader without an account sees them, in both themes: an update of the blueprint with its checks, the assets of a release and the comment of the PR coach.
- **The picture of a difference** above, with the code of `keep`, so that it shows what `keep` draws.
