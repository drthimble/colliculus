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
under **Settings** you choose other minutes, or 0 for never. **Search now**
does at once what waits: new chats, answers, contradictions. The search for recurring questions only
runs along when its weeks are over; **Whole search now** under **Settings** starts it at any time.

If the language model cannot be reached or refuses every call, from the start or in the middle of a
search, Colliculus tries again after one hour, then four, then once a day, and goes on where it stopped.
What the model has no usable answer for, or refuses although a call without that text goes through, is
tried in smaller parts, and in the end left out.

## Growing

Only your answers lead a question on. What came out of a talk is looked at an hour later, or with
**Search now**, and the language model thinks about whether something follows: often nothing,
usually one question, sometimes several. If the agent passed on questions that came up in the talk,
those are taken instead, at once, but none that is open already or never to be asked again; the agent
is told which.

## Repeating

A question is settled with its answer, however often you asked it. A few stay open for years, such as
whether there is a better language model by now. For those, set **Repeat every … days** on the page
**Questions** or **Discussed**, or tell your agent: the question then comes back that many days after
each answer, with the earlier answers; until then it stands under **Discussed**. After an answer to a question you asked on three days or more,
your agent asks once whether it should come back.

As long as the number is above 0, the question cannot be deleted, neither by you nor by an agent, and
it stays when its chats are gone from Spine. An agent can set the number, but only you can set it back
to 0, in the browser. A question that was answered before is settled then.

Contradictions are asked once and have no such number, nor has any other question in a wiki's list.

## Questions of your own

Enter one on the page **Questions**, or tell your agent to keep it. It stays word for word as you
wrote it, without the language model, ranks with those you ask most often, and stays although no chat
belongs to it. If the same question is open already, that one becomes yours.

## Settling a contradiction

Your agent gets both statements with their sources. It is told to read them and to look for anything
newer before it asks, and then either proposes to close the question or puts both sides to you; you
decide.

Colliculus changes no wiki. It keeps what came out until Spine fetches it with `colli corrections`,
which prints it with the topic, subject and sources of the contradiction, and with the folder of the
wiki, so that no other Spine takes it. So the result reaches the
very page it belongs to, wherever Spine files the talk itself. **Delete** and **Never again** reach
Spine as well, without a text: it takes the contradiction off the page and leaves open what holds.
**Later** tells it nothing. That happens once Spine fetches it, where that is turned on; in a
shared wiki only the maintainer's Spine takes a contradiction off without a text. A page a person
wrote stays theirs to change.

Colliculus forgets all this once the contradiction has been missing from its page for a day, since
Spine may be writing the page anew. The question does not come back meanwhile, also when the page is
worded anew or cites your answer against a page a person wrote. A different contradiction from the
same chats is a new one, and so is the same one once a source from a later day than your decision has
joined it: the matter is open again. A later source that agrees with your answer, thus stands beside it
on the page, does not count.

## Choosing

There is no limit to how many questions are kept, and the language model gives no marks. The order
is a small sum: on how many days you asked a question (one of your own or one that repeats counts as
asked often), how much goes on around its topic, how fresh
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
