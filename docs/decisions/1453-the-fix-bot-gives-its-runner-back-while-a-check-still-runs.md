# The fix bot gives its runner back while a check still runs

- Status: accepted, amends [0107](0107-the-fix-bot-reads-every-workflow-of-its-list.md) and [0112](0112-the-fix-bot-leaves-a-commit-to-the-run-that-ends-last.md), amended by [1466](1466-a-runner-goes-to-what-can-still-change-a-merge.md), with which the job starts for a pull request only once the PR coach found that a check kept a fix
- Date: 2026-12-22

## Context

Since [decision 0112](0112-the-fix-bot-leaves-a-commit-to-the-run-that-ends-last.md), a job of the fix bot starts after the end of every run of a check that may keep a fix, however it ended, for the head of a pull request from a branch of the repository. The job after the run that ends last makes the one commit with every fix. The wait of up to a quarter of an hour from before stayed all the same, "as a second chance when GitHub starts no job after a run".

That second chance costs more than all other bots after the checks together. Over 700 runs of *After the checks* in three repositories on 21 and 22 December 2026, 99 jobs of the fix bot took 156 minutes of runners, 125 of them in the step that waits: eleven jobs took between 4 and 15 minutes each, while the other 88 ended within 45 seconds. All the jobs of the PR coach took 63 minutes. The runners are what the checks of ten repositories wait for on a busy day, and a wait that holds one makes the check that it waits for start later.

## Options

1. **Keep the wait.** It helps only when GitHub drops the event of a run, which none of these jobs showed.
2. **No wait at all on a branch.** GitHub's list of the runs of a commit can be some seconds behind the event that started the job. A job after the last run that still reads it as running would commit nothing, and no other job would follow.
3. **One more look after 30 seconds on a branch, and the wait as before where no job may follow.** The one look covers the list that is behind.
4. **Wait without a runner,** by a scheduled job or an environment with a timer. It needs a second workflow and delays every fix.

## Decision

Option 3. `fix collect` looks once more after 30 seconds when a run names its pull request, which GitHub does only for a branch of the repository, and then leaves the commit to the job after the next end. On a pull request from a fork, where a run that passes starts no job, and on `main`, where a weekly run that passes starts none, it waits up to a quarter of an hour as before. So does the command `/fix`, whose person waits for the answer.

The reasons of 0112 why no fix gets lost and none is committed twice hold without the wait, as they never counted on it.

## Consequences

A job of the fix bot on a branch ends within about a minute. A fix comes as early as before: with the job after the run that ends last, which starts at the moment that the waiting job looked for.

When GitHub starts no job after the last run, as it may in an outage, the fix stays in its artifact, and the PR coach names the command. The next push or a `/fix` brings it.
