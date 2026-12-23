### Bug fixes

- **A release publishes with its merge again.** GitHub copies the sign-off of every commit of a pull request into the message on `main`, and since 1.36.0 the one of the release pull request held words at which GitHub starts no workflow. The release bot now makes the branch one commit of its own, whose message never holds them when it merges.
- **The check of the title also reads the lines `Signed-off-by` and `Co-authored-by` of the commits,** which the merge takes into its message, and fails for words in brackets such as *skip ci*.
- **A merge for which GitHub started no run of Release is found:** the branch bot looks in each of its runs, and starts Release for it.
