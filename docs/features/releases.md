# Releases and security

How a change becomes a signed release, and the security checks of every repository.

## Releases

The release bot keeps one pull request with the next version, and merging it publishes the release:

- **The version** follows from the titles of the merged pull requests: `fix` a patch, `feat` a minor, `!` a major version, or a minor one while the version is below 1.0.0.
- **The notes** are the text of the fragments in `changelog.d/` and of *Unreleased* in the changelog.
- **The build** is isolated and holds no secret, unless a Nextcloud app needs the key that signs it. Its signed provenance reaches SLSA Build Level 3, and the release carries its package and its SBOMs. A container image has an isolated build of its own, `build-image.yml`.
- **Verified as its users can,** right after the delivery, every week, and as soon as someone else publishes a release.
- **Who merges it:** a release of nothing but dependency updates merges itself once a day, also beside a bot's commit that makes no release, such as new pictures, and at once when it fixes a vulnerability. One with a change of a person waits for the maintainer, unless the repository releases [once a day](#once-a-day).
- **Betas:** where the repository variable `BETA_CHANNEL` is true, every change for users also becomes a beta of the next release, a prerelease for testers.

**How:** Release-please, the release app, immutable releases, `verify-release.yml`.

## From a change to a release

The title of a pull request decides the next version, and merging the release pull request does the rest:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/from-a-change-to-a-release.dark.svg">
  <img src="../images/diagrams/from-a-change-to-a-release.svg" alt="From a change to a release: A pull request whose title is fix, feat or feat! merges into main once every check passes. The release bot keeps a release pull request with the next version and the text of the fragments and of Unreleased. Merging it signs its tag first, in the next run of the release bot, then builds the release in isolation once the tag checks out, signs and publishes it, delivers it and verifies it, then and every week. With BETA_CHANNEL, every change for users also becomes a beta.">
</picture>

A pull request describes what it changes for users in a file of its own, a fragment in `changelog.d/`, such as `changelog.d/dark-mode.md`, below the heading of its kind of change, such as `### Features`.

- **No conflicts:** a new file conflicts with nothing, so pull requests that run at the same time merge one after another, and a release conflicts with none that waits. A line under `## Unreleased` in `CHANGELOG.md` still works.
- **Checked:** the check of the title, *conventional title*, checks each fragment of a pull request as the release takes it in and counts only a new one as its entry. `scripts/check.sh` checks every fragment that waits on `main` as well.
- **Fixed:** a heading that surely means a kind of change, such as `### Fixes` for `### Fixed` or `## Features` for `### Features`, the fix bot renames on the branch of the pull request and suggests on one from a fork. One as close to one kind as to another, such as `### Change`, stays for its author.
- **Taken in:** the release bot moves every fragment into the section of the release and deletes it in the same commit. Until then, a page of the website that includes `CHANGELOG.md` shows the entries under *Unreleased*, grouped as the release groups them.

The records of decisions take the same way: a pull request names its record after its own number, or that of the issue that it fixes, and leaves the index alone, and the commit that writes the changelog writes the row of each new record and the status of each record into `docs/decisions/README.md`, while the website lists them at once (decision 1033).

release-please reads the title of each merged pull request, not its whole description ([decision 0060](../decisions/0060-release-please-reads-the-title-of-each-merged-pull-request.md)). The squash commit carries the description, and a line of it that the strict parser of release-please took for a footer, such as `**[(Full` of the release notes that Renovate quotes, made it skip the commit in a run that passed.

So before release-please runs, the release bot writes the title and the lines `Release-As:` and `BREAKING CHANGE:` of each merged pull request into the end of its description, as an override in an HTML comment that the page doesn't show. An edit that GitHub refuses is a warning, and release-please runs anyway.

A pull request with several changes can name them itself, in an override of its own: an HTML comment in its description from `BEGIN_COMMIT_OVERRIDE` to `END_COMMIT_OVERRIDE` with a Conventional Commit on each line, such as `fix: …` and `feat: …`. The release then takes those instead of the title, and the report of the pull request names the version that follows from them.

