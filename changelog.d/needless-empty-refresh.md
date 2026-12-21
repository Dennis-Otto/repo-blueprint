### Bug fixes

- **The empty commit of a weekly refresh of npm or Composer with nothing to bring needs nothing:** since `locks --refresh` builds the lock files of npm and Composer again from those of `main`, such a refresh is empty on a Monday after the last one merged, as that of pip-compile is, and the bot-health bot leaves its warning out of the issue *Renovate logs problems* and names it in the summary of its job instead, while no other line has its branch and no pull request of the branch is open.
