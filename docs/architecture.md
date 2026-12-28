# Architecture

How Colliculus' parts fit together, the words it uses, and what must stay true. What it does with
the chats, and what that costs, is in [how-it-works.md](how-it-works.md); every key of
`colliculus.toml` is in [`colliculus.toml.example`](../colliculus.toml.example).

## The big picture

```
 Spine's spine.toml ─▶ home wiki (chat files, read only) ─▶ chats
                   ├─▶ chosen wikis (data of the topic pages, read only)
                   └─▶ language model ◀──────────────┐        │
                                                     │        ▼
              worker (every few minutes)  ─▶ runner: answers, recurring, news,
                                                     │        contradictions, taste
                                                     │
                                                     ▼
                                 store (colliculus.db) and taste/ (three texts)
                                                     ▲
                          ┌──────────────────────────┼──────────────────────────┐
         /mcp: agents take and answer     pages: the user sorts     colli corrections: Spine
                 questions                         them              fetches what came out
```

One process serves the pages and `/mcp` on one port and searches in a thread of its own. The core
(`colliculus/`) knows nothing of the app (`colliculus_app/`), its pages, its tools or the instance
folder: it gets the folder, the store and a function that loads the config. Pages and tools share
one `Store`, which lets one thread in at a time.

## Module map

**The core** (`colliculus/`)
- `config.py`: `colliculus.toml` into a `Config`. `config_edit.py`: changes the file, keeping its
  comments, only when it would load afterwards (`toml_file.py`: how). `spine.py`: what comes from
  Spine's `spine.toml`, the home wiki's folder and the language model.
- `chats.py`: the chat files of the home wiki. `store.py`: `Store`, the questions with their chats
  and answers, which ones repeat or are the user's own, the chats read so far, the user's
  reactions. `taste.py`: the three texts of the page
  **What you like**.
- `runner.py`: one run, what is due and in which order; `worker.py`: the thread that starts it.
- The ways to questions, each a prompt in `prompts/` and a check of the answer: `recurring.py`,
  `news.py`, `contradictions.py`, `followup.py`; what they share is in `material.py`.
- `corrections.py`: what became of the contradictions, read for Spine without a `Store`.
- `llm.py`: one JSON call with one repair round. `choose.py`: which question comes first.

**The app** (`colliculus_app/`; see [app.md](app.md))
- `cli.py`: the command `colli`, with `app`, `run` and `corrections`. It is in the app, not in the
  core as Spine's, since all of them work on an instance.
- `launcher.py`: the start of `colli app`, one app per instance; `instance.py`: the instance folder;
  `running.py`: finding and quitting an app that already runs; `names.py`: what is Colliculus' own in
  those two; `token.py`: the token of `/mcp`.
- `mcp.py`: the tools of the agents (FastMCP).
- `web/`: the pages (Starlette, Jinja, htmx), one module per page (`overview.py`,
  `questions.py`, `done.py`, `taste.py`, `connect.py`, `settings.py`), the link to Spine and its
  start (`spine.py`), the link to Thalamus (`companion.py`), the guards of a web app on `127.0.0.1`
  (`security.py`), the start URL and quitting (`session.py`), the request's language
  (`language.py`), the folded sidebar (`sidebar.py`); `names.py`: what is Colliculus' own in the
  last five. `state.py`: what the routes share.
- `i18n/`: the texts, `en.toml` (the reference) and `de.toml`.

**The tests** (`tests/`): `test_<module>.py` for the core, `test_app_<module>.py` for the app;
`wiki_helpers.py` writes a small home wiki, `fakes.py` has a language model with prepared answers.

## Shared with Spine and Thalamus

These files are the same byte for byte; a change goes to every app that has them, and Dr.Thimble builds
no zip while they differ:

- in all three: `instance.py`, `running.py`, `toml_file.py`; below `web/` `static/base.css` (the look),
  `static/htmx.min.js`, the icons of the three apps (`static/<app>-day.svg`, `static/<app>-logo.svg`),
  `templates/locked.html` and `templates/bye.html`;
- in Thalamus: `i18n/__init__.py`; below `web/` `security.py`, `session.py`, `language.py`, `sidebar.py`,
  `companion.py` and `templates/` `forbidden.html`, `companion.html` and `_companion.html`.

`launcher.py`, `web/overview.py`, `web/spine.py`, `web/render.py`, `web/templates/base.html` and
`web/templates/_ui.html` are copies of Thalamus' with changes, as Thalamus runs on the same packages.
`config_edit.py` and `llm.py` do the same as their counterparts in Spine with code of their own.
`tests/fixtures/same-contradiction.json` is in Spine too: when an entry of a topic page is still the
contradiction the user decided on. Both test their own rule against it. The texts use Spine's words,
then Thalamus'.

## Glossary

- **Question**: what the user may want to talk about, with an id such as `q-7f3k`. It is **open**
  or **settled** (`done` in the code).
- **Evidence**: the chats a question comes from; `asked` says whether the user asked it there.
- **Recurring**: asked on three different days. After its answer the agent asks once whether it should
  come back; by itself it does not.
- **Repeated**: a question with a number of days (`every` in the code), after which it comes back from
  each answer. 0, the default, is asked once.
- **Own**: a question the user entered, in the browser or through an agent.
- **Contradiction**: an entry of a topic page whose sides cannot both hold (`conflict` in the code,
  as in Spine); **judged** once the language model has said whether the user has to decide it.
- **Correction**: what became of a contradiction's question, an answer or that the user put it away,
  kept for Spine until the entry has left its page. In the wiki, Spine's file in `_corrections/`.
- **List**: the open questions of one wiki; `home` for those from the chats.
- **Follow-up**: a question that came from the answer to another one, its **parent**.
- **Put off**: hidden until a day, by **Later** or, a repeated one, by its answer.
- **Run** or, on the pages, **search**: one pass over what is due.
- **Whole search**: a run that also searches the whole history for recurring questions before its weeks
  are over.
- **Taste**: the three texts that say what the user likes to be asked and what never again.
- **Client**: a program that connects to `/mcp`; **agent**: the one that talks with the user.
- **Home wiki**, **chat file**, **topic**: as in
  [Spine's glossary](https://github.com/drthimble/spine/blob/main/docs/architecture.md#glossary).

## Invariants

- Colliculus writes to no wiki and to no file of Spine. Spine fetches the corrections, as often as
  it likes; `colli corrections` only reads, takes no lock and creates nothing.
- A correction leaves only with its entry, not because it was fetched; an entry has left once it has
  been missing for a day.
- A chat never changes the text of a question; only the user's answers lead one on.
- A repeated question is never deleted: not by an agent, not in the browser, not with its chats. Only
  the browser sets its days back to 0. Questions in a wiki's list never repeat.
- A question is answered through an agent only, never in the browser.
- Of a deleted question nothing stays in the database once the language model has taken note of the
  reaction. Of one from a contradiction, subject, topic and sources stay until the entry has left its
  page; its text and the claims are gone at once. What is deleted in Spine disappears here, but never while a file of the wiki cannot be
  read.
- **Never again** goes into every prompt that makes questions, and is checked in code as well.
- Texts of chats stand in a prompt between marks, as data.
- The log holds no question, no answer and no key.
