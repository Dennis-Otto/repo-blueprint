### Bug fixes

- **No beta of a version that nobody named:** with `BETA_CHANNEL`, a moment in which GitHub failed the look at the next version gave a signed release named `vnull-beta.1`. The release bot stops there now, with the error of GitHub.
- **The bots sit out an outage in which GitHub answers with the page of a gateway:** the GitHub CLI has other words for it than for an *HTTP 502*, so the bots after the checks, the branch bot and the labels of a title took it for a refusal, and each run failed and mailed you. The sync of the issue assistant called a release of its own unattested then.
- **The verification of a release doesn't pass on an error of GitHub:** it took the text of the error for a newer release that HACS offers, called a signed commit unsigned, and, in its weekly run, a repository in an outage one without a release. It asks three times now, and says what GitHub didn't tell.
- **A merge publishes its website also when GitHub fails for a moment:** one failed look at GitHub Pages counted as a repository without them, and the website stayed as it was until the next merge, with a green run.
- **A release is announced in the discussions also when GitHub fails the look at its announcement,** which counted as announced.
- **The reason of a missing installer, and the day on which a version went to the Chrome Web Store,** are no longer the text of an error of GitHub.
