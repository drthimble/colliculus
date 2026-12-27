import pytest

from colliculus.config import ConfigError, load_config
from colliculus.config_edit import edit_config

TEXT = (
    '# mine\ninclude = "a.toml"  # Spine\nlater_days = 3\n\n[server]\nport = 9000 # taken care of\n'
)


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "colliculus.toml"
    path.write_text(TEXT, encoding="utf-8")
    return path


def test_values_change_and_comments_stay(path):
    edit_config(path, {"include": "/b/spine.toml", "later_days": 7, "server.port": 9001})
    text = path.read_text(encoding="utf-8")
    assert "# mine" in text and "# Spine" in text and "# taken care of" in text
    config = load_config(path)
    include = path.parent / "/b/spine.toml"  # on Windows with the drive of the config file
    assert (config.include, config.later_days, config.port) == (include, 7, 9001)


def test_a_new_key_stands_before_the_first_table_and_a_new_table_is_made(path):
    edit_config(path, {"recurring_months": 6, "llm.model": "x"})
    config = load_config(path)
    assert (config.recurring_months, config.port, config.llm) == (6, 9000, {"model": "x"})


def test_none_takes_a_key_away_and_an_empty_table_with_it(path):
    edit_config(path, {"llm.model": "x"})
    edit_config(path, {"llm.model": None, "later_days": None, "llm.base_url": None})
    config = load_config(path)
    assert (config.later_days, config.llm) == (14, {}) and "llm" not in path.read_text(
        encoding="utf-8"
    )


def test_an_edit_that_would_break_the_file_changes_nothing(path):
    with pytest.raises(ConfigError, match="later_days"):
        edit_config(path, {"later_days": 0})
    assert path.read_text(encoding="utf-8") == TEXT


def test_an_edit_that_changes_nothing_does_not_touch_the_file(path):
    before = path.stat().st_mtime_ns
    edit_config(path, {"later_days": 3})
    assert path.stat().st_mtime_ns == before


def test_a_table_with_comments_stays_when_its_last_key_goes(path):
    path.write_text(TEXT + '\n[llm]\n# tried on Sunday\nmodel = "x"\n', encoding="utf-8")
    edit_config(path, {"llm.model": None})
    assert "# tried on Sunday" in path.read_text(encoding="utf-8") and load_config(path).llm == {}
