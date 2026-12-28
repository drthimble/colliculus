import pytest

from colliculus.config import ConfigError, load_config


def write(tmp_path, text):
    path = tmp_path / "colliculus.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_of_an_empty_file(tmp_path):
    config = load_config(write(tmp_path, ""))
    assert (config.later_days, config.recurring_every_weeks, config.recurring_months) == (14, 4, 12)
    assert (config.host, config.port, config.include, config.llm) == ("127.0.0.1", 8750, None, {})
    assert config.thinking is True and config.search_every_minutes == 5


def test_values_are_read_and_include_is_absolute(tmp_path):
    config = load_config(
        write(tmp_path, 'include = "spine/spine.toml"\nlater_days = 3\n[server]\nport = 9000\n')
    )
    assert config.include == tmp_path / "spine/spine.toml"
    assert (config.later_days, config.port) == (3, 9000)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("later_days = 0", "later_days"),
        ("search_every_minutes = -1", "search_every_minutes"),
        ("search_every_minutes = 10081", "search_every_minutes"),
        ("later_days = true", "later_days"),
        ('recurring_months = "secret-value"', "recurring_months"),
        ("[server]\nport = 70000", "server.port"),
        ("[server]\nhost = 5", "server.host"),
        ("include = 5", "include"),
        ("llm = 5", "llm"),
        ("later_day = 5", "later_day"),
        ("thinking = 1", "thinking"),
        ("later_days = 99999999", "later_days"),
        ('[llm]\ntimeout = "15m"', "llm.timeout"),
        ("[llm]\nmax_output_tokens = 0", "llm.max_output_tokens"),
        ("[llm]\nmodel = 5", "llm.model"),
        ('[llm]\ntemperature = "hot"', "llm.temperature"),
        ("[llm]\nextra_body = 5", "llm.extra_body"),
    ],
)
def test_an_error_names_the_key_and_never_the_value(tmp_path, text, key):
    with pytest.raises(ConfigError, match=key) as caught:
        load_config(write(tmp_path, text))
    assert "secret-value" not in str(caught.value) and "70000" not in str(caught.value)


def test_a_file_that_is_no_toml_or_is_missing(tmp_path):
    with pytest.raises(ConfigError, match="line 1"):
        load_config(write(tmp_path, "a = = b"))
    with pytest.raises(ConfigError, match="cannot be read"):
        load_config(tmp_path / "none.toml")


def test_contradictions_is_a_list_of_names(tmp_path):
    path = tmp_path / "colliculus.toml"
    path.write_text('contradictions = ["full"]\n', encoding="utf-8")
    assert load_config(path).contradictions == ("full",)
    path.write_text("", encoding="utf-8")
    assert load_config(path).contradictions == ()
    for wrong in ('"full"', "[1]", '[""]', "true"):
        path.write_text(f"contradictions = {wrong}\n", encoding="utf-8")
        with pytest.raises(ConfigError, match="contradictions: must be a list of names"):
            load_config(path)
