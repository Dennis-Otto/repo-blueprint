### Bug fixes

- The issue "An acceptance of advisories in osv-scanner.toml ends soon" closes by itself: `.github/prose/osv-scanner.toml` and the `osv-scanner.toml` of a new Cloudflare Worker no longer accept GHSA-fc5q-39xc-vjpf of picomatch, which GitHub withdrew on 2026-11-18 as no security issue, so no acceptance ends on 2026-12-17 any more. An existing Cloudflare Worker deletes the entry for GHSA-fc5q-39xc-vjpf from its own `osv-scanner.toml`, which an update leaves alone.
- That issue and the comments of the `osv-scanner.toml` files name the job that keeps it, *dependabot alerts* of the workflow *Release*, which runs on every push to `main` and every day, instead of a weekly run of OSV-Scanner.
