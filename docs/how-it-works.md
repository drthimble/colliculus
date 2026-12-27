# How it works

## Finding

Colliculus reads the chat files of Spine's home wiki: title, date, topics, and the short lists **User questions**,
**Open questions**, **Decisions** and **Rejected**. It never reads the prose of a summary or a whole chat; questions made
from those turned out to be about details.

- **Recurring questions** show only over the whole history. So every four weeks all chats of the last twelve months are
  looked at together, one line each. A question counts as recurring once you asked it on three different days; the talk in which
  your agent asked it does not count.
- **New chats** are read once ten are waiting, or one has waited for three days. They ask a question again, which adds
  their date to it, or bring a new one. A chat never changes the text of a question.

The very first search reads every chat. The app looks every five minutes whether something is due; **Search now** does
everything at once.

If the language model cannot be reached, Colliculus tries again after one hour, then four, then once a day, and goes on
where it stopped. What the model has no usable answer for is tried in smaller parts, and in the end left out.

## Growing

Only your answers lead a question on. What came out of a talk is looked at an hour later, or with **Search now**, and the language model thinks
about whether something follows: often nothing, usually one question, sometimes several. If the agent passed on questions
that came up in the talk, those are taken instead, at once.

An ordinary question is settled with its answer. A recurring one stays and comes back in the rhythm in which you asked it,
after four weeks at the earliest.

## Choosing

There is no limit to how many questions are kept, and the language model gives no marks. The order is a small sum: on how
many days you asked a question, how much goes on around its topic, how fresh it is. An area that just had its turn waits
a little. What is never touched sinks, and may never be asked.

The page **What you like** holds three texts: your own words, a short text the language model keeps from how you react,
and the questions never to ask again. Every search reads them; your agent gets the first two.

## What it costs

Measured with 1,057 chats and a local model that thinks:

| | tokens in | tokens out | time |
|---|---|---|---|
| the first search, all chats | 286,000 | 407,000 | 41 minutes |
| a search for recurring questions | about 40,000 | about 60,000 | about 5 minutes |
| an answer with its follow-up question | 400 | 1,000 | 8 seconds |

With `thinking = false` it is much faster, and finds clearly less: three recurring questions instead of eleven.

## What is kept where

Everything lies in the instance folder: on macOS `~/Library/Application Support/colliculus`, on Linux
`~/.local/share/colliculus`, on Windows `%LOCALAPPDATA%\colliculus`.

| | |
|---|---|
| `colliculus.toml` | the settings |
| `colliculus.db` | the questions, where they come from, your answers |
| `taste/` | the three texts of the page **What you like** |
| `secrets/` | the app's key, the token of `/mcp`, a key of a language model of your own |
| `logs/` | the app's log, without questions or answers |

A deleted question leaves nothing in the database once the language model has taken note of your reaction (after five of
them). A chat you delete in Spine disappears here as well at the next search, with every question that came from it alone
and was never answered. As long as a file of the wiki cannot be read, nothing disappears; the page says so.
