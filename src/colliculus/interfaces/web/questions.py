"""The page Questions: the open ones, the most fitting first, how to talk about one, and the search
for new ones. There is no field for an answer: questions are answered in a talk with the agent
(interfaces/mcp.py)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from colliculus.core.chats import WikiRead
from colliculus.core.choose import activity, ranked
from colliculus.core.config import ConfigError
from colliculus.core.spine import SpineError
from colliculus.core.store import Question
from colliculus.interfaces.mcp import mark
from colliculus.interfaces.web.render import render
from colliculus.interfaces.web.state import WebState, web_state

# shown at once; the rest is behind a link that names no number, so that it does not weigh on anyone
FIRST = 10
SAID = ("later", "delete", "never", "gone", "busy")  # what a redirect may say
STATES = ("later", "delete", "never")


@dataclass(frozen=True)
class View:
    shown: list[Question]
    hidden: list[Question]  # put off by the user or by their rhythm
    more: bool
    parents: dict[str, str]  # the id of a predecessor -> its text
    trouble: str | None
    unsummarized: bool
    empty: bool  # the wiki has no chats yet
    unreadable: tuple[str, ...]


def look(state: WebState, everything: bool) -> View:
    today = datetime.now().astimezone().date().isoformat()
    store, trouble, wiki = state.runner.store, None, WikiRead((), ())
    try:
        wiki = state.runner.wiki()
    except SpineError as exc:
        trouble = exc.code
    except ConfigError:
        trouble = "config"
    chats, questions = wiki.chats, store.questions()
    order = ranked(questions, activity(chats, today), today)
    parents = {
        q.parent: parent.text for q in questions if q.parent and (parent := store.get(q.parent))
    }
    return View(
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
    state = web_state(request)
    everything = request.query_params.get("all") == "1"
    view = await asyncio.to_thread(look, state, everything)
    said = request.query_params.get("said")
    return render(
        request,
        "questions.html",
        nav="questions",
        view=view,
        everything=everything,
        said=said if said in SAID else None,
        busy=state.worker.busy,
        last=state.runner.last(),
    )


async def put(request: Request) -> Response:
    # A question's buttons: later, delete, never.
    wanted = (await request.form()).get("state")
    if wanted not in STATES:
        raise HTTPException(400)
    done = await asyncio.to_thread(
        mark, web_state(request).runner, request.path_params["id"], wanted
    )
    return RedirectResponse(f"/questions?said={wanted if done['ok'] else 'gone'}", status_code=303)


async def show(request: Request) -> Response:
    # "Offer again" of one that was put off.
    today = datetime.now().astimezone().date().isoformat()
    there = web_state(request).runner.store.later(request.path_params["id"], today)
    return RedirectResponse("/questions" if there else "/questions?said=gone", status_code=303)


async def run(request: Request) -> Response:
    asked = web_state(request).worker.ask()
    return RedirectResponse("/questions" if asked else "/questions?said=busy", status_code=303)


async def panel(request: Request) -> Response:
    # The poll of the page while a search is under way: the page anew once it is over.
    if web_state(request).worker.busy:
        return render(request, "_run.html", poll=True)
    return Response(headers={"HX-Refresh": "true"})


routes = [
    Route("/questions", page),
    Route("/questions/{id}", put, methods=["POST"]),
    Route("/questions/{id}/show", show, methods=["POST"]),
    Route("/run", run, methods=["POST"]),
    Route("/run", panel),
]
