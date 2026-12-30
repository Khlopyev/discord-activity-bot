"""Command-level checks using a temporary SQLite database and simulated Discord objects."""

import asyncio
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord
import pytest
import pytest_asyncio

from bot.cogs.admin import Admin, ExportTooLarge
from bot.cogs.leaderboard import Leaderboard
from bot.cogs.presence import PresenceTracker
from bot.cogs.slash import SlashCommands
from bot.cogs.text import TextTracker
from bot.cogs.voice import VoiceTracker
from bot.db import Database
from bot.settings import SettingsStore, SUMMARY_CHANNEL
from bot.stats import StatsService


@pytest_asyncio.fixture
async def bot(tmp_path, monkeypatch):
    cfg = NS(
        timezone=timezone.utc,
        timezone_name="UTC",
        combined_voice_weight=1,
        combined_message_weight=2,
        leaderboard_cache_ttl=90,
        min_session_seconds=1,
        enable_presence_tracking=True,
        tracked_activity_types={"playing"},
        excluded_channel_ids=frozenset(),
        exclude_afk_channel=True,
        track_char_count=True,
    )
    db = Database(str(tmp_path / "commands.db"), timezone.utc)
    await db.connect()
    await db.upsert_guild(1, "Server")
    await db.upsert_users([(11, "Alice", False), (22, "Bob", False)])
    service = StatsService(db, cfg)
    monkeypatch.setattr(service, "_avatar_bytes", AsyncMock(return_value=None))
    trackers = {}
    instance = NS(db=db, config=cfg, settings=SettingsStore(db), stats=service, get_cog=trackers.get)
    for cls in [TextTracker, VoiceTracker, PresenceTracker]:
        tracker = object.__new__(cls)
        tracker.db, tracker.settings, tracker.config = db, instance.settings, cfg
        tracker._lock = asyncio.Lock()
        tracker._sessions = {}
        tracker._reconciled = True
        trackers[cls.__name__] = tracker
    text = trackers["TextTracker"]
    text._flush_lock = asyncio.Lock()
    text._buffer, text._heat, text._users = {}, {}, {}
    try:
        yield instance
    finally:
        await db.close()


