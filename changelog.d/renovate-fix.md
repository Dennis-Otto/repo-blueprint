### Features

- A pull request of Renovate that fails a required check in the code of the project, as when an update changes how a dependency behaves, gets its fix from the AI engine of the issue assistant: a pull request of its own holds the update and the fix and merges itself once every check passes, and Renovate then closes its own. It takes no fix that switches off or loosens a check or takes something out of a test. It runs where the environment `issue-assistant` has the key of the engine, as the checklist says, and the variable `RENOVATE_FIX` set to `off` turns it off.
