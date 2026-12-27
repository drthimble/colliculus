import os
import stat

from colliculus_app.instance import open_instance
from colliculus_app.token import McpToken


def test_a_token_is_made_once_kept_and_readable_by_the_user_alone(tmp_path):
    instance = open_instance(None, home=tmp_path / "i")
    first = McpToken(instance)
    assert len(first.value) >= 32 and McpToken(instance).value == first.value
    if os.name != "nt":  # POSIX modes
        assert stat.S_IMODE((instance.secrets_dir / "mcp.token").stat().st_mode) == 0o600


def test_a_new_token_locks_the_old_one_out_at_once(tmp_path):
    token = McpToken(open_instance(None, home=tmp_path / "i"))
    old = token.value
    assert token.matches(old) and not token.matches("") and not token.matches("ä")
    token.renew()
    assert not token.matches(old) and token.matches(token.value)
    assert McpToken(token.instance).value == token.value
