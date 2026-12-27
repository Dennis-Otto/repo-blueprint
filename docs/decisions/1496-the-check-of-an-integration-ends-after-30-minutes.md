# The check of a Home Assistant integration ends after 30 minutes, measured against one with 7,600 tests

- Status: accepted, amends [1132](1132-each-check-ends-after-a-limit-measured-against-its-slowest-runs.md)
- Date: 2026-12-27

## Context

[1132](1132-each-check-ends-after-a-limit-measured-against-its-slowest-runs.md) measures the limit of each check against its slowest runs and measures it anew when a check comes near it. `check (home-assistant)` kept its 15 minutes.

Dennis-Otto/homedarts-for-autodarts, the largest repository of the kind, has come near them. In the night to 2026-12-27, the green runs of its pull requests took from 6:04 to 14:31 minutes, by the speed of their runner more than by what they checked: a release pull request took 12:38 at 02:17 UTC and 9:10 at 04:27. The first run of Dennis-Otto/homedarts-for-autodarts#1133 was cancelled at 15 minutes: all 7,589 tests of the integration had passed after 682 seconds, and the tests of the cards were passing. The check is required, so a cancelled run blocks the merge until the second try, which may meet a slow runner again.

## Options

1. **Make the checks faster.** The tests already run on every core. What each of them costs is work for the integration, which has begun with it, and it doesn't free a pull request from the slowest runner today.
2. **The tests of the cards in a job of their own,** next to `check (home-assistant)`. It shortens the wait by three minutes, but changes the required checks, the fix bot, the PR coach and the coverage report of every integration, most of which have no tests of cards, and `scripts/check.sh` still runs it as one.
3. **30 minutes,** as for a Node project ([1383](1383-the-checks-of-a-node-project-end-after-30-minutes.md)). About twice the slowest green run, and a hung run still ends long before GitHub's six hours.

## Decision

Option 3. `check (home-assistant)` ends after 30 minutes, with the measurement in the comment above the limit. *Run the checks* keeps no limit of its own below the job's.

## Consequences

- A slow runner no longer cancels the check of an integration that was passing.
- An integration with few tests gets the same limit, which a hung run alone reaches.
- When the check comes near 30 minutes again, option 2 is the next step rather than a higher limit.
