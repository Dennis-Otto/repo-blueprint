### Bug fixes

- Renovate brings the npm packages of Playwright in a pull request of their own, apart from the other npm tools: in one group with them, npm got the week of the other tools as `--before`, found no Playwright that old, installed every tool without the week and Renovate warned of it.
