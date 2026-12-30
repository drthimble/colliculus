"""The page Discussed: the questions the user talked about, each with what came out and the questions
that followed. One that repeats stands here from its answer until it comes back. The list only grows,
so it is folded, grouped by month and shown in pages, with a filter and a search for words."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from itertools import groupby
from urllib.parse import quote, urlencode

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from colliculus.store import Question
from colliculus_app.web.questions import address, days_of
from colliculus_app.web.render import render
from colliculus_app.web.state import app_state

PER_PAGE = 25
# ?show=: all of them, those asked once, those that come back
SHOWS: dict[str, Callable[[Question], bool]] = {
    "all": lambda question: True,
    "closed": lambda question: not question.every,
    "back": lambda question: bool(question.every),
}


def _settled(question: Question, today: str) -> bool:
    """Whether an open one belongs here: one to repeat while it is away, any other as soon as it has
    an answer, though the run has not thought about that yet."""
    if question.every:
        return bool(question.answers) and (question.hidden_until or "") > today
    return any(not answer.handled for answer in question.answers)


def _matches(question: Question, words: list[str]) -> bool:
    """Whether each of the words, or a part of one, is in the question or in what came out."""
    text = " ".join([question.text, *(answer.text for answer in question.answers)]).casefold()
    return all(word in text for word in words)


def _address(show: str, q: str, page: int = 1) -> str:
    given = {"show": show if show != "all" else "", "q": q, "page": page if page > 1 else ""}
    query = urlencode({name: value for name, value in given.items() if value})
    return "/done" + (f"?{query}" if query else "")


def _view(request: Request) -> tuple[str, str, int]:
    """What the address asks for: which ones, the words, the page (1 when it makes no sense)."""
    params = request.query_params
    show, asked = params.get("show", ""), params.get("page", "")
    return (
        show if show in SHOWS else "all",
        " ".join(params.get("q", "").split()),
        max(int(asked), 1) if asked.isdecimal() and len(asked) < 10 else 1,
    )


async def page(request: Request) -> Response:
    store = app_state(request).runner.store
    today = datetime.now().astimezone().date().isoformat()
    show, q, number = _view(request)
    done, still_open = store.questions("done"), store.questions()
    settled = [*done, *(question for question in still_open if _settled(question, today))]

    def when(question: Question) -> str:
        """The day it stands under: of its last answer, or the one it comes back."""
        if show == "back":
            return question.hidden_until
        return question.answers[-1].date if question.answers else question.created

    words = q.casefold().split()
    found = sorted(
        (one for one in settled if SHOWS[show](one) and _matches(one, words)),
        key=when,
        reverse=show != "back",  # what comes back next first
    )
    pages = max(1, -(-len(found) // PER_PAGE))
    number = min(number, pages)
    shown = found[(number - 1) * PER_PAGE : number * PER_PAGE]
    followups: dict[str, list] = {}
    for question in (*done, *still_open):
        if question.parent:
            followups.setdefault(question.parent, []).append(question)
    return render(
        request,
        "done.html",
        nav="done",
        any=bool(settled),
        months=[(month, list(those)) for month, those in groupby(shown, lambda one: when(one)[:7])],
        followups=followups,
        parents={
            one.parent: parent.text
            for one in shown
            if one.parent and (parent := store.get(one.parent))
        },
        # the one after it, for the last of a page the one before
        beside={
            one.id: near.id
            for one, near in zip(shown, [*shown[1:], *shown[-2:-1]], strict=False)
        },
        q=q,
        show=show,
        shows={name: _address(name, q) for name in SHOWS},
        reset=_address(show, ""),
        view=_address(show, q, number).removeprefix("/done"),
        number=number,
        pages=pages,
        before=_address(show, q, number - 1) if number > 1 else None,
        after=_address(show, q, number + 1) if number < pages else None,
    )


def _back(request: Request, at: object) -> Response:
    """The same view again, at the question `at`: who changes one may change several."""
    anchor = f"#{quote(str(at), safe='')}" if at else ""
    return RedirectResponse(_address(*_view(request)) + anchor, status_code=303)


async def delete(request: Request) -> Response:
    beside = (await request.form()).get("beside")
    now = datetime.now().astimezone().isoformat()
    app_state(request).runner.store.delete(request.path_params["id"], now)
    return _back(request, beside)


async def repeat(request: Request) -> Response:
    # "Repeat every … days". One that is open again by that, or gone, is no longer on this page.
    store, id = app_state(request).runner.store, request.path_params["id"]
    done = store.repeat(id, await days_of(request))
    today, question = datetime.now().astimezone().date().isoformat(), store.get(id)
    if not done or not (question.state == "done" or _settled(question, today)):
        return RedirectResponse(address(None, "repeat" if done else "gone"), status_code=303)
    stays = SHOWS[_view(request)[0]](question)
    return _back(request, id if stays else (await request.form()).get("beside"))


routes = [
    Route("/done", page),
    Route("/done/{id}/delete", delete, methods=["POST"]),
    Route("/done/{id}/repeat", repeat, methods=["POST"]),
]
