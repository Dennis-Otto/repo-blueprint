### Bug fixes

- A new Home Assistant integration starts with a green OSV-Scanner again: its `osv-scanner.toml` accepts orjson 3.13.0, which Home Assistant pins for the tests and for which no fixed version is out yet, until 2027-01-10, and its `.github/renovate-accepted.json5` keeps Renovate from trying a fix that the lock file can't take. An existing integration, whose two files an update leaves alone, adds the same `[[PackageOverrides]]` entry to its `osv-scanner.toml` when its scan reports orjson, and then runs `python3 .github/blueprint.py advisories --fix`.
