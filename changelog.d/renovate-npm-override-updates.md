### Bug fixes

- **Renovate updates an entry of `overrides` in `package.json` again:** a new version inside its range comes with the weekly refresh of the lock files, a week old, and one outside it replaces the range. Before, Renovate tried to move only the lock file, which npm refuses for a package that an override names (`EOVERRIDE`), so that such an update never got its branch.
