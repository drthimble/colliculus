import pytest

from colliculus.config import load_config
from colliculus.spine import SpineError, read_spine

ENRICH = '\n[enrich]\nbase_url = "http://llm.test/v1"\nmodel = "m"\nlanguage = "de"\ntemperature = 0.2\nextra_body = { a = 1 }\n'
HOME = '\n[sinks.own]\nprovider = "wiki"\nrepo = "wikis/home"\nhome = true\n'
OTHER = '\n[sinks.team]\nprovider = "wiki"\nrepo = "wikis/team"\n'


def config_of(tmp_path, spine=HOME + ENRICH, own=""):
    folder = tmp_path / "spine"
    (folder / "wikis/home").mkdir(parents=True, exist_ok=True)
    (folder / "wikis/team").mkdir(exist_ok=True)
    (folder / "spine.toml").write_text(spine, encoding="utf-8")
    path = tmp_path / "colliculus.toml"
    path.write_text('include = "spine/spine.toml"\n' + own, encoding="utf-8")
    return load_config(path)


def test_home_wiki_is_the_one_marked_home_else_the_only_one(tmp_path):
    assert (
        read_spine(config_of(tmp_path, OTHER + HOME + ENRICH), {}).home
        == tmp_path / "spine/wikis/home"
    )
    assert read_spine(config_of(tmp_path, OTHER + ENRICH), {}).home == tmp_path / "spine/wikis/team"


def test_the_model_comes_from_enrich(tmp_path):
    spine = read_spine(config_of(tmp_path), {})
    assert (spine.llm.base_url, spine.llm.model, spine.llm.api_key) == (
        "http://llm.test/v1",
        "m",
        None,
    )
    assert (spine.llm.sampling, spine.llm.extra_body, spine.language) == (
        {"temperature": 0.2},
        {"a": 1},
        "German",
    )


def test_llm_keys_of_colliculus_win_one_by_one(tmp_path):
    spine = read_spine(config_of(tmp_path, own="[llm]\nextra_body = { b = 2 }\n"), {})
    assert spine.llm.sampling == {"temperature": 0.2}
    assert spine.llm.extra_body == {"b": 2}


def test_the_key_comes_from_the_file_beside_spine_toml_or_the_environment(tmp_path):
    config = config_of(tmp_path, HOME + ENRICH + 'api_key_file = "secrets/key"\n')
    (tmp_path / "spine/secrets").mkdir()
    (tmp_path / "spine/secrets/key").write_text("from-file\n", encoding="utf-8")
    assert read_spine(config, {}).llm.api_key == "from-file"
    config = config_of(tmp_path, HOME + ENRICH + 'api_key_env = "LLM_KEY"\n')
    assert read_spine(config, {"LLM_KEY": "from-env"}).llm.api_key == "from-env"


def test_unknown_blocks_and_keys_are_passed_over(tmp_path):
    text = (
        'new = 1\n[brand_new]\nx = 1\n[sinks.bank]\nprovider = "hindsight"\n'
        + HOME
        + "later = [1]\n"
        + ENRICH
        + "odd = 1\n"
    )
    assert read_spine(config_of(tmp_path, text), {}).llm.model == "m"


def broken(tmp_path, code):
    """A config whose spine.toml lacks what `code` names."""
    texts = {
        "unreadable": "a = = b",
        "no_home_wiki": ENRICH,
        "home_missing": HOME.replace("wikis/home", "wikis/gone") + ENRICH,
        "no_enrich": HOME,
        "no_key": HOME + ENRICH + 'api_key_file = "secrets/gone"\n',
    }
    if code == "no_include":
        path = tmp_path / "colliculus.toml"
        path.write_text("", encoding="utf-8")
        return load_config(path)
    return config_of(tmp_path, texts[code])


@pytest.mark.parametrize(
    "code", ["no_include", "unreadable", "no_home_wiki", "home_missing", "no_enrich", "no_key"]
)
def test_what_is_missing_is_named(tmp_path, code):
    with pytest.raises(SpineError) as caught:
        read_spine(broken(tmp_path, code), {})
    assert caught.value.code == code
    assert "llm.test" not in str(caught.value)


def test_two_wikis_and_none_marked_home_is_no_home(tmp_path):
    with pytest.raises(SpineError) as caught:
        read_spine(config_of(tmp_path, OTHER + HOME.replace("home = true\n", "") + ENRICH), {})
    assert caught.value.code == "no_home_wiki"


