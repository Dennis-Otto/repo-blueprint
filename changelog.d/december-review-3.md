### Bug fixes

- **A bot of the schedule that has used up its rate limit no longer mails you:** the nightly look of the bot-health bot and the six-hourly run of the branch bot end with a notice then, *The rate limit is used up*, as their next run does the work. After any other event, such as the end of a check, such a run still fails, as nobody repeats it.
