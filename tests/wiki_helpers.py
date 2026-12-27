"""A small home wiki in the form Spine writes it."""

import json
from pathlib import Path

DE = (
    "Zusammenfassung",
    "Fragen des Nutzers",
    "Entscheidungen",
    "Zustandsänderungen",
    "Verworfen",
    "Offene Fragen",
)
EN = ("Summary", "User questions", "Decisions", "State changes", "Rejected", "Open questions")


def write_chat(
    home: Path,
    chat_id: str,
    *,
    date="2026-06-06",
    title="T",
    asked=(),
    open=(),
    decided=(),
    rejected=(),
    topics=("diy/drill",),
    fingerprint=None,
    headings=DE,
    author="spine:ada",
) -> Path:
    """Write the chat's file; `asked=None` leaves the section out, as before Spine had the field."""
    source, _, rest = chat_id.partition(":")
    front = {
        "author": author,
        "chat_id": chat_id,
        "source": source,
        "title": title,
        "chat_date": f"{date}T10:00:00+00:00",
        "updated": date,
        "content_fingerprint": fingerprint or f"fp-{chat_id}",
        "tags": sorted({topic.split("/")[0] for topic in topics}),
        "topics": list(topics),
    }
    lists = dict(zip(headings, (("Prose.",), asked, decided, (), rejected, open), strict=True))
    body = [f"# {title}", f"{source} · {date}"]
    for heading, items in lists.items():
        if items is None:
            continue
        lines = (
            "Prose." if heading == headings[0] else "\n".join(f"- {item}" for item in items) or "—"
        )
        body += [f"## {heading}", lines]
    path = home / "chats" / date[:4] / f"{source}-{rest}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "".join(
        f"{key}: {json.dumps(value, ensure_ascii=False)}\n" for key, value in front.items()
    )
    path.write_text(f"---\n{head}---\n\n" + "\n\n".join(body) + "\n", encoding="utf-8")
    return path


def write_conflicts(wiki: Path, topic: str, *conflicts) -> Path:
    """Write the page data Spine keeps of a topic page. A conflict is (subject, (text, ref, ...),
    (text, ref, ...)); a ref is "2026/s-1" for a chat or "@home/shed.md" for a page."""
    content = {
        "title": topic,
        "conflicts": [
            {
                "subject": subject,
                "claims": [{"text": text, "sources": refs} for text, *refs in claims],
            }
            for subject, *claims in conflicts
        ],
    }
    path = wiki / "_meta" / "pages" / f"{topic}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"topic": topic, "content": content}), encoding="utf-8")
    return path


def add_wiki(folder: Path, spine_toml: Path, *names: str) -> None:
    """Add wikis beside the home wiki in `folder`, each with one contradiction about a shed."""
    text = spine_toml.read_text(encoding="utf-8")
    text = text.replace('repo = "home"\n', 'repo = "home"\nhome = true\n', 1)
    for name in names:
        text += f'\n[sinks.{name}]\nprovider = "wiki"\nrepo = "{name}"\n'
        write_chat(folder / name, "s:1", date="2026-01-01", title="Glue")
        write_chat(folder / name, "s:2", date="2026-02-01", title="Power bill")
        write_conflicts(
            folder / name,
            "diy/shed",
            ("Heating", ("It stays at 15 degrees.", "2026/s-1"), ("No heating.", "2026/s-2")),
        )
    spine_toml.write_text(text, encoding="utf-8")


def ask_about_shed(store, wiki: str, folder: Path, now: str) -> str:
    """Make the contradiction of add_wiki a question, as a run does; its id."""
    from colliculus.contradictions import Found, Outcome, Reply, _take, sync
    from colliculus.taste import Taste

    reply = Reply(questions=[Found(number=1, question="Heat the shed or not?", about="you")])
    _take(store, wiki, reply, sync(store, wiki, folder, now), Taste("", "", ()), now, Outcome())
    return store.questions(wiki=wiki)[0].id