OFF = """extra_body = { chat_template_kwargs = { enable_thinking = false, x = 1 }, reasoning_effort = "none", a = 1 }"""


@pytest.mark.parametrize(
    ("own", "extra"),
    [
        ("", {"chat_template_kwargs": {"x": 1}, "a": 1}),
        (
            "thinking = false\n",
            {
                "chat_template_kwargs": {"enable_thinking": False, "x": 1},
                "reasoning_effort": "none",
                "a": 1,
            },
        ),
    ],
)
def test_the_model_thinks_although_spine_turned_it_off(tmp_path, own, extra):
    text = HOME + ENRICH.replace("extra_body = { a = 1 }", OFF)
    assert read_spine(config_of(tmp_path, text, own=own), {}).llm.extra_body == extra


def test_an_extra_body_of_its_own_is_left_as_it_is(tmp_path):
    own = "[llm]\nextra_body = { think = false }\n"
    assert read_spine(config_of(tmp_path, own=own), {}).llm.extra_body == {"think": False}


def test_nothing_is_left_of_a_block_that_only_turned_thinking_off(tmp_path):
    text = HOME + ENRICH.replace(
        "{ a = 1 }", "{ chat_template_kwargs = { enable_thinking = false } }"
    )
    assert read_spine(config_of(tmp_path, text), {}).llm.extra_body == {}


def test_spines_key_never_goes_to_another_address(tmp_path):
    text = HOME + ENRICH + 'api_key_env = "LLM_KEY"\n'
    config = config_of(tmp_path, text, own='[llm]\nbase_url = "http://other.test/v1"\n')
    assert read_spine(config, {"LLM_KEY": "spines"}).llm.api_key is None
    config = config_of(tmp_path, text, own='[llm]\nmodel = "bigger"\n')
    assert read_spine(config, {"LLM_KEY": "spines"}).llm.api_key == "spines"


def test_thinking_gets_room_unless_the_own_file_says_otherwise(tmp_path):
    assert read_spine(config_of(tmp_path), {}).llm.max_output_tokens == 32768
    assert (
        read_spine(config_of(tmp_path, own="thinking = false\n"), {}).llm.max_output_tokens == 8192
    )
    assert (
        read_spine(
            config_of(tmp_path, own="[llm]\nmax_output_tokens = 9000\n"), {}
        ).llm.max_output_tokens
        == 9000
    )


def test_a_value_spine_would_refuse_is_no_crash(tmp_path):
    with pytest.raises(SpineError) as caught:
        read_spine(config_of(tmp_path, HOME + ENRICH + 'timeout = "15m"\n'), {})
    assert caught.value.code == "no_enrich"


@pytest.mark.parametrize("key", ["sch\u00fcssel", "key\u200b", "one\ntwo"])
def test_a_key_that_fits_in_no_header_is_named_but_not_shown(tmp_path, key):
    text = HOME + ENRICH + 'api_key_env = "LLM_KEY"\n'
    with pytest.raises(SpineError) as caught:
        read_spine(config_of(tmp_path, text), {"LLM_KEY": key})
    assert caught.value.code == "no_key" and key not in str(caught.value)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (HOME.replace("wikis/home", "~nosuchuser/home") + ENRICH, "home_missing"),
        (HOME + ENRICH + 'api_key_file = "~nosuchuser/key"\n', "no_key"),
    ],
)
def test_a_path_of_an_unknown_user_is_a_missing_one(tmp_path, text, code):
    with pytest.raises(SpineError) as caught:
        read_spine(config_of(tmp_path, text), {})
    assert caught.value.code == code


def test_an_include_of_an_unknown_user_cannot_be_read(tmp_path):
    path = tmp_path / "colliculus.toml"
    path.write_text('include = "~nosuchuser/spine.toml"\n', encoding="utf-8")
    with pytest.raises(SpineError) as caught:
        read_spine(load_config(path), {})
    assert caught.value.code == "unreadable"


def test_another_wiki_at_an_unknown_user_is_passed_over(tmp_path):
    text = HOME + '[sinks.lost]\nprovider = "wiki"\nrepo = "~nosuchuser/x"\n' + ENRICH
    assert "lost" not in read_spine(config_of(tmp_path, text), {}).wikis
