### Bug fixes

- **A registry or a host that failed opens no issue of flaky tests:** a job whose command broke where Docker Hub answered the pull of an image with a 502 or its limit, or where curl couldn't resolve or reach a host such as nextcloud.com, and which passed when it ran again, now counts as a failure outside the code: the summary of the run lists it under *Outside the code*, and it gets its row only when it comes back for the third time in 7 days. A host without a domain, such as a container of the job or `localhost`, stays the code's own.
