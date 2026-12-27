"""The templates and texts of a page: one Jinja environment over the package's templates/, and
render(), which gives a template what every page needs (Spine's context processors): t(), the
request's language (`lang`, for <html lang>), where the switchers return to (`here`), whether the
sidebar is folded (`folded`), the languages by their own names (`language_names`), the page the
navigation marks (`nav`, None unless the route names one) and the release the sidebar names
(`release`). The filter `local_time` writes a moment as Spine's does ("26 November 2026, 21:03",
format.time, in the page's language), `since` the start of a state ("since …"), `code_spans` a
field's help (a catalog text) with its `code` as <code>.

t() is a global of the environment, so imported macros have it without `with context`; it reads the
language of the template being rendered, which render() sets for that call (rendering is
synchronous, so no other request's rendering comes between)."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from contextvars import ContextVar
from datetime import date, datetime

from jinja2 import Environment, PackageLoader
from markupsafe import Markup, escape
from starlette.requests import Request
from starlette.responses import HTMLResponse

import colliculus
from colliculus_app.i18n import DEFAULT_LANGUAGE, LANGUAGE_NAMES, MissingKey, catalog
from colliculus_app.web.language import current_language
from colliculus_app.web.sidebar import is_folded
from colliculus_app.web.spine import spine_config
from colliculus_app.web.state import app_state

log = logging.getLogger(__name__)

_language: ContextVar[str] = ContextVar("language", default=DEFAULT_LANGUAGE)
# A missing text fails (MissingKey) instead of falling back, as Spine's I18N_STRICT: the web tests
# set it, so a page that renders a key without a text fails its test.
STRICT = False


def text(lang: str, key: str, /, count: int | None = None, **params) -> str:
    """The text of `key` in `lang` (Catalog.t). For a key ending in _html it is Markup, its
    parameters escaped first; any other text is plain text, which Jinja escapes. A key without a
    text in `lang` gives the English text, else the key, and logs a warning: a page must not fail
    over a text. With STRICT (the tests) it raises MissingKey."""
    if key.endswith("_html"):
        params = {name: escape(value) for name, value in params.items()}
    try:
        shown = catalog(lang).t(key, count, **params)
    except MissingKey:
        if STRICT:
            raise
        log.warning("no %s text for %s", lang, key)
        try:
            shown = catalog(DEFAULT_LANGUAGE).t(key, count, **params)
        except MissingKey:
            shown = key
    return Markup(shown) if key.endswith("_html") else shown


def t(key: str, /, count: int | None = None, **params) -> str:
    """The text of `key` in the language of the page being rendered (text())."""
    return text(_language.get(), key, count, **params)


def local_time(moment: datetime | str, seconds: bool = False) -> str:
    """`moment` (a datetime or an ISO timestamp, as the databases and logs hold them) in local time,
    "26 November 2026, 21:03" (format.time, the month's name from format.months), in the language of
    the page being rendered; with `seconds` the time to the second. A text that is no ISO timestamp,
    or a moment with no local time (a naive edge time such as 0001-01-01T00:00:00 from a corrupt log
    line), as it is."""
    try:
        local = (datetime.fromisoformat(moment) if isinstance(moment, str) else moment).astimezone()
    except (ValueError, OverflowError, OSError):  # OSError: how Windows refuses such a time
        return str(moment)
    # The catalog directly, as Spine's filters: t() has no list; the catalog tests guarantee the
    # keys.
    texts = catalog(_language.get())
    month = texts.list("format.months")[local.month - 1]
    hhmm = f"{local:%H:%M:%S}" if seconds else f"{local:%H:%M}"
    return texts.t("format.time", day=local.day, month=month, year=local.year, hhmm=hhmm)


def day(moment: str) -> str:
    """The day of an ISO date or timestamp, "26 November 2026" (format.day), in the language of the
    page being rendered; a text that is none, as it is."""
    try:
        value = date.fromisoformat(moment[:10])
    except ValueError:
        return moment
    texts = catalog(_language.get())
    return texts.t(
        "format.day",
        day=value.day,
        month=texts.list("format.months")[value.month - 1],
        year=value.year,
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


_CODE_SPAN = re.compile(r"`([^`\n]+)`")


def code_spans(text: str) -> Markup:
    """`text` escaped, each `x` in backticks as <code>x</code>: a field's help (fields.* in the
    catalogs) marks code as Markdown does, the pages as <code>."""
    return Markup(_CODE_SPAN.sub(r"<code>\1</code>", str(escape(text))))


def since(moment: datetime) -> str:
    """`moment` in local time for "since …": the time alone today, on another day with the date
    (local_time)."""
    local = moment.astimezone()
    today = datetime.now().astimezone().date()
    return f"{local:%H:%M}" if local.date() == today else local_time(local)


env = Environment(loader=PackageLoader("colliculus_app.web"), autoescape=True)
env.globals["t"] = t
env.filters["local_time"] = local_time
env.filters["long_date"] = long_date
env.filters["day"] = day
env.filters["moment"] = moment
env.filters["code_spans"] = code_spans
env.filters["since"] = since
env.globals["language_names"] = LANGUAGE_NAMES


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
    values = {
        "lang": lang,
        "here": _here(request),
        "folded": is_folded(request),
        "nav": None,
        "spine_nav": spine_config(app_state(request)) is not None,
        "release": colliculus.__version__,
        **context,
    }
    token = _language.set(lang)
    try:
        page = env.get_template(template).render(values)
    finally:
        _language.reset(token)
    return HTMLResponse(page, status_code=status, headers=headers)
