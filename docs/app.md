# The app

`colli app` is a small web app on your own machine. It serves the pages on `127.0.0.1`, opens them
in your browser, and offers your agents `/mcp` on the same port. It speaks English or German, and is
light or dark as your system is set.

- **Overview**, the start page: the question that comes first, when questions last came up, with the
  last search, and when you last answered one. It does not count what is open: the list is an offer,
  not a to-do list. **Search now** looks for new questions. The card **Server** says who reaches
  `/mcp`; the card **Companion apps** says whether Spine runs, and opens or starts it,
  and whether Thalamus runs, and opens it.
- **Questions**: the open ones, the most fitting first. **Talk about it** copies a sentence for your
  agent; **Later**, **Delete** and **Never again** sort them. **Repeat every … days** has a question come
  back after each answer and keeps it from being deleted; 0 asks it once. On top you enter questions
  of your own.
  For a contradiction, **Delete** and **Never again** also have Spine take it off its wiki page.
- **Discussed**: what you talked about, what came out, and which questions followed. A number of days brings one
  back; until that day it stays here, with the day. The list is folded and grouped by month, 25 to a page;
  **Closed** and **Coming back** narrow it down, and the search finds words in the questions and in what
  came out.
- **What you like**: your own words, what the language model noted of your reactions, and the
  questions never to ask again.
- **Access**: the token and what each client needs to connect ([clients.md](clients.md)).
- **Settings**: which Spine Colliculus reads, how often to search, **Whole search now**, a language model of its own, and
  who reaches `/mcp`.
- **Spine**: opens the running Spine in a new tab.
- **Thalamus**: the same for Thalamus, only while **Start Thalamus with Spine** is on in Spine (`[app] thalamus`
  in its `spine.toml`). Colliculus neither starts nor stops it; Spine does.

## Starting and stopping

```bash
colli app                                    # the instance in your user folder
colli app --config ~/colli/colliculus.toml   # the instance of that file's folder
colli app --include ~/spine/spine.toml       # enter this spine.toml, then start
colli app --no-browser                       # serve, but do not open the browser
colli app --url                              # print the start URL of the running app
colli app --quit                             # stop it
colli app --backup-list                      # print what an update must save
```

Spine starts Colliculus as well, with `colli app --include <spine.toml> --no-browser`, once **Start
Colliculus with Spine** is on in its settings. Quitting Spine does not stop Colliculus: your agents
use it with Spine closed as well. The other way round, the overview starts Spine with
`spine-app --config <spine.toml> --no-browser`, its output in `logs/spine.log`, and never stops it.

`colli app --backup-list` is for Spine's update: it prints one JSON object with the database, the
config file, `secrets/` and `taste/` of the instance, as far as they are there, and the build of the
installed Colliculus. It creates nothing and does not read the config file. The paths are absolute,
with links resolved; if it cannot look at one of them, it says why and exits with 2.

`colli corrections [--config PATH]` is for Spine: it prints what became of the contradictions of the
wikis ticked in **Settings**, as JSON, whether the app runs or not
([how it works](how-it-works.md#settling-a-contradiction)).

Colliculus reads **one Spine**: the path `--include` enters takes the place of the one before, and
the pages only show it. A start from another Spine therefore turns Colliculus to that one, and the next
search forgets the questions that came from chats of the first alone and were never answered, but keeps
your own and those that repeat. What it judged in a wiki of the first is forgotten at once when the other
one has a wiki of the same name in another folder. The same happens when you move the folder of a wiki:
its open contradictions are asked anew, and an answer Spine has not fetched yet is not handed over. So let
Spine run once before you move it.

`colli app --quit`, `colli app --url` and a second start cannot reach a running app whose key
`secrets/app.secret` is gone: they say so and end with exit code 2. Quit it on its page.

There is one app per instance: a second start opens the one that runs. The start URL holds the
app's key, so keep it to yourself. **Quit** in the sidebar stops the app for your agents as well.
The port is fixed (`8750`, under **Settings**), since the clients know it: a taken port stops the
start.

## The instance folder

Without `--config` everything lies in one folder of your user: on macOS
`~/Library/Application Support/colliculus`, on Linux `~/.local/share/colliculus`, on Windows
`%LOCALAPPDATA%\colliculus`.

| | |
|---|---|
| `colliculus.toml` | the settings |
| `colliculus.db` | the questions, where they come from, your answers |
| `taste/` | the three texts of the page **What you like** |
| `secrets/` | the app's key, the token of `/mcp`, the key of a language model of its own |
| `logs/` | the app's log, without questions or answers; the output of a Spine started here |
| `app.lock`, `app.json` | one app per instance, and where it runs |

This folder, `secrets/`, `logs/` and the database are created so that only your own user account can
read them (macOS, Linux). In it each start also takes the rights of others from the database, `taste/`,
`secrets/` and `logs/`; in a folder you chose with `--config`, what is there already keeps its rights.

A deleted question leaves nothing in the database once the language model has taken note of your
reaction (after five of them); of a contradiction, subject, topic and sources stay until it has left
its wiki page. A chat you delete in Spine disappears here as well at the next
search, with every question that came from it alone and was never answered,
unless it repeats. As long as a file of the
wiki cannot be read, nothing disappears; the page says so.

What protects the app: [SECURITY.md](../SECURITY.md).
