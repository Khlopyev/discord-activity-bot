"""Discord registration, responses and server language selection, without a gateway."""

import re
from datetime import date, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from discord import app_commands
from discord.ext import commands

from bot.cogs.admin import Admin
from bot.cogs.community import Community
from bot.cogs.events import EventPlanner
from bot.cogs.leaderboard import ActivityHelp, Leaderboard
from bot.cogs.signups import SignupCommands
from bot.cogs.slash import SlashCommands
from bot.community import board, insights, schedule, tournaments
from bot.i18n import Translator, t
from bot.settings import SERVER_LANGUAGE, server_language

CYRILLIC = re.compile("[а-яё]", re.I)


def check_translations(item):
    assert 0 < len(item["description"]) <= 100
    assert not CYRILLIC.search(item["description"])
    assert 0 < len(item["description_localizations"]["ru"]) <= 100
    names = set()
    for option in item.get("options", []):
        if option["type"] not in (1, 2):
            name = option["name_localizations"]["ru"]
            assert re.fullmatch(r"[-_\w]{1,32}", name) and name == name.lower()
            assert name not in names
            names.add(name)
        check_translations(option)
    for choice in item.get("choices", []):
        assert not CYRILLIC.search(choice["name"])
        assert 0 < len(choice["name"]) <= 100
        assert 0 < len(choice["name_localizations"]["ru"]) <= 100


@pytest.mark.asyncio
async def test_every_registered_command_and_choice():
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    translator = Translator()
    await tree.set_translator(translator)
    for cog in (Admin, Community, EventPlanner, SignupCommands, SlashCommands):
        for command in cog.__cog_app_commands__:
            tree.add_command(command)
    for command in tree.get_commands():
        check_translations(await command.get_translated_payload(tree, translator))


