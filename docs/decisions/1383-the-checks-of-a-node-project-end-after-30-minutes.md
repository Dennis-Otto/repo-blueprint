# The checks of a Node project end after 30 minutes, measured against the end-to-end test of an Electron app

- Status: accepted, amends [1132](1132-each-check-ends-after-a-limit-measured-against-its-slowest-runs.md)
- Date: 2026-12-20

## Context

[1132](1132-each-check-ends-after-a-limit-measured-against-its-slowest-runs.md) measures the limit of each check against its slowest runs and measures it anew when a check comes near it. `check (node)` and `check (newest Node)` kept 15 minutes. In an Electron app they run the whole end-to-end test of the project in Electron, in the step *App* of `scripts/check.sh`, and it grows with each feature.

In Dennis-Otto/promptline, the one repository of the kind, green runs of `check (node)` took 3 minutes on 2026-12-05, 7 on 2026-12-10, 10.5 on 2026-12-15 and 11 to 14.7 on 2026-12-20. On that day, 12 of 50 attempts that ran to an end were cancelled at 15 minutes, each in *Run the checks* while the end-to-end test was still passing its steps, and passed when they ran again (Dennis-Otto/promptline#460). A slow runner takes about half as long again for the same steps: in one pair of attempts of the same commit, the unit tests took 6:29 against 4:07, and the step *App* ran past 8 minutes against 7:18.

## Options

1. **Make the checks faster.** The unit tests already run on every core; the end-to-end test is one Electron app that its steps drive one after the other, and its steps are those of the features of the project.
2. **The step *App* in a job of its own,** next to `check (node)`. It halves the time that a pull request waits, but changes the required checks, the fix bot, the PR coach and the coverage report of every Node project, and `scripts/check.sh` still runs it as one.
3. **30 minutes for both jobs.** About twice the slowest green run, room for the growth of a few weeks, and a hung run still ends long before GitHub's six hours.

## Decision

Option 3. `check (node)` and `check (newest Node)` end after 30 minutes, with the measurement in the comment above the limit. *Run the checks* keeps no limit of its own below the job's.

## Consequences

- A slow runner no longer cancels a check of an Electron app that was passing; the flaky-test bot no longer counts those runs.
- A Node project without an end-to-end test gets the same limit, which a hung run alone reaches.
- When the check comes near 30 minutes again, option 2 is the next step rather than a higher limit.
