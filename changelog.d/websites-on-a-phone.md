### Performance

- **Websites that load in half the time on a phone:** a page loads the index of its search only once the reader goes to the search, up to 720 KB less on every page, no font for a single arrow or check mark, and no script for enlarging pictures on a page without one.
- **Screenshots half as large, with the same pixels:** the build shows each PNG from 10 KB on as a WebP without loss. The repository and GitHub keep the PNG, so nothing changes for your scripts and the screenshot bot.

### Features

- **The search of a website finds the guide before the decision records:** the pages that a reader needs first, such as the installation, the guide and the questions and answers, come first, and the changelog, the page *Automation* and the decision records last. `search: boost:` in the front matter of a page sets its rank yourself.

### Bug fixes

- **Nothing jumps while a page of the website loads:** a picture with only a width, a JPEG and the picture for a phone in a `<picture>` have their place before they are there, and the text keeps its lines when Roboto takes the place of the font of the system.
- **Search engines get one address for the start page,** `https://owner.github.io/name/` in place of `…/name/index.html`, also in the sitemap and in the previews of a shared link.
- **A screen reader hears the name of the search** when its dialog opens on a phone.
