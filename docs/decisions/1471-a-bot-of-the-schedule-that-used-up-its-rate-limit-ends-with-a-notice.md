# A bot of the schedule that used up its rate limit ends with a notice

- Status: accepted, amends [0136](0136-an-outage-of-github-starts-no-bot-failure.md)
- Date: 2026-12-23

## Context

[Decision 0136](0136-an-outage-of-github-starts-no-bot-failure.md) ends a bot with a notice when GitHub keeps failing, and leaves a refusal a failure. A used-up rate limit is a refusal: GitHub answers 403 or 429 for up to an hour, and a query of GraphQL or a command such as `gh pr list` names no status, only *API rate limit exceeded*. The bot waits once, when GitHub names a wait of 90 seconds at most, and fails then. The failed run mails the owner, who can do nothing about it but wait, and the bot-health bot opens an issue for it.

For a run of the schedule, the next one comes by itself and does the same work: the nightly look of the bot-health bot the next night, the branch bot six hours later. A run after an event, such as the end of a check, has no next one: what it left undone stays undone until something else happens to the pull request.

## Options

1. **Leave it:** each used-up rate limit mails, also where the next run of the schedule has done the work before anyone reads the mail.
2. **A notice after every event,** as in an outage: a pull request whose bot never ran would wait with nothing red anywhere.
3. **A notice for a run of the schedule alone,** and a failure after any other event.

## Decision

Option 3. `catches_up()` of `blueprint/outage.py` says whether a later run does what this one couldn't: always when GitHub failed, and after a used-up rate limit only where `GITHUB_EVENT_NAME` is `schedule`. The bots that sit out an outage ask it: the bot-health bot, with the issue of Renovate's problems, and the branch bot. Their notice is *The rate limit is used up*, with GitHub's answer. A check fails as before, on a schedule too, and so does a step in bash: those bots run after events, all but the step that tells a refused token of the branch bot from an outage.

## Consequences

A rate limit that is used up night after night no longer mails: the look of the bot-health bot stays green, and only the notice of its run and *couldn't look* in its table say so. That is the price of a quiet mailbox, and a limit that never recovers shows by the work that stays undone.
