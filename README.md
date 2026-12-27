# Colliculus

Colliculus finds the questions worth asking in your own AI chats, keeps them, and lets them grow with your answers.

If you talk a lot with AI assistants, some questions come up again and again, others are left lying, and a few you never
said out loud: *Is there something better for me by now? Did I ever use what I built? What is it for?* Colliculus
collects them from the summaries [Spine](https://github.com/drthimble/spine) writes of your chats. When you have a
moment, you ask your agent for one or two and talk about them.

- **Your agent asks.** It takes a question over MCP, looks into your notes first, and asks you together with what it
  found. There is no field for an answer: a talk often needs a look into your notes or a web search, and it comes back
  through Spine as a chat of its own.
- **Questions grow.** What came out of a talk can lead to further questions. A question you keep coming back to stays
  and returns in the rhythm in which you asked it.
- **Your browser sorts.** See the questions, put them off, delete them, or have one never asked again.
- **It stays with you.** One app for one person, on your computer. It never writes to a wiki or into Spine's files, and
  it talks to no one but your language model.

Colliculus is part of [Dr.Thimble](https://github.com/drthimble/drthimble), and largely written by AI agents.

## What you need

- Python 3.14 and [uv](https://docs.astral.sh/uv/)
- Spine with a language model and a home wiki. Its chat files must have the section **User questions**, which newer
  versions of Spine write.
- An agent that speaks MCP over HTTP, with access to your wikis or your memory as well, for instance through
  [Thalamus](https://github.com/drthimble/thalamus)

## Start

```bash
uv sync
uv run colli app
```

The browser opens. If Spine lies in its usual folder, Colliculus finds it by itself; otherwise name its `spine.toml`
under **Settings**, or start with `uv run colli app --include /path/to/spine.toml`. The first search reads all your chats
and may take an hour; you can close the page meanwhile.

Then connect your agent on the page **Connect** ([docs/connect.md](docs/connect.md)) and ask it: *"Do you have a question
for me?"*

| Command | What it does |
|---|---|
| `colli app` | starts the app, or opens the one that runs already |
| `colli app --no-browser` | the same without opening the browser |
| `colli app --url` | prints the address of the running app; it holds the key, so keep it to yourself |
| `colli app --quit` | stops it |
| `colli run` | searches once, now, without the app |
| `colli run --dry` | the same on a copy: shows what it would find and changes nothing |

How questions come about, what a search costs and what is kept where: [docs/how-it-works.md](docs/how-it-works.md). All
settings: [colliculus.toml.example](colliculus.toml.example).

## Development

```bash
uv run pytest -q
uvx ruff check
```

The tests need neither a language model nor the network. Apache License 2.0, see [LICENSE](LICENSE).
