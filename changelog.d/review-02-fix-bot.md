### Performance

- The fix bot no longer holds a runner for up to a quarter of an hour while other checks of a pull request still run: it gives the runner back, and the job after the last check makes the commit, as early as before. In the blueprint's own repositories, that wait was more than all other bots after the checks took together.

### Bug fixes

- A pull request from a fork gets its second try as well: a test that fails at random, a check that Harden-Runner stopped and one that a late run cancelled run once more there too. The bots took the head of every fork for a replaced commit, and the run that a person approved for a second try already.
- The bots after the checks and the branch bot try again when the address of GitHub can't be looked up, and end with a notice when that lasts, instead of failing with a mail. So does the job that starts the branch bot.
- The diagram bot no longer fails, and tells you to draw the diagrams yourself, when the fix bot committed onto the branch a moment before, or when the name of the branch has a `#`.
- The issue *The fix bot fails on main* stays open after a job that ran out of time, which closed it as if the bot passed again.
- The weekly update of the blueprint asks GitHub again when it fails for a moment, and says so when the blueprint has no published release.
- A push to `main` that replaces another starts two runners less, which only found out that the older commit is no longer the head.
