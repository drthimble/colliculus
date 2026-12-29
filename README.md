# <img src="colliculus_app/web/static/colliculus-day.svg" alt="" width="72" align="absmiddle"> Colliculus

**Colliculus finds the questions worth asking in your own AI chats**, keeps them, and lets them
grow with your answers.

If you talk a lot with AI assistants, some questions come up again and again, others are left lying,
and a few you never said out loud: *Is there something better for me by now? Did I ever use what I
built? What is it for?* Colliculus collects them from the summaries Spine writes of your chats. When
you have a moment, you ask your agent for one or two and talk about them.

[![A tour of Colliculus' app: the questions it found, a talk with an agent about one, and what came out of it](docs/images/colliculus-tour.gif)](docs/colliculus-tour.md)

Too fast? [The same tour, step by step](docs/colliculus-tour.md).

- **Your agent asks.** It takes a question over MCP, looks into your notes first, and asks you
  together with what it found. There is no field for an answer: a talk often needs a look into your
  notes or a web search, and it comes back through Spine as a chat of its own.
- **Questions grow.** What came out of a talk can lead to further questions. One that stays open for
  years can come back after each answer, as often as you say. You can enter your own as well.
- **Your browser sorts.** See the questions, put them off, delete them, or have one never asked
  again.
- **It stays with you.** One app for one person, on your computer. It never writes to a wiki or into
  Spine's files, and it talks to no one but your language model.

## Spine, Thalamus, Colliculus and Dr.Thimble

[Spine](https://github.com/drthimble/spine) collects your chats with AI tools and writes them
into Hindsight banks and git wikis; [Thalamus](https://github.com/drthimble/thalamus) is the MCP
server that lets your agents read them, with a token and rights per agent;
[Colliculus](https://github.com/drthimble/colliculus) finds the questions in them that are worth
talking about, and your agent asks you; [Dr.Thimble](https://github.com/drthimble/drthimble)
installs all three together. Colliculus needs Spine; it works without Thalamus,
as long as your agent reaches your notes in another way.

Colliculus reads the home wiki and the language model from Spine's `spine.toml` and writes into
neither. Spine can start Colliculus, and Colliculus can start Spine.

## What you need besides

| | For | Without it |
|---|---|---|
| **[Spine](https://github.com/drthimble/spine)** with a home wiki, in a version that writes the section **User questions** into its chat files | the chats the questions come from | Colliculus finds nothing |
| **An LLM** (any OpenAI-compatible server); Spine's, unless you name another | finding questions, and what follows from an answer | the questions already found stay, no new ones come |
| **An agent that speaks MCP over HTTP** and reads your wikis or your memory as well, for instance through Thalamus | talking about the questions | you can only sort them in the browser |

## Install

> **Not released yet.** 0.1.0 is in development: it is neither on PyPI nor in a released Dr.Thimble.
> To try it now, install it from source, from the branch `develop`, beside a Spine that is also from
> its `develop`.

- **Users:** install [Dr.Thimble](https://github.com/drthimble/drthimble); it brings Colliculus along.
  Then switch on **Start Colliculus with Spine** in Spine's settings, page **Data & instance**: it
  starts Colliculus and tells it where Spine lies.
- **From PyPI:** `uv tool install drthimble-colliculus`, beside a [Spine](https://github.com/drthimble/spine)
  you have already.
- **From source:** with [uv](https://docs.astral.sh/uv/), pinned to the committed `uv.lock`
  (Python 3.14 or later):

  ```bash
  git clone -b develop https://github.com/drthimble/colliculus.git
  cd colliculus
  uv sync --locked
  ```

## Quick start

```bash
uv run colli app    # or just: colli app, when installed
```

The browser opens. If Spine lies in its usual folder, Colliculus finds it by itself; otherwise start
it once with `colli app --include /path/to/spine.toml`. The first search reads all your chats and
may take an hour; you can close the page meanwhile.

Then connect your agent on the page **Access** ([docs/clients.md](docs/clients.md)) and ask it: *"Do
you have a question for me?"*

## Commands

| Command | What it does |
|---|---|
| `colli app` | starts the app, or opens the one that runs already |
| `colli app --no-browser` | the same without opening the browser |
| `colli app --url` | prints the address of the running app; it holds the key, so keep it to yourself |
| `colli app --quit` | stops it |
| `colli run` | searches once, now, all chats, without the app |
| `colli run --dry` | the same on a copy: shows what it would find and changes nothing |
| `colli corrections` | prints what became of the contradictions, as JSON for Spine |

## Documentation

- [docs/app.md](docs/app.md): the app: its pages, starting and stopping, what is kept where.
- [docs/clients.md](docs/clients.md): connecting Claude Code, Claude Desktop, Hermes Agent and
  others, and the tools.
- [docs/how-it-works.md](docs/how-it-works.md): how questions come about, grow and are chosen, and
  what a search costs.
- [docs/architecture.md](docs/architecture.md): how it fits together, the module map, the glossary,
  the invariants.
- [`colliculus.toml.example`](colliculus.toml.example): every key of the configuration, with its
  default.

## Development

```bash
uv sync --locked
uv run pytest -q
uvx ruff check
```

The tests need neither a language model nor the network. They run on Linux and Windows on every push
that changes code, and on macOS on the maintainer's own Mac before every release.

`main` holds the releases, work happens on `develop`. What changed in each release is in
[CHANGELOG.md](CHANGELOG.md).

## About this project

Thalamus, Spine, Colliculus and Dr.Thimble are a private project by Dr. Thimo-Christian Göllnitz.
Most of the code was written by AI coding agents (Claude Code), steered, reviewed and tested by me;
the design documents behind that work are in
[Dr.Thimble's repository](https://github.com/drthimble/drthimble/tree/main/docs/superpowers), in German.
Support is best effort: issues are welcome, but there are no guarantees on response times, and I do
not take outside contributions for now. To report a security problem, see
[SECURITY.md](SECURITY.md). Licensed under the [Apache License 2.0](LICENSE).

<!-- mcp-name: io.github.drthimble/colliculus -->