def invocation(locale):
    permissions = SimpleNamespace(manage_guild=True, administrator=False)
    return SimpleNamespace(
        locale=locale,
        guild_id=1,
        guild=SimpleNamespace(id=1),
        id=123,
        user=SimpleNamespace(id=10, guild_permissions=permissions),
        permissions=permissions,
        response=AsyncMock(),
        followup=AsyncMock(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("locale,lang", [("en-GB", "en"), ("ru", "ru")])
async def test_all_50_community_modes(locale, lang, monkeypatch):
    today = date(2026, 12, 30)
    monkeypatch.setattr("bot.cogs.community.local_date", lambda *args: today)
    series = {
        (today - timedelta(days=i)).isoformat(): SimpleNamespace(message_count=i, voice_seconds=i * 60)
        for i in (1, 3, 10, 25)
    }
    bot = SimpleNamespace(
        db=SimpleNamespace(user_daily_series=AsyncMock(return_value=series), community_board=AsyncMock()),
        settings=SimpleNamespace(is_opted_out=Mock(return_value=False)),
        config=SimpleNamespace(timezone=timezone.utc, combined_voice_weight=1, combined_message_weight=2),
    )
    cog = Community(bot)
    it = invocation(locale)
    count = 0
    for cmd, module, args in (
        (cog.insight, insights, []),
        (cog.draw, tournaments, ["A,B,C,D,E"]),
        (cog.timetable, schedule, ["2027-01-30 19:00"]),
        (cog.board_command, board, []),
    ):
        for mode, key in module.OPTIONS.items():
            choice = app_commands.Choice(name="ignored", value=mode)
            bot.db.community_board.return_value = [dict(state="busy", n=4, priority=1, id=1, body="Example")]
            await cmd.callback(cog, it, choice, *args)
            response = it.followup.send.await_args.kwargs
            embed = response["embed"]
            assert response["ephemeral"] and embed.title == t(lang, key)
            assert embed.description
            if lang == "en":
                assert not CYRILLIC.search(embed.description), mode
            if module is board:
                assert t(lang, "board.state.busy") in embed.description
            count += 1
    assert count == 50


@pytest.mark.asyncio
async def test_errors_and_user_content_keep_their_own_language():
    cog = Community(SimpleNamespace(config=SimpleNamespace(timezone=timezone.utc)))
    it = invocation("en-US")
    mode = app_commands.Choice(name="Teams", value="teams")
    await cog.draw.callback(cog, it, mode, "A,a")
    assert "Duplicate names" in it.followup.send.await_args.kwargs["embed"].description
    await cog.draw.callback(cog, it, mode, "Юля,Костя")
    assert "Юля" in it.followup.send.await_args.kwargs["embed"].description
    await cog.timetable.callback(cog, it, app_commands.Choice(name="Time", value="invite"), "bad date")
    assert it.followup.send.await_args.kwargs["embed"].description == t("en", "time.error.format")
    it.response.is_done = Mock(return_value=True)
    await cog.cog_app_command_error(it, RuntimeError("internal detail"))
    it.followup.send.assert_awaited_with(t("en", "command.failed"), ephemeral=True)


@pytest.mark.asyncio
async def test_language_command_is_restricted_and_does_not_override_privacy_locale():
    settings = SimpleNamespace(update=AsyncMock(), is_opted_out=Mock(return_value=False))
    bot = SimpleNamespace(
        db=None,
        settings=settings,
        stats=None,
        config=SimpleNamespace(track_char_count=True, enable_presence_tracking=True),
    )
    cog = Admin(bot)
    it = invocation("ru")
    en = app_commands.Choice(name="English", value="en")
    it.permissions.manage_guild = False
    await cog.language.callback(cog, it, en)
    settings.update.assert_not_awaited()
    it.response.send_message.assert_awaited_with(t("ru", "admin.denied"), ephemeral=True)
    it.permissions.manage_guild = True
    await cog.language.callback(cog, it, en)
    settings.update.assert_awaited_once_with(1, {SERVER_LANGUAGE: "en"})
    assert "английский" in it.response.send_message.await_args.args[0]
    await cog.privacy.callback(cog, it)
    assert "Текст сообщений" in it.response.send_message.await_args.args[0]
    it.locale = "en-US"
    await cog.privacy.callback(cog, it)
    text = it.response.send_message.await_args.args[0]
    assert "character count" in text and "Rich Presence" in text and not CYRILLIC.search(text)


@pytest.mark.asyncio
async def test_help_and_prefix_use_guild_setting():
    assert server_language({}) == server_language({SERVER_LANGUAGE: "unknown"}) == "ru"
    bot = commands.Bot(command_prefix="?", intents=discord.Intents.none(), help_command=ActivityHelp())
    bot.stats = SimpleNamespace(trend_embed=AsyncMock())
    bot.settings = SimpleNamespace(get=AsyncMock(return_value={SERVER_LANGUAGE: "en"}))
    await bot.add_cog(Leaderboard(bot))
    ctx = SimpleNamespace(
        bot=bot, guild=SimpleNamespace(id=1), author=object(), clean_prefix="?", reply=AsyncMock()
    )
    await bot.help_command.command_callback(ctx)
    assert "?top" in ctx.reply.await_args.args[0] and "Member leaderboard" in ctx.reply.await_args.args[0]
    await bot.get_command("динамика").callback(bot.get_cog("Leaderboard"), ctx)
    bot.stats.trend_embed.assert_awaited_once_with(ctx.guild, ctx.author, lang="en")
    bot.settings.get.return_value = {}
    await bot.help_command.command_callback(ctx, command="лидеры")
    assert "Рейтинг участников" in ctx.reply.await_args.args[0]
    assert "?лидеры" in ctx.reply.await_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "locale,day,rollover", [("en-US", "Sunday", "+1 day"), ("ru", "воскресенье", "+1 день")]
)
async def test_event_poll_uses_organizer_locale(locale, day, rollover):
    cog = EventPlanner(
        SimpleNamespace(
            db=SimpleNamespace(heatmap_grid=AsyncMock(return_value={(0, 23): 10, (1, 4): 5})),
            config=SimpleNamespace(combined_voice_weight=1, combined_message_weight=1, timezone_name="UTC"),
        )
    )
    it = invocation(locale)
    it.channel = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(jump_url="https://example.org")))
    await cog.event_times.callback(cog, it, vote=True)
    poll = it.channel.send.await_args.kwargs["poll"]
    assert poll.answers[0].text.startswith(day)
    assert rollover in poll.answers[0].text
