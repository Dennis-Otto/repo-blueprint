### Bug fixes

- A new Cloudflare Worker starts with ws 8.23.1, which fixes an advisory, through an override in `package.json` that Renovate removes once miniflare asks for that version itself.
- A new Electron app starts with a green OSV-Scanner: its `osv-scanner.toml` accepts, one by one and for a month, the advisories of tar and glob, which come only with the tools that build its installers and whose fixed versions none of those tools asks for yet.
- The comments of the rules of Renovate and the pages say that the fix of a vulnerability comes at once for a package that a manifest such as `package.json` names, and that an indirect one comes with the weekly refresh of the lock files, or with an override.
