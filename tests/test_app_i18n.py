"""The catalogs of the pages' texts and the choice of a browser's language."""

import logging
import re
import string
from datetime import date
from importlib import resources
from pathlib import Path

import pytest

from colliculus_app.i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGE_NAMES,
    LANGUAGES,
    Catalog,
    MissingKey,
    catalog,
    pick_language,
)
from colliculus_app.web import render as render_module

WEB_DIR = Path(render_module.__file__).parent
# A t("…") with a literal key, in Python or a template; t(f"…") and t("…" ~ x) (dynamic keys) are
# none.
T_CALL = re.compile(r"""\bt\(\s*(["'])([^"'{}]+)\1(?!\s*~)""")
PLURAL = (".one", ".other")
# What a text must not hold: a tag's "<" or a character reference, which Jinja would escape.
MARKUP = re.compile(r"<|&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def test_catalogs_have_same_keys_and_placeholders():
    assert (
        LANGUAGES == ("en", "de")
        and DEFAULT_LANGUAGE == "en"
        and set(LANGUAGE_NAMES) == set(LANGUAGES)
    )
    english, german = catalog("en").texts, catalog("de").texts
    assert english and set(german) == set(english)
    for key, text in english.items():
        names = _placeholders(text)
        assert all(name.isidentifier() for name in names), (key, names)
        assert _placeholders(german[key]) == names, key


def test_no_text_carries_markup():
    for lang in LANGUAGES:
        for key, text in catalog(lang).texts.items():
            assert not MARKUP.search(text), (lang, key)


def test_used_keys_exist():
    files = [*WEB_DIR.glob("*.py"), *(WEB_DIR / "templates").glob("*.html")]
    used = {
        match.group(2)
        for path in files
        for match in T_CALL.finditer(path.read_text(encoding="utf-8"))
    }
    assert "base.nav.questions" in used and "locked.heading" in used
    keys = set(catalog("en").texts)
    missing = [
        key for key in used if key not in keys and not all(key + form in keys for form in PLURAL)
    ]
    assert not missing


def test_everything_that_may_be_missing_in_spine_has_a_text():
    source = (WEB_DIR.parent.parent / "colliculus" / "spine.py").read_text(encoding="utf-8")
    codes = set(re.findall(r'SpineError\("(\w+)"', source))
    assert len(codes) == 6 and all(
        f"trouble.{code}" in catalog("en").texts for code in (*codes, "config")
    )


def test_catalog_texts_and_plurals():
    book = Catalog(
        "en", {"a": {"b": "Hello {name}"}, "n": {"one": "{count} file", "other": "{count} files"}}
    )
    assert book.t("a.b", name="{x}") == "Hello {x}"
    assert (book.t("n", count=1), book.t("n", count=2)) == ("1 file", "2 files")
    with pytest.raises(MissingKey):
        book.t("a.c")
    with pytest.raises(TypeError):
        Catalog("en", {"a": 1})
    with pytest.raises(ValueError):
        catalog("fr")


def test_catalogs_are_package_data():
    assert resources.files("colliculus_app.i18n").joinpath("de.toml").is_file()
    assert resources.files("colliculus_app.web").joinpath("static", "htmx.min.js").is_file()


@pytest.mark.parametrize(
    ("cookie", "header", "lang"),
    [
        ("de", "en", "de"),
        ("fr", "de", "de"),
        (None, "de-AT,en;q=0.5", "de"),
        (None, "en;q=0.4,de;q=0.9", "de"),
        (None, "de;q=0,en", "en"),
        (None, "fr,*", "en"),
        (None, "de;q=x", "en"),
        (None, None, "en"),
    ],
)
def test_pick_language(cookie, header, lang):
    assert pick_language(cookie, header) == lang


def test_missing_text_falls_back_to_english_then_key(monkeypatch, caplog):
    monkeypatch.setattr(render_module, "STRICT", False)
    monkeypatch.setitem(catalog("en").texts, "only.en", "English {x}")
    with caplog.at_level(logging.WARNING, logger=render_module.__name__):
        assert render_module.text("de", "only.en", x=1) == "English 1"
        assert render_module.text("de", "no.such.key") == "no.such.key"
    assert "no de text for only.en" in caplog.text and "no de text for no.such.key" in caplog.text


async def test_page_with_unknown_key_fails_when_strict(web, login, monkeypatch):
    state, client = web
    await login(client, state)
    monkeypatch.delitem(catalog("en").texts, "done.title")
    with pytest.raises(MissingKey):
        await client.get("/done")
    monkeypatch.setattr(render_module, "STRICT", False)
    r = await client.get("/done")
    assert r.status_code == 200 and "<h2>done.title</h2>" in r.text


def test_long_date_in_the_page_language():
    # As Spine's overview names the day: weekday, day and month, no year.
    assert render_module.long_date(date(2026, 11, 28)) == "Saturday, November 28"
    token = render_module._language.set("de")
    try:
        assert render_module.long_date(date(2026, 11, 28)) == "Samstag, 28. November"
    finally:
        render_module._language.reset(token)


def test_catalogs_have_the_same_lists():
    english, german = catalog("en").lists, catalog("de").lists
    assert set(german) == set(english) and len(english["format.months"]) == 12
    assert all(len(german[key]) == len(items) for key, items in english.items())
    assert catalog("en").list("format.months")[0] == "January"
    with pytest.raises(MissingKey):
        catalog("en").list("format.day")  # a text, no list
