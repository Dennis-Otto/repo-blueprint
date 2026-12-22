# A merge takes no runner for what its pull request showed

- Status: accepted, amends [0009](0009-run-a-check-only-where-it-can-change-a-result.md), [0076](0076-a-push-to-main-cancels-the-checks-of-the-push-before.md), [0097](0097-a-pull-request-checks-the-accessibility-of-the-pages-that-it-changes-and-a-new-violation-fails.md), [1119](1119-the-tests-of-a-nextcloud-app-run-on-the-newest-and-the-oldest-php.md), [1167](1167-every-pull-request-generates-the-mutants-of-the-python-that-it-changes.md) and [1410](1410-downstream-is-a-required-check.md)
- Date: 2026-12-22

## Context

The free plan runs about 20 jobs at once for all repositories of an account, and [decision 0009](0009-run-a-check-only-where-it-can-change-a-result.md) runs a check only where it can change a result. In the week from 15 December 2026, these ran all the same:

- **The accessibility of every page after each merge.** `main` takes only a pull request that is up to date with it, whose check *docs* opened every page that differs. The push then opened all of them again, in both schemes and at both widths, before it published the website: 18 minutes on the blueprint, 17 on homedarts, 4 to 5 on the others, after each of 20 to 30 merges a week.
- **The accessibility of every page in pull requests that change none of them.** The version of the latest release stands in the header of every page, so the pull request of a release, which the release bot rebuilds after each merge, opened 268 of 317 pages in homedarts and 284 of 513 in the blueprint, for 15 to 18 minutes. And every script counted for every page: each change of a card of homedarts, whose script the demo alone loads, opened 269 pages.
- **The newest Node, Python and PHP after each merge.** No pull request waits for them, and what they look for, a new release, comes every few weeks. In an Electron app, the check runs the whole end-to-end test: 16 minutes in promptline, 183 times in the week.
- **Jobs that only say that they have nothing to do.** *mutation plan*, *diagrams* and *downstream gate* took a runner in every push of every pull request to look, or to repeat what another job found.

## Options

1. Leave it, and wait for a runner.
2. Leave the checks of `main` out. A merge brings only what its pull request showed, but nothing would keep the digest that the pull requests compare with, a page that fails on `main` would stay unseen until the run of the week, and a new Node could break the users of a package for as long.
3. Keep each check and take from it what it can't find anew: on `main` the pages that didn't change, in a pull request the pages whose text, scripts and rules are the same, the newest versions three times a week, and a runner only for a job that has something to do.

## Decision

Option 3.

- **A push to `main` opens the pages that differ from the digest of the commit before,** as its pull request does, and keeps a new digest. The digest also names the pages that it leaves open: those that failed, and all that a run was to open until it ended. The next push opens them again, so `main` stays red until they pass, and a run that its limit or an error ended hides no page. A pull request still answers for what it changes alone. The run of each week, and one by hand, opens every page.
- **The digest counts for a page what the page has:** its text without the date of its last change and without the version in the header, the stylesheets and scripts that it loads, with those that they name in turn, and the rules that `.github/a11y-accepted.toml` accepts on it. A script that no page names, such as a dictionary of the search whose name its worker puts together, still counts for every page, as do `mkdocs.yml` and the tools of the check, and a page with a frame has every script.
- **The newest Python, Node and PHP check `main` three times a week,** and by hand, no longer after each merge. The next run that passes closes their issue, and no push cancels a run of the schedule any more, as one did now and then with the weekly run that alone closed it. Not every day: with that, the schedules of a Python package would start more than the dozen runs a day that [decision 0033](0033-schedules-are-only-a-safety-net.md) leaves a repository.
- **A job looks before another one takes a runner:** *lint* finds whether a pull request changes a diagram, *mutation mutants* whether it changes how the mutants run, and *downstream gate* is skipped when *downstream* passed and found nothing to check. GitHub counts a required check that its condition skips as passed, as `installers` and `fuzz` in the pull request of a release.

## Consequences

- A merge that changes a few pages publishes a large website within a few minutes, where it took a quarter of an hour, and the pull request of a release waits as little.
- **A repository hears later of a change that only the newest version refuses:** two or three days after the merge at most, and some hours more as GitHub starts its schedules late, where it was within the hour. The merge that brought it is then one of several, not the last one. `gh workflow run newest-node.yml`, `newest-python.yml` or `newest-php.yml` checks at once, such as before a release. A new version itself shows within two or three days, where a repository without a merge waited up to a week.
- A repository without a merge in a week runs the newest version three times where it was once, each time for the minutes of its own checks.
- A script that a page loads in a way that no text of the website names counts for every page. One that a page builds from pieces while another page names it whole could go unseen on the first page, until the run of the week.
- A pull request that changes a diagram draws it once *lint* has ended, a minute later than before.
