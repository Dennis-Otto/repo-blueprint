# The release bot waits for its app, and a push of a new repository is green

- Status: accepted, amends [0063](0063-every-bot-checks-for-the-release-app-before-its-token.md)
- Date: 2027-01-02

## Context

`blueprint.py create` pushes a new repository before its owner can have connected a release app to it. By [0063](0063-every-bot-checks-for-the-release-app-before-its-token.md), the release bot then warns and goes on with the token of the job, so that the release pull request still comes. In the first repository that waited for its app for a day, it never came: the settings as code don't let GitHub Actions open a pull request (`can_approve_pull_request_reviews = false`), and release-please ended with *GitHub Actions is not permitted to create or approve pull requests*. Every push to `main` was red, and each red run writes its owner an e-mail. The settings bot failed as well after each push that touched a workflow, as by 0063 it should, although `create` had just applied the settings itself.

Without the app, a release pull request would be of no use anyway: none of its checks start, and no release can come of it, as only the app may sign and push the tag.

## Options

1. **Let GitHub Actions open pull requests until the app is there:** every workflow that may write pull requests could then approve one as well, and the release pull request would still have no checks.
2. **Skip the whole Release workflow without the app:** a job that is skipped says nothing of what is missing, and an expression can't tell whether the private key is set.
3. **Keep the check of the app, and skip what only the app can do.**

## Decision

Option 3.

- **The release bot** opens, updates and merges nothing without the app. Its run names in one warning and in its summary what is missing and how to connect the app, and passes. The first release pull request takes up everything merged until then, since release-please reads the whole history from the last release.
- **The settings bot** warns after a push and still fails in its weekly run and when a person starts it, so that the bot-health bot keeps its issue open while the app is missing.
- **Every other bot** stays as 0063 has it.

## Consequences

The first pushes of a new repository are green where its code is, and say what is left to set up. A repository whose app went missing later hears of it from the weekly run of the settings bot, from the blueprint bot and from Renovate, no longer from a failed release.
