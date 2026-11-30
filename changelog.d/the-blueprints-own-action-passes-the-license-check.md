### Bug fixes

- An update of the blueprint no longer stops at the license check of the dependency review when the license of the issue assistant, whose action and reusable workflows the blueprint's workflows run, isn't one that your project allows: the review lets them pass by their names, next to the entries of your `.github/dependency-review.yml`, and checks every other dependency as before. An existing repository needs no step: the update that brings this release passes its own review.
