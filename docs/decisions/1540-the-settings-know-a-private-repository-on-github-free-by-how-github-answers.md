# The settings know a private repository on GitHub Free by how GitHub answers

- Status: accepted, amends [0082](0082-a-private-repository-passes-its-checks-without-what-its-plan-lacks.md)
- Date: 2027-01-02

## Context

[0082](0082-a-private-repository-passes-its-checks-without-what-its-plan-lacks.md) lets a private repository pass without what its plan lacks. It was written from the documentation of GitHub and tested with the refusals that were known then. The first real private repository on GitHub Free stopped `create --private` and every `settings apply`, because GitHub answers in ways that no test had:

- **The approval of the runs of a fork** (`actions/permissions/fork-pr-contributor-approval`) is refused with 422 *Validation Failed*. Why stands in `errors`, which is one sentence there and a list everywhere else: *Fork PR approval is not allowed for private repositories.*
- **`security_and_analysis` is null,** for the owner as for a token that may not read it. So the settings could not tell that GitHub Code Security is missing, and never set `CODE_SCANNING` and `DEPENDENCY_REVIEW` to `off`; OSV-Scanner, the Scorecard and the check of the workflows failed on their uploads.
- **Private reports of vulnerabilities** are 404, for a read and for a write.
- **Auto-merge** is accepted with 200 and stays off.
- **Secret scanning** is refused with *Secret scanning is not available for this repository*.
- **Environments,** their branches and their secrets work, although the documentation names them for a private repository only from GitHub Pro on.

The Scorecard could not check out the code, as its job named no right to read it. Its action supports a private repository only with GitHub Advanced Security.

## Options

1. **Skip every such setting in a private repository:** one on GitHub Pro or Team has the rulesets, auto-merge and the website, and would silently lose them.
2. **Ask for the plan of the owner:** the API shows it only to the owner, not to the release app, and for an organization only to its owners.
3. **Read from the answers of GitHub what it offers the repository,** and name the rest as a notice.

## Decision

Option 3.

- **GitHub Code Security:** where `security_and_analysis` is null, the settings ask for the default setup of CodeQL. GitHub answers 403 *Code scanning is not enabled for this repository* to a token that may read the administration, and *Resource not accessible* to one that may not, which then decides nothing, as before.
- **Auto-merge and the website** count as not offered where GitHub refuses to list the rulesets for the plan, as all three start with GitHub Pro. Where the rulesets are there, a write shows it, as for secret scanning.
- **The approval of the runs of a fork and the private reports** are for public repositories, whatever the plan: a refusal that says so is a notice, and no write is tried.
- **Every other refusal** still fails the run, and every one of these on a public repository.
- **The Scorecard** is skipped in a private repository with `CODE_SCANNING` at `off`, and may read the code where it runs.
- **`create`** ends with the command that goes on when GitHub stops the settings, rather than with the bare error.

## Consequences

`create --private`, `settings apply` and `settings check` pass on GitHub Free, and name in one list what GitHub doesn't offer. `create` pushes before it applies the settings, so the runs of that first push don't know `CODE_SCANNING` yet, and OSV-Scanner, the Scorecard and the check of the workflows can be red once. Once the repository is public or on a plan that has the rest, the next run of the settings sets it. The tests have a private repository that answers as GitHub did on 2027-01-02; an answer that changes shows as a failed run again, not as a setting that silently stays off.
