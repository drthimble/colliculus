# How it works

## Finding

Colliculus reads the chat files of Spine's home wiki: title, date, topics, and the short lists
**User questions**, **Open questions**, **Decisions** and **Rejected**. It never reads the prose of
a summary or a whole chat; questions made from those turned out to be about details.

- **Recurring questions** show only over the whole history. So every four weeks all chats of the
  last twelve months are looked at together, one line each. A question counts as recurring once you
  asked it on three different days; the talk in which your agent asked it does not count.
- **New chats** are read once ten are waiting, or one has waited for three days. They ask a question
  again, which adds their date to it, or bring a new one. A chat never changes the text of a
  question.

- **Contradictions** come from other wikis than the home wiki, those you tick under **Settings ›
  Contradictions**. Spine lists on their topic pages what is still open: statements that cannot both
  hold. Each entry is judged once, as soon as it appears; what only you can decide becomes a
  question, in a list of its own per wiki. When the entry leaves its page, a question you have not
  answered leaves too.

The very first search reads every chat. The app looks every five minutes whether something is due;
**Search now** does everything at once.

If the language model cannot be reached, Colliculus tries again after one hour, then four, then once
a day, and goes on where it stopped. What the model has no usable answer for is tried in smaller
parts, and in the end left out.

## Growing

Only your answers lead a question on. What came out of a talk is looked at an hour later, or with
**Search now**, and the language model thinks about whether something follows: often nothing,
usually one question, sometimes several. If the agent passed on questions that came up in the talk,
those are taken instead, at once.

An ordinary question is settled with its answer. A recurring one stays and comes back in the rhythm
in which you asked it, after four weeks at the earliest.

## Settling a contradiction

Your agent gets both statements with their sources. It is told to read them and to look for anything
newer before it asks, and then either proposes to close the question or puts both sides to you; you
decide.

Colliculus changes no wiki. It keeps what came out until Spine fetches it with `colli corrections`,
which prints it with the topic, subject and sources of the contradiction. So the result reaches the
very page it belongs to, wherever Spine files the talk itself. **Delete** and **Never again** reach
Spine as well, without a text: it takes the contradiction off the page and leaves open what holds.
**Later** tells it nothing. That happens once Spine fetches it, where that is turned on; in a
shared wiki only the maintainer's Spine takes a contradiction off without a text. A page a person
wrote stays theirs to change.

Colliculus forgets all this once the contradiction has been missing from its page for a day, since
Spine may be writing the page anew. The question does not come back meanwhile, also when the page is
worded anew or cites your answer against a page a person wrote. A different contradiction from the
same chats is a new one.

## Choosing

There is no limit to how many questions are kept, and the language model gives no marks. The order
is a small sum: on how many days you asked a question, how much goes on around its topic, how fresh
it is. An area that just had its turn waits a little. What is never touched sinks, and may never be
asked.

The page **What you like** holds three texts: your own words, a short text the language model keeps
from how you react, and the questions never to ask again. Every search reads them; your agent gets
the first two.

## What it costs

Measured with 1,057 chats and a local model that thinks:

| | tokens in | tokens out | time |
|---|---|---|---|
| the first search, all chats | 286,000 | 407,000 | 41 minutes |
| a search for recurring questions | about 40,000 | about 60,000 | about 5 minutes |
| an answer with its follow-up question | 400 | 1,000 | 8 seconds |

With `thinking = false` it is much faster, and finds clearly less: three recurring questions instead
of eleven.

What is kept where: [the instance folder](app.md#the-instance-folder).
