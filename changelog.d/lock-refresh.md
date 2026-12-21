### Bug fixes

- The weekly refresh of the lock files of npm and Composer merges by itself again. It no longer takes back a version that `main` got less than a week ago, such as a new playwright-core or the fix of a vulnerability, and no longer brings versions of the last days when a `package.json` asks for a young version exactly. It also leaves each package that `package.json` or `composer.json` names, such as Biome or Psalm, to that package's own update a week after its release, so a new formatter or a new finding of Psalm no longer holds the refresh with every other package in it.
