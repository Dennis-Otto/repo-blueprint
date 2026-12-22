### Bug fixes

- **Only people who belong to the repository set the version of a release in a description:** `Release-As:`, `BREAKING CHANGE:` and an override in the description of a pull request count only when its author is the owner, a member or a collaborator. Of a pull request of anyone else, and of a bot such as Renovate, only its title counts, so that a quoted release note makes no major release any more. The release bot also stops, with its reason, before it releases a version that is no step after the last one and that nobody of the repository set.
