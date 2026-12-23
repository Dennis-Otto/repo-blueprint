### Changed

- **Your own issues are quiet.** The issue assistant no longer comments at the merge and at the release on an issue that only maintainers and bots take part in: its label, its milestone and the closing say the same, in one mail in place of three. An issue of somebody else, or one on which somebody else wrote, reacted or is mentioned, gets both comments as before. To have them on every issue again, set `comment_on_own_issues = true` under `[releases]` in `.github/issue-assistant/config.toml`; later updates keep that line.
