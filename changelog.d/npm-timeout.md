### Bug fixes

- **A download of npm that stalls no longer costs the job:** when the registry of npm stopped answering, `npm ci` waited five minutes, as long as its step may take, so a check, a build of the website or a release failed until someone or a bot ran it again. Now a download that stalls ends after 30 seconds in every workflow, and `npm ci` gets a second try after one that failed or that ran for 90 seconds; a slow download that keeps moving still arrives. The dev container gives its downloads the same 30 seconds.
