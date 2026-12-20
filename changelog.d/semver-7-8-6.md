### Bug fixes

- **OSV-Scanner passes again for an Electron app:** the stack of an Electron app overrides semver 7 to 7.8.6, which fixes the denial of service in its range parsing (GHSA-rfgr-cjwv-66j6), also in the semver that electron-updater ships with the app: electron-updater and electron-builder still ask for `~7.7.3`. Renovate takes the override out once they ask for a fixed version themselves.