An override, `Release-As:` and `BREAKING CHANGE:` count only in a pull request of a person who belongs to the repository, as its owner, a member or a collaborator. Of a pull request of anyone else, and of a bot, whose description quotes the release notes of others, only the title counts, as it was when it merged; a `!` after its type marks a breaking change. The release bot also stops, with its reason, when the version of the release pull request is no patch, minor or major step after the last one and nobody of the repository set it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-changelog-without-conflicts.dark.svg">
  <img src="../images/diagrams/the-changelog-without-conflicts.svg" alt="The changelog without conflicts: Two pull requests each add a file of their own to changelog.d, so they merge into main one after the other without a conflict. The release bot writes the section of the next release from the fragments and the text of Unreleased into CHANGELOG.md of the release pull request, and deletes the fragments in the same commit. Merging it makes that section the notes of the release. Until then, the website shows the entries of the fragments under Unreleased, and the fix bot renames a heading of a fragment that surely means a kind of change.">
</picture>

When the release pull request is rebuilt on `main` ([decision 0175](../decisions/0175-the-release-pull-request-is-rebuilt-once-before-it-merges.md)):

- **At once,** after a merge that changes its notes, such as a `feat`, a `fix` or a `perf`. Its checks wait all the same, see below.
- **Later,** after a merge that changes nothing that it releases, such as `docs`, `chore`, `ci` or `test`. The pull request then stays behind `main`, which holds up nothing: its changelog still takes in the fragments of `main` in every run, and the summary of the branch bot shows it as one that waits for its rebuild.
- **Once before it merges:** when auto-merge is on for it, in the daily run and in a run by hand. When you turn auto-merge on while it is behind, the branch bot starts the release bot within minutes. It merges one round of checks later, about 15 to 25 minutes.

Without this, every merge of a day started each of its checks again for a release that stayed the same. Pressing *Update branch* on it can only bring in changes that no notes list.

### The checks run once, before it merges

The release pull request collects the merges of a day and merges once, so its checks run once as well ([decision 1472](../decisions/1472-the-checks-run-once-for-a-release-and-once-for-a-merge.md)). Until then, its last commit starts none, and the row *checks of the release* on it says why.

