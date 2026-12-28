# Connecting clients

The page **Access** shows the token and what each client needs: a command for Claude Code, a block
for Claude Desktop, a command for Hermes Agent, the address and header for any other client that
speaks MCP over HTTP. There is one token for all your clients; **Create new token** locks out every
client that still has the old one.

A client on the same computer needs nothing else. For one in a container or on another computer,
choose **all addresses** under **Settings** › **Server**, restart the app, and put this computer's
address in place of `127.0.0.1`.

**Hermes Agent** takes its command in the app and in the terminal, and asks for the token:

- Hermes Desktop, or Hermes in the browser (`hermes webapp`): under Capabilities → Connectors choose
  "Add MCP server" ("Add your own" in some views) and paste the command into the top field. The type
  must be "Streamable HTTP": only then is there a field for the token. Set Auth to "Bearer token",
  enter the token and save.
- Terminal: run the command on the computer Hermes runs on and enter the token when Hermes asks.

Hermes itself calls the address, not your browser: if it runs on a server or in a container,
`127.0.0.1` is that server or container. It keeps the token in `~/.hermes/.env` as
`MCP_COLLICULUS_API_KEY`; after **Create new token**, change that line, since `hermes mcp add` keeps
a token it finds there.

Give the agent access to your wikis or your memory as well: it looks there before it asks you.

## What the agent gets

| Tool | What it does |
|---|---|
| `next_questions` | the most fitting questions, a few more than wanted, each with what is known: how often you asked it, earlier answers, the questions that led to it and the chats it comes from. `topic` narrows them, `id` gets exactly one |
| `answer_question` | notes what came out of a talk; `followups` are questions that came up in it and stayed open |
| `mark_question` | `later`, `delete` or `never`; one that repeats can only be put off |
| `repeat_question` | has a question come back 1 to 365 days after each answer; only you can end that, in the browser |
| `add_question` | keeps a question of your own, in your words |

## How it is told to ask

1. **Look first, then ask.** It searches your notes once and puts the question together with what it
   found and what it suggests. What it found is no answer: only what you confirm counts.
2. **No web search by itself.** If the answer lies outside, it proposes a search, shows the exact
   text it would send out, and waits for your yes. If you change the text, it uses yours.

These rules stand in the server's instructions, in the tool's description and beside the questions
of every result. They make it likely, not certain: whether an agent may use the web at all is a
setting of the agent.
