### Bug fixes

- **The weekly refresh of npm writes a lock file that `npm ci` takes:** since 1.33.0, the refresh built a `package-lock.json` again from that of `main` in which a package could lack a package that it needs, so that `npm ci` refused it and the refresh failed its checks, as that of a Cloudflare Worker did, where vite needs its own rolldown below it. A package below another one now goes with that one when the refresh moves it, and npm builds the lock file again from what it wrote until each package finds what it needs.
