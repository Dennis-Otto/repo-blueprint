### Features

- **A private repository on GitHub Free works from the first command.** `blueprint.py create --private` and `settings apply` stopped with *GitHub answered 422: Validation Failed*, and none of the settings were applied. Both go through now and name in one list what GitHub doesn't offer there, such as rulesets, auto-merge, the website, secret scanning and the approval of the runs of forks. They also see by themselves that GitHub Code Security is missing and set `CODE_SCANNING` and `DEPENDENCY_REVIEW` to `off`, so that OSV-Scanner and the check of the workflows no longer fail at their upload, and the Scorecard is skipped. Only the runs of the very first push start before the settings, so these checks can be red once. When GitHub stops `create` halfway, it says which command goes on from there.
- **The first pushes of a new repository are green.** Until you connect the release app, the release bot says in one warning what is missing and passes, rather than fail on every push. The first release pull request then takes up everything that was merged before. The settings bot only warns after a push too, and still fails in its weekly run, so that a missing app isn't forgotten.
- **The PR coach says when runs wait for an approval.** On the pull request of a fork whose workflows a maintainer hasn't started yet, it said *Every check passed*. Now it names the workflows that wait, and how to start them.

### Bug fixes

- **Checks no longer fail because a new year began:** since 1 January, a test of the blueprint expected the license of last year, so its own pull requests and its run with the newest Python were red. Your repository had no such test.
- **The fix of a vulnerability in an npm override arrives.** When `overrides` in your `package.json` raises a package and the version there got an advisory of its own, Renovate asked npm for a change that npm refuses, in every run, and the fix waited for the weekly refresh. A security update now raises the version in the manifest as well as in the lock file, for every kind of package. So the users of a package that you publish get the fixed version too, and a wide range such as `>=2.0` starts at the fixed version from then on.
- **A site that is down for a moment no longer fails the check of the links.** While every link that fails does so by an error of its server or a timeout, the check asks again after one minute and after two more. A page that is gone still fails at once.
- **A badge that answers too slowly no longer fails the website.** The build downloads the pictures and badges of other sites anew each time, and one that took longer than five seconds turned `main` red. It starts again now, up to twice, while nothing else is wrong.
- **The property tests of the night try new inputs again.** Hypothesis starts with fixed inputs in the CI, which the profile `local` of the template took over, so every night repeated the same ones. `tests/conftest.py` is yours, so in a Python project or a Home Assistant integration that you already have, change the line yourself:

  ```python
  settings.register_profile("local", deadline=None, derandomize=False)
  ```

  A profile of your own for such runs needs the same `derandomize=False`. Until then, the workflow *Property tests* fails and names this line, rather than pass without having tried anything new.
- **HACS and hassfest wait longer for GitHub:** the check of a Home Assistant integration tries again after 30 and 90 seconds instead of 10 and 20, since outages of a few minutes outlasted it.
- **The fix of a Renovate update has the type of the update.** The bot called each one `fix(deps)`, which would have made a release for a tool of the tests, and the check *release type* refused it. It also leaves an update alone while an open pull request of a person names it.
- **A release has one section for each kind of change,** also when one pull request writes `### Bug fixes` and another one `### Fixed`: it takes the name that your changelog used last.
- **Pillow 13.1.0** in the tools of the website and of the screenshots fixes the crash in ImageMath (GHSA-rr9w-vmjp-9cg9). If your own `osv-scanner.toml` accepts the advisory for 13.0.0, delete the entry once its lock file has 13.1.0.
- **New Electron apps, Workers and Home Assistant integrations start without an open advisory.** In a repository that you already have, these files are yours, so the update doesn't change them:
  - **Cloudflare Worker:** no version of wrangler brings a fixed `ws` yet. Add `"overrides": {"ws@>=8.0.0 <8.23.4": "^8.23.4"}` to `package.json` and run `npm install`, unless you raise `ws` there already.
  - **Electron app:** take the entries for `tar` from [the file of the blueprint](https://github.com/Dennis-Otto/repo-blueprint/blob/main/stacks/electron/osv-scanner.toml) into your `osv-scanner.toml`: the old ones end on 5 January 2027, eleven advisories are new, and the one of `plist` (GHSA-rwwr-mcmf-whxp) no longer applies. electron-builder and `@electron/rebuild` still ask for tar 7, and only tar 8 has the fixes. tar is a tool of the build there and ships in no app.
  - **Home Assistant integration:** the entries for `orjson` and `pillow` in `osv-scanner.toml` run until 1 February 2027 now, as Home Assistant still pins both versions. Move the dates in yours, and run `python3 .github/blueprint.py advisories --fix`.
- **A diagram in a private repository:** the GitHub app on a phone shows the picture of a diagram there as broken. *Troubleshooting* and your `CONTRIBUTING.md` say how to show it.
