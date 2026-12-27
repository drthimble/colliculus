"""The page Settled: the questions the user talked about, each with what came out and the questions
that followed."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from colliculus.interfaces.web.render import render
from colliculus.interfaces.web.state import web_state


async def page(request: Request) -> Response:
    store = web_state(request).runner.store
    # An answer the run has not thought about yet belongs here already.
    done = [
        *store.questions("done"),
        *(q for q in store.questions() if any(not a.handled for a in q.answers)),
    ]
    done.sort(
        key=lambda question: question.answers[-1].date if question.answers else "", reverse=True
    )
    followups: dict[str, list] = {}
    for question in (*store.questions("done"), *store.questions()):
        if question.parent:
            followups.setdefault(question.parent, []).append(question)
    parents = {q.parent: parent.text for q in done if q.parent and (parent := store.get(q.parent))}
    return render(
        request, "done.html", nav="done", questions=done, followups=followups, parents=parents
    )


async def delete(request: Request) -> Response:
    web_state(request).runner.store.delete(request.path_params["id"])
    return RedirectResponse("/done", status_code=303)


routes = [Route("/done", page), Route("/done/{id}/delete", delete, methods=["POST"])]
