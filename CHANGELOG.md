# Changelog

What changed in each release of Colliculus. A release counts major.feature.bugfix on its own, apart
from Spine's and Thalamus'; each entry says which Spine it works with.

## Unreleased

- Every MCP tool says whether it only reads, may delete, or can be repeated safely (the MCP hints
  `readOnlyHint`, `destructiveHint`, `idempotentHint` and `openWorldHint`), so a client can ask you
  before a call that deletes and need not ask before one that reads.

## 0.1.0 (2027-01-01)

The first release. Works with Spine 2.3.x, which writes the section "User questions" into its chat
files; with an older Spine, Colliculus finds nothing.

- It finds questions in the chat files of Spine's home wiki: those you keep coming back to, over the
  last twelve months, and new ones from new chats. The first search reads every chat and may take an
  hour.
- Contradictions, if you want them: tick a wiki under **Settings › Contradictions**, and what its topic
  pages leave open becomes questions in a list of its own. Your agent reads both sides first.
- What you settle reaches the page the contradiction stands on: Spine fetches it with
  `colli corrections`. For a contradiction, **Delete** and **Never
  again** also mean: take it off the wiki page.
- Your agent asks them, over MCP: it takes a question with what is known about it, looks into your
  notes first, and notes what came out of the talk. It proposes a web search, but is told never to
  start one by itself.
- Questions grow: an answer can lead to further ones, and one that stays open for years can repeat:
  with **Repeat every … days** it comes back after each answer and cannot be deleted.
- It looks by itself whether there is something to search, every five minutes or as often as you set
  under **Settings**; with 0 only when you choose **Search now**. The long search through all
  chats runs every four weeks, or with **Whole search now** under **Settings**.
- You can enter questions of your own, in the browser or through your agent.
- `colli app --backup-list` names what an update must save: the database, the config file, the
  secrets and the texts of **What you like**.
- The app shows and sorts the questions in the browser, in English and German: put one off, delete
  it, or have it never asked again. On **What you like** you say what you want to talk about.
  **Discussed** keeps what came out, by month, with a search.
- Spine starts it with **Start Colliculus with Spine** and tells it where its `spine.toml` lies;
  Colliculus can open and start Spine, and links to Thalamus while Spine starts that too. By hand: `colli app --include <spine.toml>` once, then
  `colli app`.
- It runs on your computer and talks to no one but your language model and the agents you connect.
  It writes neither to a wiki nor into Spine's files.
