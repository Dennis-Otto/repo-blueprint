### Performance

- **A large website is published a few minutes after a merge, not a quarter of an hour:** a push to `main` checks the accessibility of the pages that changed, as its pull request did, instead of opening every page again, and those that failed before until they pass. The run of each week still opens every page.
- **The pull request of a release and a change of a demo wait no longer for every page:** the version in the header no longer counts as a change of each page, and a stylesheet, a script or an accepted violation counts only for the pages that have it.
- **The newest Node, Python and PHP check `main` three times a week, not after every merge.** A change that only the newest version refuses shows two or three days later, no longer within the hour; `gh workflow run newest-node.yml`, `newest-python.yml` or `newest-php.yml` checks at once.
- **Fewer jobs wait for a runner:** a pull request takes none for the diagrams or the plan of the mutation tests when it changes nothing of them, and an entry of the changelog on `main` no longer starts the diagram bot.

### Bug fixes

- **A score of the mutation tests that drops opens its issue in a Nextcloud app too:** GitHub skipped the job of the issue in every weekly run of an app, whatever the score did.
- **A bot takes only an issue of its own:** the bots that keep an issue open, such as *Broken links in the documentation* or *Flaky tests*, no longer edit or close an issue of somebody else with the same title, and still find one that another bot or a maintainer opened.
- **The diagram bot no longer says that it passes again after it ran out of time,** and its issue closes with the second try that heals it, not a week later.
- **A long report of broken links fits into its issue,** where GitHub refused it and the run failed without one.
