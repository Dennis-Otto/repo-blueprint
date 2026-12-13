### Bug fixes

- **Harden-Runner v2.24.0 in every workflow:** its agent asks `cloudflare-dns.com` when a lookup at `dns.google` fails, instead of taking itself away again and stopping the job, and no longer looks up the `productionresultssa*` hosts of GitHub one by one at the start, which were most of those lookups. No workflow may pin a version below it. When a job still stops because a lookup failed at both resolvers, its annotation names the host, also when `dns.google` answered with something that isn't JSON, where it named none before.
