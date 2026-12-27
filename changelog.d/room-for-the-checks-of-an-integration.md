### Bug fixes

- **A slow runner no longer cancels the check of a large Home Assistant integration.** `check (home-assistant)` ends after 30 minutes instead of 15: an integration with thousands of tests ran out of time on a slow runner of GitHub although every test had passed, and its pull request waited for a second try.
