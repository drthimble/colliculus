# Security

## Reporting a vulnerability

Please do not report security problems in a public issue. Write to
**security@drthimble.com** instead, with what you found, how to reproduce it and which version
of Colliculus you use (`CHANGELOG.md` names the releases).

This is a private project with best-effort support: I will answer as soon as I can, but I make no
promise on response times, and there is no bug bounty. Once a fix is released, I am glad to name
you in the changelog if you want.

## Supported versions

Only the latest release gets security fixes. A fix in Spine, Thalamus or Colliculus
comes with a new Dr.Thimble build.

## What protects it

Colliculus is meant for one person on their own computer:

- The pages answer only on `127.0.0.1` and `localhost` and only to this computer, to a browser that
  opened the start address with the app's key. What a reverse proxy on this computer passes on counts
  as from this computer.
- `/mcp` wants a bearer token. By default it, too, is reachable from this computer only; with `host
  = "0.0.0.0"` from other computers and containers as well, unencrypted. Do not expose it to the
  internet.
- The key and the token, the questions and the log lie in the instance folder. The app creates
  it, and in it the key and token files, the logs and the database, so that only your own user account
  can read them (macOS, Linux).
- Titles and questions come from your chats and may hold text of others. In the prompts they stand
  between marks as data, and agents are told the same; no such rule is a guarantee with a language
  model. Colliculus itself can do nothing but keep questions: it has no web access of its own and
  writes to no wiki.
- The app's log holds no question, no answer and no key.
