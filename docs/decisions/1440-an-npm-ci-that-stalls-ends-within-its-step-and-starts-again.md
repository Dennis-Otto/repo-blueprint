# An npm ci that stalls ends within its step and starts again

- Status: accepted, amends [0061](0061-a-download-that-hangs-ends-and-starts-again.md)
- Date: 2026-12-22

## Context

On 2026-12-21, `check (python)` failed on main ([run 50908576904](https://github.com/Dennis-Otto/repo-blueprint/actions/runs/50908576904)) in a test that installs the locked packages of an Electron app: `npm ci` reached the registry at 22:03:43, opened no other connection that Harden-Runner logged, and was still running when pytest ended the test after 300 seconds. The next run passed without a change. `npm ci` ran silently, so nothing says where it stalled.

npm's `fetch-timeout` is 300 seconds by default, as long as a test may run and as long as the step of most installs, so npm never gets to try again. How npm 11.19.1, the npm of that run, takes a stall was measured against a registry on the same machine that stops answering at one point:

| Where the download stalls | By default | With a `fetch-timeout` of 30 seconds |
| --- | --- | --- |
| Before the headers of the answer | goes on after 310 seconds, with a new request | goes on after 40, with a new request |
| In the middle of a package | fails after 300 seconds with `EIDLETIMEOUT`, without another try | fails after 30, without another try |
| In the TLS handshake | waits without an end; stopped after 420 seconds | waits all the same; stopped after 420 seconds with a limit of 20 |

The limit counts from the request to the headers of its answer, and after that only while nothing arrives: with a limit of 30 seconds, a package that came in small parts over 48 seconds was installed. The request for the audit, which `npm ci` sends beside the packages, gets no second try; when it stalls, `npm ci` waits for the limit and then passes.

## Options

1. **`NPM_CONFIG_FETCH_TIMEOUT` alone,** in the `env:` of each workflow. It heals only the first of the three.
2. **An `.npmrc` with the limit.** It heals no more than the variable, belongs to the project, where an update of the blueprint must not change it, and applies on the machine of everyone who works on the project.
3. **The variable, and a second `npm ci` after one that failed or that ran for too long.** The packages that arrived are in the cache of npm, so the second one asks only for the others.
4. **A script of the blueprint around `npm ci`,** as `.github/download.sh` is for the releases of GitHub. It does what option 3 does, but each workflow, that of the release as well, depends on one more file.

## Decision

Option 3:

- **The limit of a download:** each workflow that runs `npm ci` sets `NPM_CONFIG_FETCH_TIMEOUT` to 30 seconds, the time that 0061 gives the next part of a file, for every npm of its jobs. npm keeps its three tries, 10 and 60 seconds apart. `scripts/check.sh` of the blueprint, the dev container and the tests set it for their own `npm ci`.
- **The second try:** `timeout --kill-after=10 90 npm ci … || npm ci …`. `npm ci` took 1 to 12 seconds in the runs of the fleet, so 90 end only one that hangs, and a slow one that they end has the rest of the step for its second try. When every request stalls, both end after 260 seconds at most, within the five minutes that most of these steps have; the installs of `check (node)` and `check (newest Node)`, which had no limit of their own, get them too.
- **The installers** build on macOS too, which has no `timeout`: their `npm ci` gets the second try without the 90 seconds, and one that hangs in the handshake ends with its step after ten minutes.
- **`npm publish` keeps npm's own limit:** the registry may take longer than 30 seconds to answer a package that it checks, and a second try of a version that arrived fails.
- **The tests** install through `npm_ci` of `tests/shared.py`, with the same limits, and a failure shows what npm said. On Windows the first try has no 90 seconds: on a busy machine there, an install that was only slow took longer, and the end of a try reaches only the `cmd` that starts npm.

A test fails for an `npm ci` of a workflow without the variable, the limit or the second try.

## Consequences

- A download that stalls costs its job 30 to 100 seconds instead of the job.
- An `npm ci` that fails for a reason that stays, such as a lock file that doesn't match `package.json`, fails twice, a second or two apart, and its error is in the log twice.
- A registry that needs more than 30 seconds to begin its answer now fails in these workflows, and an `.npmrc` of the project doesn't change that: npm reads the variable first.
- Renovate starts npm with an environment and a time limit of its own; nothing changes there.
