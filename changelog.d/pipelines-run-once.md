### Performance

- **The checks of the release pull request run once, before it merges,** no longer after every merge of the day: with auto-merge on, in the daily run and in a run of *Release* that you start. Until then nothing can merge it, as the required checks are missing, and the row *checks of the release* on it says why. If you merge your releases yourself, turn auto-merge on for the one you want, and it merges after one round of checks; the daily run also checks it once a day. In two weeks, nine repositories ran their CI 669 times for 107 releases.
- **A merge no longer repeats the CI of its pull request:** `main` first asks GitHub whether the pull request passed the very same files, and takes over its coverage report. In any doubt it runs as before, and so do every change of a lock file and the run of each week.
- **The Variants of the blueprint check no project twice:** an update from the latest release that gives the files of a new repository has no leg of its own.
