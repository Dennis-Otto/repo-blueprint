# A website opens its menu by keyboard, and its check looks into folds and at 320 px

- Status: accepted, amends [0041](0041-every-website-is-accessible-and-quick-and-a-check-proves-it.md) and [0113](0113-the-accessibility-check-opens-every-page-as-a-phone-shows-it.md)
- Date: 2026-12-22

## Context

The documentation says that every website meets WCAG 2.2 AA, and axe-core finds nothing on them. axe-core reads a page as it shows; it presses no key, opens nothing and compares no two elements that lie over each other. A walk through the published websites with the keyboard alone, and a measure of all their 793 pages, found what it can't:

- **The menu of a narrow window belongs to the pointer.** Below 1,220 px, which a laptop of 1,366 px has as soon as its reader enlarges the page to 125 %, Material for MkDocs hides the menu in a drawer and opens it with a `<label>`, which takes no focus. The keyboard stopped on every link of the closed drawer instead, out of the window: 155 of 321 stops of one page (WCAG 2.1.1 and 2.4.7).
- **The header covers the focus.** A reader who goes back through a page with Shift and Tab has the browser scroll each link just to the upper edge of the window, behind the sticky header: 10 links of one page, 14 of another (WCAG 2.4.11).
- **A frame without a name.** The frame of a wide table takes the focus since [decision 0113](0113-the-accessibility-check-opens-every-page-as-a-phone-shows-it.md), and a screen reader read out nothing there.
- **Closed folds.** The check opened only the folds of the page of the automation. Twelve pages of the issue assistant have 92 others, whose text nothing read.
- **375 px.** Decision 0113 measured the width of a page at 375 px and named the gap to the 320 px of WCAG 1.4.10. None of the 793 pages scrolls sideways at 320 px.

A run of every page also took most of its time for nothing: axe-core was loaded twice into each page, opened a second one to put its results together, and wrote down each element that passes, which the check never reads.

## Options

1. Leave the theme as it is, and say on the website what the keyboard can't do.
2. Replace the menu of the theme with a template of the blueprint. It would be a clean one, and every update of the theme, and the move to Zensical ([decision 0146](0146-every-website-moves-to-zensical-before-the-maintenance-of-material-for-mkdocs-ends.md)), would have to carry it along.
3. Keep the markup of the theme, and give its labels what they lack with the script and the stylesheet that every website has.

## Decision

Option 3.

- **The buttons of the menu:** on a narrow window, the script `.github/mkdocs-blueprint.js` makes a button of each label that opens or closes a part of the menu, with its state for a screen reader. Enter and the space bar press it, and the focus moves into what opens and back to what opened it. Escape closes the menu, and so does a focus that leaves it. On a wide window, the labels stay as the theme has them.
- **What is closed takes no focus:** the stylesheet gives the closed drawer, each closed section and what lies under an open one `visibility: hidden`, once it has moved out of sight.
- **Room for the header:** whatever takes the focus in the text has a `scroll-margin-top` that clears the header and the button that leads back to the top. The anchors keep the margin of the theme, which the address and the table of contents follow.
- **The name of a frame** is the heading above its table, so it needs no words of the blueprint in any language.
- **The check opens every fold,** and its phone is 320 px wide, for axe-core and for the measure alike. It costs nothing more than 375 px did.
- **axe-core lists only the violations** and runs in the page itself. The violations are the same, in about a third of the time.
- **The tests of the check** press the keys in Chrome, on a page of the markup of the theme with the real script and stylesheet, so that a change of either that loses the keyboard fails.

## Consequences

- A reader who works with the keyboard, or at a high zoom, reaches every page of a website from every other one.
- **No repository turns red through the update:** the new check passes on every page of the nine websites. A later page that overflows between 320 and 375 px, or has a violation in a fold, fails the pull request that brings it.
- The markup of the theme is a part of what the script relies on. A theme that names its parts otherwise loses the buttons without an error, and the menu then works as it did before; the move to Zensical takes a look at it.
- A fault that a page brings itself, such as a bar of its own that covers the focus, still goes unseen: the check presses no key on the pages.
