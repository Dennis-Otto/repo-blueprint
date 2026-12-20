### Bug fixes

- **The step App of an Electron app no longer fails after the app passed:** `xvfb-run` kept the key of its virtual screen in a temporary folder of its own and sometimes failed to remove it once the app had passed, which ended `scripts/check.sh` with exit code 5. The step, and the start of the installed app in the release pull request and the release, now give `xvfb-run` a file of their own for the key, so that it makes and removes no folder.
