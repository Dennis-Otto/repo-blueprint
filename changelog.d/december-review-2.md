### Security

- **The AI of the issue assistant reaches only the hosts of the engine in use:** `.github/egress-firewall.yaml` named those of Codex, Gemini and Copilot as well, which no analysis with Claude needs. A repository that has set another engine in `.github/issue-assistant/config.toml` adds the hosts of that engine to the file again; the check *lint* names each that is missing.

### Bug fixes

- **A file of the project that you deleted stays deleted:** each update of the blueprint brought the deleted files of the sample code back, such as `src/greet.ts` of a Node project. The blueprint bot leaves them away now, and the summary of its run names them. It does so from the update after the one that brings this version.
- **An update of the blueprint that waits for you keeps the commits of the fix bot and the diagram bot:** the weekly run made the update anew without them, so the checks failed again and the bots committed once more.
- **The fix bot commits a fix of a file of up to 4 MB** instead of 1 MB, as the fix of an update of Renovate can hold already.
- **The page that wasn't found leads only to pages of its own website** when it looks for the page at an address without its `.html`.
- **The annotation of a decision record with a wrong number is at the record,** where the pull request shows it, instead of at the index.
- The notes of a release in the update pull request stay code where a block of code shows another one inside it.
