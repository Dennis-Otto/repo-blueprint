### Security

- **A release shows its provenance before it is public:** the release bot checks each asset of the draft against the signed provenance of the isolated build before it publishes the release and hands it to a registry or a store. Until now, only the verification afterwards did.
- **Only the release app moves the major tag of a GitHub Action,** such as `v1`: the settings bot keeps the ruleset *Major tag* where `PUBLISH_TO` is `github-action` and the release app is named.
- The release bot takes only the pull request from its own branch for that of the release, whatever else has the label `autorelease: pending`.
- The bots leave more files to a person where nobody would read their commit: `.npmrc`, the lock files of Yarn, pnpm and Poetry, `krankerl.toml`, the settings of electron-builder and Wrangler, those of editors and coding agents, and `AGENTS.md` and `CLAUDE.md`.
- `/fix` on a pull request of a fork whose auto-merge is on suggests the fixes at their lines instead of committing them.
