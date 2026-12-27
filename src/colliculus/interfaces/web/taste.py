"""The page "What you like": the user's own words, the text the language model keeps, and the
questions never to ask again. Each is saved for itself, and one that changed meanwhile (a run may
rewrite the model's) is not overwritten."""

from __future__ import annotations

import hashlib

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from colliculus.core.taste import FILES, LOCK, read_taste, write_taste
from colliculus.interfaces.web.render import render
from colliculus.interfaces.web.state import WebState, web_state


def _texts(state: WebState) -> dict[str, str]:
    taste = read_taste(state.runner.taste)
    return {"mine": taste.mine, "ai": taste.ai, "never": "\n".join(taste.never)}


def _mark(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def _page(request: Request, *, status: int = 200, typed: tuple[str, str] | None = None) -> Response:
    """The page; `typed` (name, text) is what the user tried to save over a text that changed
    meanwhile."""
    texts = _texts(web_state(request))
    return render(
        request,
        "taste.html",
        status=status,
        nav="taste",
        texts=texts,
        marks={name: _mark(text) for name, text in texts.items()},
        typed=dict([typed] if typed else []),
        saved=request.query_params.get("said") == "saved",
    )


async def page(request: Request) -> Response:
    return _page(request)


async def save(request: Request) -> Response:
    state, name, form = web_state(request), request.path_params["name"], await request.form()
    if name not in FILES:
        raise HTTPException(404)
    text = "\n".join(line.rstrip() for line in str(form.get("text", "")).splitlines()).strip()
    with LOCK:  # agents and the run write these files as well; held for a moment only
        stored = _texts(state)[name]
        if text != stored:
            if form.get("seen") != _mark(stored):
                return _page(request, status=409, typed=(name, text))
            lines = [f"- {line.strip()}" for line in text.splitlines() if line.strip()]
            write_taste(state.runner.taste, name, "\n".join(lines) if name == "never" else text)
    return RedirectResponse("/taste?said=saved", status_code=303)


routes = [Route("/taste", page), Route("/taste/{name}", save, methods=["POST"])]
