### Features

- **Translations:** the step *Translations* names a file with a key twice, as after a merge of two branches that both added a group of texts: JSON keeps only the last of the two, and `translations --fix` would have dropped the texts of the first for good. In a Chrome extension, it also notices a translation that lost `$1` to `$9`, and the step takes a tenth of the time for an app with many texts.
- **labels.toml checked before the merge:** a label without a name, without a color of six hexadecimal digits or with a description of more than 100 characters, which GitHub refuses, fails the check *lint* with what to change, not every command of the settings with an error of Python. A repository whose `.github/labels.toml` has such a label sees the check fail once.

### Bug fixes

- **Settings, one by one:** a label, an environment or a switch of the security that GitHub refuses no longer keeps those after it from being set, as for the rulesets and the variables before, and the run names what happened to each.
- **Approvals of an environment stay:** `settings apply` names the required reviewers and the wait timer that a person set on an environment in its write, so that a repository that takes the blueprint keeps them.
- **Variables without quotes:** `RELEASE_AUTOMATION_APP_ID = 123456` or `BETA_CHANNEL = true` under `[variables]` counts as the text that GitHub keeps. Before, such a variable always differed, and GitHub refused it.
- **Settings in your language:** `settings check` shows the letters of a description, such as an umlaut, not `\u00fc`, and an environment may have a space in its name.
- **Broken pictures:** the screenshot bot refuses a picture whose writing broke off, with its path, rather than merging it, and replaces a broken one of `main` rather than stopping at it. A picture that it leaves out for its name, such as `icon@2x.png`, says so.
- **Screenshots on your machine:** `screenshots restore` no longer ends with an error of Python for a new picture that you added to the commit already.
- **Social preview:** a download of the uploaded picture that breaks off is tried again, not taken for another picture, for which the bot health bot opened an issue that asked for an upload that was there.
- **The budget of a page:** a picture whose name has a space or an umlaut counts as well.
