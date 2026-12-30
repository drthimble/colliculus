"""The templates and texts of a page: one Jinja environment over the package's templates/, and
render(), which gives a template what every page needs (Spine's context processors): t(), the
request's language (`lang`, for <html lang>), where the switchers return to (`here`), whether the
sidebar is folded (`folded`), the languages by their own names (`language_names`), whether it links to
Spine (`spine_nav`) and Thalamus (`companion_nav`: its switch is on in spine.toml; `companion` names
it), the page the navigation marks (`nav`, None unless the route names one) and the release the
sidebar names (`release`).

t() is a global of the environment, so imported macros have it without `with context`; it reads the
language of the template being rendered, which render() sets for that call (rendering is
synchronous, so no other request's rendering comes between)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from contextvars import ContextVar
from datetime import date, datetime

from jinja2 import Environment, PackageLoader
from starlette.requests import Request
from starlette.responses import HTMLResponse

import colliculus
from colliculus_app.i18n import DEFAULT_LANGUAGE, LANGUAGE_NAMES, MissingKey, catalog
from colliculus_app.web.companion import switched_on
from colliculus_app.web.language import current_language
from colliculus_app.web.names import COMPANION
from colliculus_app.web.sidebar import is_folded
from colliculus_app.web.spine import included

log = logging.getLogger(__name__)

_language: ContextVar[str] = ContextVar("language", default=DEFAULT_LANGUAGE)
# A missing text fails (MissingKey) instead of falling back, as Spine's I18N_STRICT: the web tests
# set it, so a page that renders a key without a text fails its test.
STRICT = False


def text(lang: str, key: str, /, count: int | None = None, **params) -> str:
    """The text of `key` in `lang` (Catalog.t), plain text, which Jinja escapes. A key without a
    text in `lang` gives the English text, else the key, and logs a warning: a page must not fail
    over a text. With STRICT (the tests) it raises MissingKey."""
    try:
        return catalog(lang).t(key, count, **params)
    except MissingKey:
        if STRICT:
            raise
        log.warning("no %s text for %s", lang, key)
        try:
            return catalog(DEFAULT_LANGUAGE).t(key, count, **params)
        except MissingKey:
            return key


def t(key: str, /, count: int | None = None, **params) -> str:
    """The text of `key` in the language of the page being rendered (text())."""
    return text(_language.get(), key, count, **params)


def day(moment: str) -> str:
    """The day of an ISO date or timestamp, "26 November 2026" (format.day), in the language of the
    page being rendered; a text that is none, as it is."""
    try:
        value = date.fromisoformat(moment[:10])
    except ValueError:
        return moment
    # The catalog directly: t() has no list; the catalog tests guarantee the keys.
    texts = catalog(_language.get())
    return texts.t(
        "format.day",
        day=value.day,
        month=texts.list("format.months")[value.month - 1],
        year=value.year,
    )


def month(moment: str) -> str:
    """The month of an ISO date, or of its first seven characters, "November 2026" (format.month),
    in the language of the page being rendered; a text that is none, as it is."""
    try:
        value = date.fromisoformat(moment[:7] + "-01")
    except ValueError:
        return moment
    texts = catalog(_language.get())
    return texts.t(
        "format.month", month=texts.list("format.months")[value.month - 1], year=value.year
    )


def moment(when: str) -> str:
    """An ISO timestamp as a tile names it: "today, 14:10" (format.today), on another day the day
    alone; a text that is none, as it is."""
    try:
        local = datetime.fromisoformat(when).astimezone()
    except (ValueError, OverflowError, OSError):
        return when
    if local.date() != datetime.now().astimezone().date():
        return day(local.isoformat())
    return catalog(_language.get()).t("format.today", hhmm=f"{local:%H:%M}")


def long_date(when: date) -> str:
    """`when` with its weekday, as Spine's overview names it: "Saturday, November 14"
    (format.long_date), in the language of the page being rendered."""
    texts = catalog(_language.get())
    return texts.t(
        "format.long_date",
        weekday=texts.list("format.weekdays")[when.weekday()],
        day=when.day,
        month=texts.list("format.months")[when.month - 1],
    )


env = Environment(loader=PackageLoader("colliculus_app.web"), autoescape=True)
env.globals["t"] = t
env.filters["long_date"] = long_date
env.filters["day"] = day
env.filters["month"] = month
env.filters["moment"] = moment
env.globals["language_names"] = LANGUAGE_NAMES
env.globals["companion"] = COMPANION


def _here(request: Request) -> str:
    """Where the switchers return to: this page by its path, so a one-shot notice of the query is
    not shown again; the start for a page a POST showed (a GET there would not find it)."""
    return request.url.path if request.method == "GET" else "/"


def render(
    request: Request,
    template: str,
    *,
    status: int = 200,
    headers: Mapping[str, str] | None = None,
    **context,
) -> HTMLResponse:
    """`template` rendered for `request` with `context`, as an HTML response with `status` and
    `headers`."""
    lang = current_language(request)
    spine_toml = included(request)
    values = {
        "lang": lang,
        "here": _here(request),
        "folded": is_folded(request),
        "nav": None,
        "spine_nav": spine_toml is not None,
        "companion_nav": switched_on(spine_toml),
        "release": colliculus.__version__,
        **context,
    }
    token = _language.set(lang)
    try:
        page = env.get_template(template).render(values)
    finally:
        _language.reset(token)
    return HTMLResponse(page, status_code=status, headers=headers)
