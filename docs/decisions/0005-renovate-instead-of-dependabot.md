# Keep the dependencies current with a self-hosted Renovate

- Status: accepted, amended by [0051](0051-every-owner-chooses-who-runs-renovate-and-whether-an-ai-reads-the-issues.md), with which every owner chooses who runs Renovate: the blueprint for the repositories of its own owner, a workflow of the repository or the Mend Renovate app, and by [0094](0094-each-run-of-renovate-has-a-token-for-its-repository-alone.md), with which each run has a token for its repository alone, and by [1286](1286-the-fix-of-an-indirect-package-keeps-the-week-of-the-refresh.md), with which the fix of a vulnerability in an indirect package comes with the weekly refresh of the lock files, not at once
- Date: 2026-10-07

## Context

Dependabot updates the dependency manifests and the actions, but not the images that scripts start by digest, the versions in workflow inputs or the end-to-end tests in subfolders unless each is listed, and every repository configures it on its own.

## Options

1. Dependabot, with its configuration in every repository.
2. The Renovate app of Mend.
3. Renovate, run by a workflow of the blueprint for every repository, as the release app.

## Decision

Option 3. One workflow runs Renovate every two hours for each repository with a `.github/renovate.json5`, with a token that leaves out *Administration*. Commits go through the API, so GitHub signs them. The rules of the blueprint are in `.github/renovate-blueprint.json5`; the project extends them. Dependabot keeps only the Features of the dev container, whose lock file Renovate can't update.

## Consequences

Updates wait a week, security updates come at once, and routine updates merge on their own. The bot depends on the private key of the release app in the blueprint.
