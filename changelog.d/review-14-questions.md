### Bug fixes

- Copier no longer stops in the middle of its questions, with every answer lost, when a new owner names a release app of their own, or when a name has no Latin letter, such as one in Japanese: it asks for the IDs of the app and the name of the repository instead.
- A new owner can no longer choose the Renovate workflow of the blueprint, which runs for the blueprint's owner alone and left the new repository without updates.
- The names of a repository, a package and a namespace keep the umlauts and accents of the project's name in Latin letters: *Müller Café* gives `mueller-cafe`, no longer `m-ller-caf`.
- A new repository of another owner starts without a sponsor button, whose page most accounts don't have; name the account at the question to get it. An existing repository keeps its answer.
- The release app that `app register` makes asks for *Checks* only to read and no longer for *Secrets*, as no bot uses more. For an app that exists, you can lower both on its settings page.
- The dashboard counts every release of the last 90 days, where it stopped at 100, takes the first answers from all issues of others in that time, where it saw only those among the newest 100 issues and pull requests, and tells a screen reader what each symbol means.
