### Bug fixes

- **The checks of a Node project have 30 minutes instead of 15:** the jobs *check (node)* and *check (newest Node)* run the whole end-to-end test of an Electron app in Electron, which grows with each feature. In Promptline green runs took up to 15 minutes, and about one run in four on a slower runner was cancelled at the limit and passed only when it ran again.