def invocation(lang="en-US", admin=True):
    guild = NS(id=1, name="Server", icon=None, afk_channel=None, get_channel=lambda i: None)
    perms = discord.Permissions(manage_guild=admin)
    channel = NS(id=90, guild=guild, mention="<#90>")
    user = NS(
        id=11,
        guild=guild,
        display_name="Alice",
        bot=False,
        guild_permissions=perms,
        display_avatar=NS(url="https://example.org/a.png"),
        voice=NS(channel=channel, self_stream=True),
        activities=[discord.Game("Test")],
    )
    guild.get_member = lambda uid: user if uid == 11 else None
    return NS(
        user=user,
        guild=guild,
        guild_id=1,
        locale=lang,
        permissions=perms,
        response=AsyncMock(),
        followup=AsyncMock(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["ru", "en-US"])
async def test_reports_and_prefix_commands_with_real_stats(bot, lang):
    it = invocation(lang)
    now = datetime.now(timezone.utc)
    await bot.db.add_message_counts([(1, 11, 90, now.date().isoformat(), 3, 10)], [(1, 11, 1, 8, 3)])
    commands = SlashCommands(bot)
    for cmd in commands.get_app_commands():
        it = invocation(lang)
        await cmd.callback(commands, it)
        calls = it.response.send_message.await_args_list + it.followup.send.await_args_list
        assert len(calls) == 1, cmd.name
        args = calls[0].kwargs
        if cmd.name in ("profile", "heatmap"):
            assert args["file"].fp.read(8) == b"\x89PNG\r\n\x1a\n"
        else:
            assert args["embed"].title
        assert args.get("ephemeral", False) == (cmd.name in {"help", "progress"})
    await bot.settings.update(1, {"language": lang[:2]})
    prefix = Leaderboard(bot)
    ctx = NS(guild=it.guild, author=it.user, bot=bot, typing=nullcontext, reply=AsyncMock())
    for cmd in prefix.get_commands():
        ctx.reply.reset_mock()
        await cmd.callback(prefix, ctx)
        ctx.reply.assert_awaited_once()
        assert ctx.reply.await_args.kwargs["mention_author"] is False
    await prefix.top.callback(prefix, ctx, limit=26)
    assert "25" in ctx.reply.await_args.args[0]


@pytest.mark.asyncio
async def test_guide_hides_admin_operations(bot):
    cmd = SlashCommands(bot)
    for admin in (True, False):
        it = invocation(admin=admin)
        await cmd.guide.callback(cmd, it)
        guide = it.response.send_message.await_args.kwargs["embed"]
        text = str(guide.to_dict())
        assert ("/admin reset-stats" in text) == admin
        assert "/privacy" in text and "/signup list" in text
        assert len(guide) < 6000 and max(len(field.value) for field in guide.fields) <= 1024


@pytest.mark.asyncio
@pytest.mark.parametrize("individual", [False, True])
async def test_reset_clears_buffer_and_restarts_only_target_sessions(bot, individual, monkeypatch):
    it = invocation()
    text, voice, presence = [bot.get_cog(name) for name in ("TextTracker", "VoiceTracker", "PresenceTracker")]
    for gid, uid in [(1, 11), (1, 22), (2, 11)]:
        text._buffer[gid, uid, 90, "2026-12-01"] = [5, 0]
        text._users[uid] = "name"
        text._heat[gid, uid, 0, 9] = 5
    await voice.apply_state(it.user, it.user.voice)
    await presence.apply_activity(it.user)
    now = datetime.now(timezone.utc) + timedelta(hours=2)
    monkeypatch.setattr("bot.cogs.admin.utcnow", lambda: now)
    other = await bot.db.open_voice_session(
        guild_id=2, user_id=11, channel_id=1, joined_at=now - timedelta(minutes=5), is_stream=False
    )
    voice._sessions[2, 11] = other
    cog = Admin(bot)
    await cog.reset_stats.callback(cog, it, False)
    assert len(text._buffer) == 3
    await cog.reset_stats.callback(cog, it, True, it.user if individual else None)
    assert set(k[:2] for k in text._buffer) == ({(2, 11), (1, 22)} if individual else {(2, 11)})
    assert len(text._heat) == len(text._buffer)
    await text.flush()
    assert await bot.db.user_totals(1, 11, voice_weight=1, message_weight=1) is None
    assert voice._sessions[2, 11].joined_at == now - timedelta(minutes=5)
    assert voice._sessions[1, 11].joined_at == presence._sessions[1, 11].started_at == now
    assert next(row for row in await bot.db.fetch_open_sessions() if row.guild_id == 1).joined_at == now
    await bot.db.credit_session(voice._sessions[1, 11], now + timedelta(minutes=1), min_session_seconds=1)
    await bot.db.credit_presence(presence._sessions[1, 11], now + timedelta(minutes=1), min_session_seconds=1)
    assert (await bot.db.guild_totals(1)).voice_seconds == 60
    assert (await bot.db.top_games(1))[0].seconds == 60


@pytest.mark.asyncio
async def test_optin_resumes_voice_and_game_without_rejoining(bot):
    cog, it = Admin(bot), invocation()
    voice = bot.get_cog("VoiceTracker")
    presence = bot.get_cog("PresenceTracker")
    await voice.apply_state(it.user, it.user.voice)
    await presence.apply_activity(it.user)
    await cog.optout.callback(cog, it)
    assert not voice._sessions and not presence._sessions
    assert not await bot.db.fetch_open_sessions()
    await voice.apply_state(it.user, it.user.voice)
    assert not voice._sessions
    await cog.optin.callback(cog, it)
    assert (1, 11) in voice._sessions and (1, 11) in presence._sessions


@pytest.mark.asyncio
async def test_invalidation_during_query_cannot_restore_cached_data(bot):
    async def simulate_query():
        bot.stats.invalidate(1)
        return ["old"]

    await bot.stats._cached(("top", 1), simulate_query)
    assert not bot.stats._cache


@pytest.mark.asyncio
async def test_admin_permissions_and_effective_exclusions(bot, monkeypatch):
    admin = Admin(bot)
    for cmd in admin.admin.commands:
        it = invocation(admin=False)
        args = {
            "exclude-channel": [None],
            "include-channel": [None],
            "reset-stats": [True],
            "language": [None],
        }.get(cmd.name, [])
        await cmd.callback(admin, it, *args)
        assert "Manage Server" in it.response.send_message.await_args.args[0]
    it = invocation()
    channel = it.user.voice.channel
    it.guild.voice_channels, it.guild.stage_channels = [], []
    await admin.exclude_channel.callback(admin, it, channel)
    assert channel.id in bot.settings.excluded_channels(1)
    it.guild.afk_channel = channel
    await admin.include_channel.callback(admin, it, channel)
    assert "still excluded" in it.followup.send.await_args.args[0]
    bot.config.excluded_channel_ids = set(range(1000, 1100))
    await admin.exclusions.callback(admin, it)
    assert it.response.send_message.await_args.kwargs["file"].filename == "exclusions.txt"
    await admin.summary_channel.callback(admin, it, channel, False, False)
    assert (await bot.settings.get(1))[SUMMARY_CHANNEL] is None
    for fmt in ("json", "csv"):
        await admin.export.callback(admin, it, NS(value=fmt))
        assert it.followup.send.await_args.kwargs["ephemeral"]
    blob, _ = await admin._collect_export(1, "csv")
    monkeypatch.setattr("bot.cogs.admin.MAX_UPLOAD_BYTES", len(blob) - 1)
    with pytest.raises(ExportTooLarge):
        await admin._collect_export(1, "csv")


@pytest.mark.asyncio
async def test_failed_privacy_transaction_preserves_state_for_retry(bot):
    import sqlite3

    it = invocation()
    await bot.db.add_message_counts([(1, 11, 90, "2026-12-01", 3, 10)])
    await bot.db.conn.execute(
        """CREATE TRIGGER simulate_error BEFORE DELETE ON message_events_daily
           BEGIN SELECT RAISE(ABORT, 'test failure'); END"""
    )
    text = bot.get_cog("TextTracker")
    text._buffer[1, 11, 90, "2026-12-01"] = [5, 0]
    with pytest.raises(sqlite3.IntegrityError):
        await Admin.optout.callback(Admin(bot), it)
    assert not bot.settings.is_opted_out(1, 11)
    assert (1, 11) not in await bot.db.fetch_optouts()
    assert (await bot.db.guild_totals(1)).message_count == 3
    assert text._buffer
    it.followup.send.assert_not_awaited()
