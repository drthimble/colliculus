import re

from colliculus.core.taste import never_again, read_taste, write_taste


def seen(text, name):
    return re.search(
        rf'action="/taste/{name}#{name}"><fieldset>\s*<input type="hidden" name="seen" value="([0-9a-f]+)">', text
    )[1]


async def test_each_text_is_saved_for_itself(web, page, post):
    state, client = web
    write_taste(state.runner.taste, "ai", "Likes: purposes.")
    never_again(state.runner.taste, "Better drill?")
    text = await page("/taste", "de")
    assert "Likes: purposes." in text and "- Better drill?" not in text and "Better drill?" in text
    response = await post(
        client, "/taste/mine", {"text": "Garden,\r\nplease.", "seen": seen(text, "mine")}
    )
    assert response.status_code == 303 and "Gespeichert." in await page(
        response.headers["location"], "de"
    )
    taste = read_taste(state.runner.taste)
    assert (taste.mine, taste.ai, taste.never) == (
        "Garden,\nplease.",
        "Likes: purposes.",
        ("Better drill?",),
    )


async def test_never_again_one_per_line(web, page, post):
    state, client = web
    data = {
        "text": "Better drill?\n\n  Which fence?  \n",
        "seen": seen(await page("/taste"), "never"),
    }
    await post(client, "/taste/never", data)
    assert read_taste(state.runner.taste).never == ("Better drill?", "Which fence?")


async def test_a_text_changed_meanwhile_is_not_overwritten_but_asked_about(web, page, post):
    state, client = web
    write_taste(state.runner.taste, "ai", "before")
    old = seen(await page("/taste"), "ai")
    write_taste(state.runner.taste, "ai", "of the model")
    response = await post(client, "/taste/ai", {"text": "of the user", "seen": old})
    assert response.status_code == 409 and "changed while you were editing" in response.text
    assert "of the model" in response.text and "of the user" in response.text
    assert read_taste(state.runner.taste).ai == "of the model"
    await post(client, "/taste/ai", {"text": "of the user", "seen": seen(response.text, "ai")})
    assert read_taste(state.runner.taste).ai == "of the user"


async def test_an_unknown_text_is_refused(web, page, post):
    _, client = web
    await page("/taste")
    assert (await post(client, "/taste/other", {"text": "x", "seen": "0"})).status_code == 404
