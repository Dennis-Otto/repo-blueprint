# Every workflow pins Harden-Runner v2.24.0 at least, and a stop names the host that failed at both resolvers

- Status: accepted, amends [0088](0088-jobs-that-block-wait-for-their-hosts-and-try-again-when-they-hang.md), [0123](0123-harden-runner-v2-22-4-and-a-job-with-sudo-takes-githubs-dns-experiment-away.md) and [0171](0171-a-job-that-one-failed-lookup-stopped-says-so.md)
- Date: 2026-12-12

## Context

[Decision 0171](0171-a-job-that-one-failed-lookup-stopped-says-so.md) waited for a fix upstream: the agent of Harden-Runner took itself away again when a single lookup of a host that it allows failed at `dns.google`, and the step *Make sure that Harden-Runner blocks* stopped the job ([#1006](https://github.com/Dennis-Otto/repo-blueprint/issues/1006)). It promised that the release with the fix lands in every workflow at once, without waiting for Renovate's `minimumReleaseAge`.

Harden-Runner v2.24.0 (`a0aec960f8e7f7f2a0335a089fb53d28a4bedeab`) came out on 2 December 2026 and installs agent v0.18.2. When `dns.google` fails, that agent asks `cloudflare-dns.com`, for every way that `dns.google` can fail: an error of the connection, a status other than 200, an answer that doesn't parse and an answer without an address (`ResolveDomain` of `dnsproxy.go`). It also no longer looks up the `productionresultssa*.blob.core.windows.net` hosts one by one at the start (step-security/harden-runner#722). Ten days later, no workflow pinned it: every pin of the blueprint and of the seven repositories of `.github/fleet.toml` was still v2.23.0, Renovate's weekly window would have brought it on 14 December at the earliest, and `FIXED_RELEASES` of `tests/test_template.py` still held Harden-Runner at v2.22.4. The "at once" of decision 0171 was missed ([#1279](https://github.com/Dennis-Otto/repo-blueprint/issues/1279)).

From 17 November to 12 December 2026, the eight repositories had 86,589 workflow runs, on v2.22.4 or v2.23.0. The step stopped 43 jobs in them, 41 after a failed lookup. In 4 of those 41, `dns.google` answered with something that isn't JSON, and the line `Error resolving allowed domain` named no host, so the annotation said "a single lookup of a host that it allows failed". Agent v0.18.2 still writes that line with an error that begins with `dns.google`, even for the answer of `cloudflare-dns.com`, but before it returns, it writes `cloudflare-dns.com failed to resolve <host>: …`, which names the host.

## Options

1. **Wait for Renovate:** the pin would come a week or more after the fix, and nothing would keep a later change from going back below it.
2. **Pin v2.24.0 by hand in every workflow, and hold it there with `FIXED_RELEASES`,** as decision 0123 did for v2.22.4.
3. **Audit mode, `continue-on-error` on the step, a shorter wait, an exception for a host, or a step that installs the agent again:** each takes the block away or weakens the guard of [decision 0134](0134-a-job-stops-when-harden-runner-doesnt-block.md), whose option 3 stays rejected.

## Decision

Option 2.

- **The lowest version:** every workflow of the blueprint, and so of every kind of project, pins Harden-Runner `a0aec960f8e7f7f2a0335a089fb53d28a4bedeab # v2.24.0`, from 12 December 2026, ten days after its release. `FIXED_RELEASES` holds `step-security/harden-runner` at 2.24.0, with the reason, so that the test that checks every pin against it fails for a pin of v2.23.0 anywhere.
- **The annotation names the host and both resolvers.** When the log of the agent has a line `cloudflare-dns.com failed to resolve <host>:`, the step takes the host from the first such line and says that the lookup of that host failed at both of its resolvers. A line `dns.google failed to resolve … retrying with cloudflare-dns.com` alone doesn't count, because `cloudflare-dns.com` may have resolved that host (`cloudflare-dns.com resolved <host>`). The agent looks up the hosts one after the other and stops at the first that fails at both, so the first such line names it. Without that line, as with an older agent, the step keeps the words and the patterns of decision 0171, `resolve domain` and `name=`. It doesn't read the line `unable to resolve domain:`, which the agent writes asynchronously and which can come after `Reverted changes`, where the step stops waiting.
- **A stop after both resolvers failed stays a stop.** The job doesn't run without its block: the bots run it again, as decisions 0134 and [0141](0141-the-bot-health-bot-runs-every-bot-again-that-harden-runner-stopped.md) say, and its log goes to step-security/harden-runner#722.
- **The caller of the issue assistant follows one release later.** `.github/workflows/issue-assistant.yml`, and its copy in every kind of project, comes from the template of the issue assistant at the release that it pins. The check of the issue assistant in the Lint workflow keeps it equal to that template, apart from the refs of actions. That template takes the guard script of the blueprint only after a release of the blueprint has reached the issue assistant and the issue assistant has released, and the sync bot then brings the new template here. Until then, the caller keeps the guard script of decision 0171, with only its pin moved to v2.24.0.
- **The test lets it lag by one script.** On 12 December 2026, the maintainer decided that `test_the_bots_that_bot_health_runs_again_start_it_after_a_failure` accepts, for the caller of the issue assistant, exactly the reference's script or the one before it, `GUARD_BEFORE` of `tests/test_template.py`, and nothing else. Every other key of the step stays equal to the reference, and every other bot keeps the reference exactly. Whoever changes the guard script again moves the reference's old run into `GUARD_BEFORE`.
- **What stays.** The annotation keeps the words that the bots look for, *would reach every host, and it stops here instead*, which `STOPPED` of `blueprint/bot_health.py` and the steps of *After the checks* match. The step stays one script, the same in every job that blocks, and reads the log without `sudo`.
- **#1006 stays open** until v2.24.0 has run in all eight repositories for two weeks. Then every stop after a failed lookup is counted as before, this time with the cancelled runs, and compared with 41 in 86,589 runs.

## Consequences

A lookup that fails at `dns.google` no longer stops a job when `cloudflare-dns.com` answers, and the job no longer looks up the `productionresultssa*` hosts at its start, which were 36 of the 41 failed lookups. A stop that still comes names its host also for an answer that isn't JSON. A release of Harden-Runner below v2.24.0 can't come back by hand. Until the issue assistant has released with the new script, the job of its caller still names no host for an answer that isn't JSON.

The workflows of a project change in the project: one with a job that blocks copies the step from `.github/workflows/welcome.yml` again, and pins v2.24.0 or later.
