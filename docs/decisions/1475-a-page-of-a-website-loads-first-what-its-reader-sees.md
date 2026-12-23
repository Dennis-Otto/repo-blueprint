# A page of a website loads first what its reader sees

- Status: accepted, amends [0041](0041-every-website-is-accessible-and-quick-and-a-check-proves-it.md), [0042](0042-each-language-of-a-website-searches-and-describes-itself.md) and [0058](0058-every-website-shows-the-pictures-of-its-diagrams.md)
- Date: 2026-12-23

## Context

[Decision 0058](0058-every-website-shows-the-pictures-of-its-diagrams.md) keeps a page below 1,200 KB. Lighthouse and a slow phone (1.6 Mbit/s, 150 ms) on the start page and the two longest pages of each of the nine websites showed what this weight is made of:

- **The index of the search is most of it.** Material for MkDocs asks for it as soon as its script runs, with a high priority: 120 to 380 KB of the 500 to 800 KB of a page, and 720 of the 1,150 KB of a page of the blueprint. The pictures and the fonts of the page wait for it, and few readers search. The website at the root of the address held it back already, with a script of its own.
- **Single signs load whole fonts.** One arrow or check mark in the text loads the files of Roboto for symbols and for mathematics, 20 and 41 KB.
- **The text moves.** When Roboto takes the place of the font of the system, the lines break anew: a layout shift of 0.14 to 0.18 on a phone, where 0.1 is still good. A picture whose Markdown names only its width, and the picture for a phone in a `<picture>`, had no place before they were there: 0.16 on the start page of homedarts, 0.4 on that of promptline.
- **Every page loads the lightbox,** its script in front of the first paint, also the pages without a picture.
- **A screenshot as a PNG is twice as large as it needs to be.** The 579 PNG that the websites show have 81 MB, and 36 MB as WebP without any loss.

A visitor who comes from a search engine or searches on the website had two more troubles. The search counts a word in a title a thousand times one in a text, so "install" on the website of paperless-sync found the titles of three decision records before the guide, and "firefox" on that of player-switch as well. And the start page named `…/index.html` as its canonical address, while everybody links to `…/`.

## Options

1. **A lower limit in the check of the weight.** It would fail nine websites for what the theme does.
2. **Change the theme:** no search on a phone, no lightbox, the fonts of the system. It is simple, and takes away what readers use.
3. **Let each part wait until the page needs it,** in the steps that fit a page to the website.

For the fonts, a page was measured on a slow phone in four ways. `font-display: optional` moves nothing, and shows Arial on the first page of every visitor, on a fast desktop as well. A preload of Roboto moves nothing either, and delays the first paint by a second. A font of the system with the width of Roboto keeps the first paint and moves 0.00 to 0.03.

For the picture at the top of a page, `<picture>` would load the right one at once and leave the switch of the scheme without effect, and a picture for each scheme waits until the stylesheets say which one shows.

For the pictures, the scripts of each repository could write WebP. GitHub shows them, but the stores and the bots that compare the pixels work with PNG, and every repository would have to change its script and its pages.

## Decision

Option 3, in `blueprint/website.py` and the hooks:

- **The search waits for the reader.** The script in the head of each page, which gave the search the index of the page's language, now holds the request back until the keyboard, a finger or the pointer reaches the search, or a page opens with the words of a search in its address. The request for the sitemaps, which Material wants for its language switch, never leaves: the switch names the right page already. With `navigation.instant`, which needs the sitemap, it does.
- **The search ranks the pages:** those that a reader needs first, such as `installation`, `guide` and `faq`, count twice, and the decision records, `changelog`, `automation`, `development` and `roadmap` come after every other page, their titles included. `search: boost:` in the front matter of a page wins.
- **Fonts:** one rule for each file, no files for symbols and mathematics, which the system has, and until Roboto is there, `Roboto Fallback`: Arial or Liberation Sans with the width and the height of Roboto. Consolas stands in for Roboto Mono the same way.
- **Pictures have their place,** also with only a width in the Markdown, as a JPEG, and in each `<source>`.
- **The picture that shows first comes beside the stylesheets:** the head of a page names the first pair of pictures for the two schemes, or the first picture of the first video, when it is among the first three pictures of the page, for the scheme of the system. A reader who switched the scheme loads one picture more. Past a `<picture>`, whose choice only the browser knows, it names nothing, and the first picture of any other video waits as every picture does.
- **A PNG from 10 KB on shows as a WebP without loss,** `NAME.png.webp` beside it. The build makes it with the Pillow of Material, beside its other work, and keeps it in `.cache` by the digest of the PNG. The repository keeps the PNG. A picture that moves, has 16 bits for a colour or a side above 16,383 pixels stays as it is.
- **The lightbox** loads at the end of the page, its stylesheet beside it, and on a page without a picture not at all.
- **Addresses:** the index of a folder has the address of the folder as its canonical one, in its languages, in the previews of a link and in the sitemap.
- **A name for the dialog of the search,** which Lighthouse found without one on every page.

The check of the weight still counts the index, which a reader who searches loads.

## Consequences

Lighthouse on a phone, over the start page and the two longest pages of each of the nine websites, before and after:

| | Before | After |
| --- | --- | --- |
| An inner page, the median and the largest | 604 KB, 1,096 KB | 276 KB, 420 KB |
| The start page of the blueprint | 1,236 KB | 322 KB |
| The largest part of an inner page shows after | 3.9 s | 2.5 s |
| The largest layout shift of a page | 0.28 | 0.04 |
| Accessibility | 96 or 97 | 100 |

A page that shows an animation stays the heaviest: the start page of homedarts has 1.5 MB.

The first search of a visit on a slow phone waits for the index, about two seconds on most websites, while the reader types; before, it was there by then on most visits. A build makes the WebP of all pictures the first time, 20 seconds more for the 346 of homedarts, and then only those of new ones.

The website at the root of the address keeps its own script that holds the index back; it does nothing more now and can go. The copies of the sitemap in every folder ([0042](0042-each-language-of-a-website-searches-and-describes-itself.md)) serve only `navigation.instant`.
