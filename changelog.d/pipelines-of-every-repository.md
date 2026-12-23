### Performance

- **A pull request of Renovate runs its checks when it can merge, not after every merge of another one:** Renovate builds its branch anew only for a conflict or a new version, and the branch bot brings it up to date in its turn, as any other. In the blueprint, 95 of 134 rounds of the checks of its updates in two weeks were for a state that never merged. An update that failed on an older `main` is built anew by the nightly look of the bot-health bot, once a day; tick the box for a rebase in its description to have it at once.
- **A new push starts its checks at once:** the check `installers` of an Electron app no longer waits for a runner in the run that the push cancelled, which held the new run up for minutes, up to 45.
- **Thousands of jobs less for the bots after the checks:** the fix bot and the dismissal of the accepted alerts take a runner only when a check of the pull request kept a fix or an alert of it is open. The PR coach, which runs anyway, looks for both.
