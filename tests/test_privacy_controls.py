import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.config import Config
from bot.cogs.admin import Admin
from bot.cogs.text import TextTracker


@pytest.mark.parametrize("commands,chars", [(True, True), (True, False), (False, True), (False, False)])
def test_content_intent_and_token_repr(monkeypatch, commands, chars):
    monkeypatch.setenv("DISCORD_TOKEN", "test-token-for-repr")
    monkeypatch.setenv("ENABLE_TEXT_COMMANDS", str(commands))
    monkeypatch.setenv("TRACK_CHAR_COUNT", str(chars))
    config = Config.from_env()
    assert config.needs_message_content == (commands or chars)
    assert config.token not in repr(config)


@pytest.mark.asyncio
@pytest.mark.parametrize("opted_out", [True, False])
async def test_privacy_status_is_private_and_scoped(opted_out):
    bot = Mock()
    bot.settings.is_opted_out.return_value = opted_out
    interaction = SimpleNamespace(guild_id=17, user=SimpleNamespace(id=23), response=AsyncMock())
    await Admin.privacy.callback(Admin(bot), interaction)
    bot.settings.is_opted_out.assert_called_once_with(17, 23)
    reply = interaction.response.send_message.await_args
    assert reply.kwargs == {"ephemeral": True}
    assert ("/optin" if opted_out else "/optout") in reply.args[0]
    assert "«Не иду»" in reply.args[0]


@pytest.mark.asyncio
async def test_optout_drains_failed_flush_and_preserves_other_guild():
    tracker = object.__new__(TextTracker)
    tracker._lock = asyncio.Lock()
    tracker._flush_lock = asyncio.Lock()
    tracker._buffer = {(gid, 23, 3, "2026-12-05"): [1, 0] for gid in (17, 18)}
    tracker._heat = {(gid, 23, 5, 12): 1 for gid in (17, 18)}
    tracker._users = {23: "alice"}
    started, release = asyncio.Event(), asyncio.Event()

    async def fail_write(*args):
        started.set()
        await release.wait()
        raise RuntimeError("database temporarily unavailable")

    tracker.db = SimpleNamespace(add_message_counts=fail_write)
    flush = asyncio.create_task(tracker.flush())
    await started.wait()
    discard = asyncio.create_task(tracker.discard_user(17, 23))
    release.set()
    await asyncio.gather(flush, discard)
    assert tracker._buffer == {(18, 23, 3, "2026-12-05"): [1, 0]}
    assert tracker._heat == {(18, 23, 5, 12): 1}
    assert tracker._users == {23: "alice"}
