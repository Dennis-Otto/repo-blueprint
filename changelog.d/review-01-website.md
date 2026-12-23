### Features

- **Websites by keyboard:** on a window narrower than 1,220 px, such as that of a laptop with the page enlarged to 125 %, the keyboard opens the menu, its sections and the way back, a screen reader hears whether each is open, and Escape closes it. Before, only a pointer opened the menu, and the keyboard stopped on every link of the closed one, out of sight.
- **Websites in Dutch, French and Spanish:** the switch between light and dark, the links of the footer and the 404 page speak these languages too.

### Changed

- **The accessibility check takes about half the time for each page,** and finds the same.
- **It looks into every fold of a page,** not only those of the page *Automation*, and measures at 320 px wide instead of 375, the narrowest phone and a page enlarged to 400 %, as WCAG 1.4.10 asks: a violation there that no check saw before now fails the check *docs*.

### Bug fixes

- **Websites:** a link in focus no longer hides behind the header when a reader goes back through a page with Shift and Tab, and a screen reader hears which table it is where a wide one takes the focus.
- **The PR coach:** the explanations of the checks *docs* and *zizmor* are short paragraphs and lists, those of the newest and the oldest PHP no longer ask you to push to `main`, and an explanation of your own in `.github/checks.project.toml` can have paragraphs and lists too.
- **The accessibility check:** the annotation of a page in a language with a region, such as `pt-BR`, lands on its Markdown, and an address with a stray `%`, such as `50%.png`, no longer holds the check for a minute until it fails.
