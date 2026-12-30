"""The page Questions: the open ones, the most fitting first, and how to talk about one; the search
for new ones is on the overview (overview.py). There is no field for an answer: questions are
answered in a talk with the agent (mcp.py)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from colliculus.chats import WikiRead
from colliculus.choose import activity, ranked
from colliculus.config import ConfigError
from colliculus.spine import SpineError
from colliculus.store import HOME, MOST_DAYS, Question
from colliculus_app.mcp import mark
from colliculus_app.web.render import render
from colliculus_app.web.state import AppState, app_state

# shown at once; the rest is behind a link that names no number, so that it does not weigh on anyone
FIRST = 10
# what a redirect may say; "_wiki": of a question from a contradiction
SAID = ("repeat", "added", "known", "kept", "later", "delete", "never", "delete_wiki", "never_wiki", "gone")
STATES = ("later", "delete", "never")


@dataclass(frozen=True)
class View:
    wiki: str  # whose list it is
    lists: list[str]  # all there are; the home wiki's first
    shown: list[Question]
    hidden: list[Question]  # put off by the user or by their rhythm
    more: bool
    parents: dict[str, str]  # the id of a predecessor -> its text
    trouble: str | None
    unsummarized: bool
    empty: bool  # the wiki has no chats yet
    unreadable: tuple[str, ...]


def look(state: AppState, everything: bool, wanted: str = HOME) -> View:
    lists = state.runner.lists()
    name = wanted if wanted in lists else HOME
    today = datetime.now().astimezone().date().isoformat()
    store, trouble, wiki = state.runner.store, None, WikiRead((), ())
    try:
        wiki = state.runner.wiki()
    except SpineError as exc:
        trouble = exc.code
    except ConfigError:
        trouble = "config"
    chats, questions = wiki.chats, store.questions(wiki=name)
    order = ranked(questions, activity(chats, today), today)
    parents = {
        q.parent: parent.text for q in questions if q.parent and (parent := store.get(q.parent))
    }
    return View(
        wiki=name,
        lists=lists,
        shown=order if everything else order[:FIRST],
        hidden=sorted(
            (q for q in questions if q.hidden_until and q.hidden_until > today),
            key=lambda q: q.hidden_until,
        ),
        more=len(order) > FIRST,
        parents=parents,
        trouble=trouble,
        unsummarized=bool(chats) and all(chat.asked is None for chat in chats),
        empty=trouble is None and not chats and not wiki.unreadable,
        unreadable=wiki.unreadable,
    )


async def page(request: Request) -> Response:
    state = app_state(request)
    everything = request.query_params.get("all") == "1"
    view = await asyncio.to_thread(
        look, state, everything, request.query_params.get("wiki", HOME)
    )
    said = request.query_params.get("said")
    return render(
        request,
        "questions.html",
        nav="questions",
        view=view,
        everything=everything,
        said=said if said in SAID else None,
        busy=state.worker.busy,
    )


async def put(request: Request) -> Response:
    # A question's buttons: later, delete, never.
    wanted = (await request.form()).get("state")
    if wanted not in STATES:
        raise HTTPException(400)
    runner, id = app_state(request).runner, request.path_params["id"]
    question = runner.store.get(id)
    done = await asyncio.to_thread(mark, runner, id, wanted)
    if not done["ok"]:
        said = "kept" if question is not None and question.every else "gone"
    else:
        said = f"{wanted}_wiki" if question.claims and wanted != "later" else wanted
    return RedirectResponse(address(question, said), status_code=303)


async def days_of(request: Request) -> int:
    """The field "Repeat every … days" of a form."""
    try:
        days = int((await request.form()).get("days") or 0)
    except ValueError:
        raise HTTPException(400) from None
    if not 0 <= days <= MOST_DAYS:
        raise HTTPException(400)
    return days


async def add(request: Request) -> Response:
    # A question of the user's own.
    text, days = str((await request.form()).get("question") or ""), await days_of(request)
    if not text.strip():
        raise HTTPException(400)
    now = datetime.now().astimezone().isoformat()
    _, new = app_state(request).runner.store.add_own(text, "", days, now)
    return RedirectResponse(address(None, "added" if new else "known"), status_code=303)


async def repeat(request: Request) -> Response:
    # "Repeat every … days"; the page Discussed has its own (done.py), which stays there.
    done = app_state(request).runner.store.repeat(
        request.path_params["id"], await days_of(request)
    )
    return RedirectResponse(address(None, "repeat" if done else "gone"), status_code=303)


async def show(request: Request) -> Response:
    # "Offer again" of one that was put off.
    today = datetime.now().astimezone().date().isoformat()
    store, id = app_state(request).runner.store, request.path_params["id"]
    question = store.get(id)
    return RedirectResponse(
        address(question, "" if store.later(id, today) else "gone"), status_code=303
    )


def address(question: Question | None, said: str) -> str:
    """The list a question is (or was) in, and what the page says there."""
    query = {"wiki": question.wiki} if question is not None and question.wiki != HOME else {}
    if said:
        query["said"] = said
    return "/questions" + (f"?{urlencode(query)}" if query else "")


routes = [
    Route("/questions", page),
    Route("/questions", add, methods=["POST"]),
    Route("/questions/{id}/repeat", repeat, methods=["POST"]),
    Route("/questions/{id}", put, methods=["POST"]),
    Route("/questions/{id}/show", show, methods=["POST"]),
]
