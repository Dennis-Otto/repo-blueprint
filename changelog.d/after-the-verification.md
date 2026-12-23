### Bug fixes

- **A release goes on its way after its verification again.** Since 1.36.0, the Rollout of the blueprint and the delivery of an extension to the Chrome Web Store waited for an event that GitHub never sends after a run that the token of a job started. The verification starts them itself now.
- **A verification that fails after a release gets its second try and its issue within minutes,** and so do the Rollout and the delivery that it starts. They waited for the nightly look of the bot-health bot.
- **A release that nothing follows no longer stays unnoticed.** When a release is public for two hours and its verification, the Rollout or the delivery to the store has had no run, the bot-health bot starts it and opens an issue.