- **What starts them:** auto-merge turned on for it, the daily run, and a run of the workflow *Release* that you start by hand, or that an app starts for you with the input `wanted`, such as [Repo Pager](https://github.com/Dennis-Otto/repo-pager) with its button 🚀 Release. A run with `wanted` starts the checks and merges nothing, while one by hand without it releases at once. With auto-merge, they start within minutes, and the release merges once they pass.
- **Nothing merges it without them:** the required checks are missing until then, and GitHub refuses the merge of a person, of auto-merge and of the API alike. Where no rule of `main` requires a check, as in a private repository on a free plan, the checks run at once.
- **Where you merge the releases yourself,** with `RELEASE_MERGE = "maintainer"`, the daily run starts them once a day, so that you find a release that is ready to merge.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-release-pull-request-is-rebuilt.dark.svg">
  <img src="../images/diagrams/when-the-release-pull-request-is-rebuilt.svg" alt="When the release pull request is rebuilt: A merge into main starts the release bot. While auto-merge is off for the release pull request, a merge that changes its notes, such as a feat, a fix or a perf, has release-please rebuild it on main, and its checks wait. A merge that changes nothing that it releases, such as docs, chore, ci or test, leaves it as it is, behind main, which holds up nothing. Once you turn auto-merge on, the branch bot starts the release bot, unless a run of it that came since still runs. The daily run and a run that you start by hand start the checks as well. Rebuilt on main, its checks run once, and it merges when they pass. While auto-merge is on, every merge rebuilds it at once. The branch bot never updates its branch.">
</picture>

### Once a day

Each release of the blueprint costs every repository that follows it an update pull request with all its checks, so the blueprint releases at most once a day ([decision 0180](../decisions/0180-the-blueprint-releases-at-most-once-a-day.md)): its `.github/repository.toml` sets the variable `RELEASE_MERGE` to `daily`.

- **What happens:** the release pull request collects what merged since the last release, and the release bot merges it in its daily run once its checks pass, after it rebuilt it on `main`. The run of every other merge only keeps it current, and its log says why it waits.
- **When:** GitHub starts the daily run from 02:25 UTC on, at present usually hours later. A comment in the release pull request says when it goes.
- **One a day:** a daily run on a day (UTC) on which a release went out already, also one started by hand, leaves the release pull request to the next one.

- **At once:** for a fix that can't wait, such as one for the repositories that a release broke, start the workflow *Release* by hand, under *Actions → Release → Run workflow* or with `gh workflow run release.yml`: it rebuilds the release pull request and merges it once its checks pass. A fix of a vulnerability that Renovate marks with `[security]` goes at once by itself, in the run of its merge. A run that a bot starts, such as the bot-health bot for a daily run that GitHub missed or that failed, keeps to the day as the daily run does: only a person's start makes a second release on a day.
- **Why 02:25 UTC:** 03:25 in Berlin in winter, 04:25 in summer. It is the time of the cron, from which GitHub may start the daily run: after the cron of the daily look of the bot-health bot, before the weekly jobs of the repositories, which start from 03:20 on, and not on a full hour, when GitHub starts the most schedules. GitHub starts scheduled runs when it can, at present usually hours later, so the release and the Rollout come later in the day; when the run comes very late, the bot-health bot starts it first ([decision 1055](../decisions/1055-github-starts-the-daily-release-hours-after-its-schedule.md)).
- **A repository made from the blueprint** starts with `RELEASE_MERGE = "maintainer"`: its maintainer merges the release pull request, and only a release of dependency updates merges itself, once a day. `RELEASE_MERGE = "daily"` under `[variables]` of its `.github/repository.project.toml` chooses the daily release, which the settings bot sets with the merge.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/when-the-release-pull-request-merges.dark.svg">
  <img src="../images/diagrams/when-the-release-pull-request-merges.svg" alt="When the release pull request merges: Where the variable RELEASE_MERGE is daily, as in the blueprint, the release bot merges every release by itself. The run of a merge into main only keeps the release pull request current, unless the merge fixes a vulnerability, which merges at once. The daily run, which GitHub starts from 02:25 UTC on, at present usually hours later, merges it once its checks pass, unless a release went out that day already. A run of Release that you start by hand releases at once, for a fix that can't wait. With maintainer, the default of a new repository, you merge it, and only a release of dependency updates merges itself, once a day. The Rollout then brings the release to every repository that follows the blueprint.">
</picture>

Each release describes what it ships in its SBOMs, as SPDX and as CycloneDX: the package that its users install, or the files of its tag without those that only check, test and document it, under the name of the repository and the version of the release. A scanner of a user reports only the advisories of what the release ships, and applies its OpenVEX document to them (decision 0034 of the [decisions](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-the-sboms-of-a-release-describe.dark.svg">
  <img src="../images/diagrams/what-the-sboms-of-a-release-describe.svg" alt="What the SBOMs of a release describe: The build unpacks what the release ships into a folder of its own: the zip of HACS, the wheel, the npm package, the zip of the Chrome extension or the signed Nextcloud app, and for an action, an image or a project without a package the files of its tag without those that only check, test and document it. syft, checked by its sha256, lists the components that a package installs, or that the sources declare, under the name of the repository and the version of the release, as SPDX and as CycloneDX. The build and the release verification check that both name the release, and a scanner of a user applies the OpenVEX document of the release to the SPDX SBOM.">
</picture>

The verification after a release names every problem that it finds in an annotation and in the summary of its run, and the bot-health bot reports the failed run in an issue. That holds for what ends the verification early too, such as a draft, which is no published release yet, or a download of gitsign with another checksum.

The verification is a run of its own, *Release verification*, which the release bot starts once the release is public, and delivered where a job of it does that. So the next release doesn't wait for it ([decision 1480](../decisions/1480-what-follows-a-public-release-has-a-run-of-its-own.md)): on a busy day of the free plan, each job waits a quarter of an hour for a runner. Only a release that the release bot published starts the bots that follow one ([decision 0173](../decisions/0173-only-a-run-that-published-a-release-starts-its-followers.md)). A release that it makes public with the token of its job starts no workflow by `release: published`, and most runs of *Release* publish nothing: they only keep the release pull request current. So the last job of the verification, *start the bots after the release*, starts them by hand once the release passed, also one that the release bot finished from a draft:

- **What brings the release on:** the Rollout in the blueprint, and the delivery to the Chrome Web Store where `PUBLISH_TO` is `chrome-web-store`. GitHub makes no event for the end of a run that the token of a job started, so the verification starts them itself, and a failure of one tells the bot-health bot ([decision 1485](../decisions/1485-the-verification-starts-what-brings-a-release-on.md)).
- **When one never starts:** two hours after a release, the bot-health bot asks whether its verification and what comes after it had a run. It starts the one that is missing and opens the issue *What follows a release didn't start*.
- **Issue lifecycle** closes the issues that the release fixes, with its link. A prerelease closes none, so it starts no sweep. An issue whose every fix makes no release, such as a `docs` or `chore` change, doesn't wait for one: right after Issue lifecycle labels it, *Unreleased fixes* closes it with a line that says why, except in a template such as the blueprint, whose changes reach other repositories only with a release ([decision 1234](../decisions/1234-an-issue-whose-every-fix-makes-no-release-closes-at-once.md)).
- **Screenshots** renders the pictures of the new version, but not after a beta, and not where the repository has no `scripts/screenshots.sh`.
- **A call that GitHub fails** three times is a warning, and the release stays green: the morning sweep of *Issue lifecycle* and the weekly run of *Screenshots* catch up.
- **Once:** *Issue lifecycle* no longer follows the end of every run of *Release*. `config.toml` of the issue assistant sets `sweep_after_release_workflow = false` under `[releases]`, so its `install` writes `issue-lifecycle.yml` without that start, and a release sweeps the issues once ([decision 0182](../decisions/0182-only-the-release-starts-the-sweep-after-a-release.md)).
- **Quiet for you:** an issue that only maintainers and bots take part in closes without a comment, as its label, its milestone and the closing say the same. `comment_on_own_issues = true` under `[releases]` brings the comments back.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-starts-after-a-release.dark.svg">
  <img src="../images/diagrams/what-starts-after-a-release.svg" alt="What starts after a release: A run of the release bot starts after every merge into main, every day and by hand. Only a run that published a release, or finished a draft that an earlier run left, starts Release verification, a run of its own for which the next release doesn't wait; every other run only keeps the release pull request current. Once the release passed its verification, the last job of that run starts Issue lifecycle, which closes the issues that the release fixes with its link, except after a prerelease, and Screenshots, which renders the pictures of the new version, except after a beta and where the repository has no scripts/screenshots.sh. Should GitHub not start one, the morning sweep of Issue lifecycle and the weekly run of Screenshots catch up.">
</picture>

A project that ships something that no registry builds, such as the zip of a browser extension, builds it with a `scripts/release-assets.sh` of its own. The build of the release runs `bash scripts/release-assets.sh FOLDER VERSION` at the commit of the release, in a job of its own that may write nothing and holds no secret, with Node.js and `npm ci --ignore-scripts` first where the project has a `package.json`. It attests each file that the script writes with the rest of the release and attaches it to the draft before the release is published; its SBOMs describe those zips and tarballs where no registry delivers the project, and the verification of the release fails for an asset without its signed provenance (decision 0084 of the [decisions](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/README.md)):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/how-a-project-adds-its-own-release-assets.dark.svg">
  <img src="../images/diagrams/how-a-project-adds-its-own-release-assets.svg" alt="How a project adds its own release assets: The project's scripts/release-assets.sh builds its own assets, such as the zip of a browser extension, at the commit of the release, in a job that may write nothing, holds no secret and reaches only GitHub, Node.js and npm. The job checks that each asset is a file with a name that GitHub keeps and hands the files on as an artifact. The job of the release takes them, after it checked the signed tag, refuses a name that one of its own assets has, and attests them with the package, the SBOMs and the notices. All of them go to the draft before it is published, and the verification of the release fails for an asset without its signed provenance.">
</picture>

When the script fails, the release stays a draft, and the job explains in the summary of its run what failed and how to fix it. After a hiccup, re-run the failed jobs of that run, which finishes the draft. A fix of the script ships with the next release, as the build runs at the commit of the release, so give its pull request a `fix:` title, and once that release is out, delete the old draft by hand with `gh release delete vX.Y.Z --yes`, which keeps the signed tag.

A release of paperless-sync, as GitHub shows its assets: the signed app, its signature, its SBOMs as CycloneDX and SPDX, the provenance of its build with its Sigstore bundle, the notices of its dependencies, and the attestation of the release:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/github-release.dark.png">
  <img src="../images/github-release.png" alt="The assets of release v1.2.0 of paperless-sync on GitHub: paperless-sync.cdx.json, paperless-sync.spdx.json, paperless_sync.tar.gz, paperless_sync.tar.gz.sig, provenance.intoto.jsonl, provenance.sigstore.json and THIRD_PARTY_NOTICES.md, each with its sha256 and size, then the source code as zip and tar.gz and the release attestation">
</picture>

## Security

What looks for weaknesses:

- **In the code:** CodeQL, and for the PHP of a Nextcloud app the taint analysis of Psalm, which knows the controllers, files and HTTP client of Nextcloud and proves with a canary in every run that it still sees.
- **In the dependencies:** the dependency review of each pull request, and OSV-Scanner for every lock file against the OSV database.
- **In the workflows:** zizmor audits them, and every action is pinned to a commit hash.
- **For secrets:** the secret scan of each pull request, and every week of the whole history.
- **In the practices:** OpenSSF Scorecard, and the answers of OpenSSF Best Practices and of the OSPS Baseline that the blueprint guarantees (`.bestpractices.json`).

What protects a release and its users:

- **Release tags** are signed without a key (gitsign) and checked before every build.
- **Each release** lists what it ships in its SBOMs, as SPDX and CycloneDX, with an OpenVEX document of the advisories that the project accepts.
- **Harden-Runner** records the network traffic of every job, and blocks every host but those it needs in each job that holds a secret or may write. `SECURITY.md` names the few exceptions with their reasons.
- **Findings** fails while an alert of code scanning is open that `.github/findings.toml` doesn't accept.

**How:** `codeql.yml`, `quick-checks.yml`, `osv-scanner.yml`, `zizmor.yml`, `scorecard.yml`, `findings.yml`, `sbom.yml`.

## App Store

For a Nextcloud app: the registration of its id with its certificate, once, by hand.

**How:** `register-app.yml`.

## Chrome Web Store

For a Chrome extension: every release goes to the Chrome Web Store as the zip that the release attests, after a check of its provenance, signed in to Google with the OIDC token of GitHub and no stored secret. A daily run delivers a release whose review had to wait, and reports a rejection or a warning of Google with the fix.

**How:** `publish-store.yml`, `scripts/store-status.mjs`, [the page of the kind](../kinds/chrome-extension.md).

## Installers

For an Electron app: the isolated build builds its installers from the signed tag on Windows, macOS and Linux, each on its own system with a token that may only read, starts the installed app on each, and attests them with the rest of the release, with the `latest*.yml` from which the installed app updates itself. The release pull request builds them the same way first, in the required check *installers*. The repository variable `INSTALLERS_REQUIRED`, such as `windows`, names the systems whose installers a release needs; one of another system may fail or find no runner, and the release goes without it and says so in its notes.

**How:** `installers.yml`, `scripts/build-installers.sh`, [the page of the kind](../kinds/electron-app.md).

## Cloudflare

For a Cloudflare Worker: Cloudflare's Workers Builds builds every commit of `main` and deploys only the merge of the release pull request, as the version of the release; every other commit becomes a version without traffic. No key of Cloudflare is stored in GitHub, and the secrets of the Worker live in Cloudflare.

**How:** `scripts/deploy-worker.sh`, [the page of the kind](../kinds/cloudflare-worker.md).
