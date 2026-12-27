### Bug fixes

- **A hiccup of GitHub no longer fails the check of a Home Assistant integration.** When HACS or hassfest can't reach GitHub or its image, the check `home-assistant` tries again, 10 and then 20 seconds later. A real fault of the integration still fails at once, with its message. When the third try fails too, the error says that something was out of reach, and the issue of flaky tests leaves it out.
