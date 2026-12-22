### Bug fixes

- **The daily release keeps its turn:** a merge during a release cancelled the waiting daily run, or a run that you started to release at once, without a word. The runs of *Release* now wait in line, and so do those of the Chrome Web Store.
- **An outage of GitHub fails no title that is right:** when GitHub fails while the bot sets the labels, the check *conventional title* tries again and then passes with a notice, instead of telling you that the title is no Conventional Commit. A label that the repository lacks gets an explanation of its own.
- **A release can't stay a draft behind a green run:** when GitHub doesn't answer the second try of a failed release, the run fails and says so, instead of finding no draft to finish. The delivery to the Chrome Web Store tells an outage from a repository without a release in the same way.
- **Register the app** (Nextcloud) says what is wrong and what to do: no certificate issued yet, one that has expired or belongs to another app, or a registration that the App Store refuses.
- **The fix of a Renovate update** fails when it can't list what the AI engine changed, instead of saying that it changed nothing.
