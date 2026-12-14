### Bug fixes

- A pull request from a fork no longer waits silently when the branch bot can't bring it up to date because `main` changed a workflow, which GitHub lets no app write into a fork: the bot says so in one comment on the pull request, updated for each new head, and asks a maintainer to press *Update branch* or run `gh pr update-branch <number>`.
