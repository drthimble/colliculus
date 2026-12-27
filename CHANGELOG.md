# Changelog

What changed in each release of Colliculus. A release counts major.feature.bugfix on its own, apart
from Spine's and Thalamus'; each entry says which Spine it works with.

## Unreleased

Works with a Spine that writes the section "User questions" into its chat files.

- The first version: finds recurring and new questions in the chat files of Spine's home wiki,
  offers them to agents over MCP, makes follow-up questions from the answers, and shows and sorts
  them in the browser.
- The overview, the start page: the next question, when questions last came up and when you last
  answered one, and Spine, to open or to start. Spine starts Colliculus with **Start Colliculus with
  Spine** and enters the path of its `spine.toml`; the settings show it.
