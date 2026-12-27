# Security

Please report a vulnerability to security@drthimble.com, not in a public issue.

Colliculus is meant for one person on their own computer. What protects it:

- The pages answer only on `127.0.0.1` and `localhost`, to a browser that opened the start address
  with the app's key.
- `/mcp` wants a bearer token. By default it, too, is reachable from this computer only; with `host
  = "0.0.0.0"` from other computers and containers as well, unencrypted. Do not expose it to the
  internet.
- The key and the token lie in `secrets/` of the instance folder, readable by you alone.
- Titles and questions come from your chats and may hold text of others. In the prompts they stand
  between marks as data, and agents are told the same; no such rule is a guarantee with a language
  model. Colliculus itself can do nothing but keep questions: it has no web access of its own and
  writes to no wiki.
- The app's log holds no question, no answer and no key.
