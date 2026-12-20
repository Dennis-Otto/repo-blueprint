# A registry or a host of the network that failed in a command is outside the code

- Status: accepted, amends [1096](1096-the-flaky-test-bot-reports-only-a-failure-of-the-code.md)
- Date: 2026-12-20

## Context

[1096](1096-the-flaky-test-bot-reports-only-a-failure-of-the-code.md) tells a failure of the code from one outside it by the section of the log where the job broke, never by what a step prints, and names the gap that this leaves: a failure outside the code inside a command stays a row unless the command says CHECK_UNAVAILABLE's words.

Two such rows reached the maintainer in December 2026, each for one failure that passed when the job ran again:

- [Dennis-Otto/paperless-sync#683](https://github.com/Dennis-Otto/paperless-sync/issues/683): in the end-to-end tests of *Docker E2E*, Docker Hub answered the pull of the image of Nextcloud with `502 Bad Gateway`, as `unknown: failed to copy: httpReadSeeker: failed open: unexpected status from GET request to https://registry-1.docker.io/v2/…: 502 Bad Gateway`.
- [Dennis-Otto/paperless-unified-search#586](https://github.com/Dennis-Otto/paperless-unified-search/issues/586): the canary of *Docker E2E / coming Nextcloud* couldn't reach nextcloud.com, `curl: (28) Failed to connect to nextcloud.com port 443 after 133030 ms: Couldn't connect to server`, and exited with 28.

The maintainer's rule since 2026-11-22 is that a failure outside the code that a second try healed opens no issue, until it comes back for the third time in 7 days. Both commands are a project's own scripts, which the blueprint doesn't write, so they can't say CHECK_UNAVAILABLE's words.

## Options

1. **Each project's scripts say CHECK_UNAVAILABLE's words** after a failed pull or download. Each script of each project would have to know every way that a registry or a host fails, and a new script would bring the row back.
2. **The bot knows the few words that only a registry or a host of the network writes,** in the section of the command that broke, and a host by its domain, so that a container of the job or localhost stays the code's.
3. **A list of every network error, such as `ETIMEDOUT` or `ECONNRESET`,** which 1096 rejected: a test that prints them, or a service of the job that the code broke, would count as foreign.

## Decision

Option 2. The variable `NETWORK` of the report of `after-checks.yml` holds these words:

- a status of 429 or 5xx that a registry answers to the docker or containerd that pulls an image, as `unexpected status from GET request to https://…: 502 Bad Gateway` or `received unexpected HTTP status: 503`, and `toomanyrequests: `, the limit of Docker Hub;
- `net/http: TLS handshake timeout`, which docker writes for a registry that doesn't answer;
- curl that can't resolve or reach a host with a domain, `curl: (N) Could not resolve host: …` or `curl: (N) Failed to connect to …`, where the host ends in a dot and letters, such as nextcloud.com: a container of the job, such as `nextcloud`, `localhost` and an address such as `127.0.0.1` are the code's own.

When the section of a command where the job broke, the one that exited or the first with an error, as 1096 finds it, shows one of them outside the group of its command, the job broke outside the code, at that step, *where a registry or a host of the network failed*. The signs of the code still come first: a test, a step of `scripts/check.sh` that stopped and a finding at a file keep the row. Such a failure then counts as 1096 says: it runs again, gets no row, and gets its row when it comes back for the third time in 7 days in the same job and steps.

## Consequences

- paperless-sync#683 and paperless-unified-search#586 would have opened no issue; the summary of the run lists them under *Outside the code*.
- A job whose command printed such words and also failed in the code, in a test that the bot can't name, counts as outside: a script of end-to-end tests that runs several versions side by side can lose a row that way. The third time in 7 days brings it back, and a test that the bot names, by pytest, a JUnit report or the marker of the project, still keeps its row.
- A command that echoes such words itself, outside its group, counts as outside the code; only the code of the repository can do that, and it hides a row, never a check.
- A new wording of docker or curl, or another client, stays a row until `NETWORK` learns it.
