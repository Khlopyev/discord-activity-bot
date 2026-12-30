"""Переводы отчётов проверяются через обработчики команд и payload для Discord."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from discord import app_commands

from bot.cogs.slash import SlashCommands
from bot.i18n import Translator
from bot.stats import StatsService


@pytest.fixture
def reports(monkeypatch):
    monkeypatch.setattr("bot.stats.utcnow", lambda: datetime(2026, 12, 30, 12, tzinfo=timezone.utc))
    db = SimpleNamespace(season_scores=AsyncMock(return_value=[(123, 120)]),
                         user_daily_series=AsyncMock(return_value={
                             "2026-12-29": SimpleNamespace(message_count=3, voice_seconds=3660),
                         }))
    config = SimpleNamespace(timezone=timezone.utc, timezone_name="UTC",
                             combined_voice_weight=1, combined_message_weight=2)
    return SlashCommands(SimpleNamespace(stats=StatsService(db, config),
                                         settings=SimpleNamespace(is_opted_out=Mock(return_value=False))))


def invocation(locale):
    return SimpleNamespace(guild=SimpleNamespace(id=1), guild_id=1,
                           user=SimpleNamespace(id=123, display_name="Test"), locale=locale,
                           response=AsyncMock(), followup=AsyncMock())


@pytest.mark.asyncio
@pytest.mark.parametrize("locale,unit,level,goals", [
    ("en-US", "1h 01m", "Lv. 2", "Weekly goals"), ("ru", "1ч 01м", "ур. 2", "Задания недели"),
])
async def test_reports_use_callers_language(reports, locale, unit, level, goals):
    interaction = invocation(locale)
    await reports.trend.callback(reports, interaction)
    embed = interaction.followup.send.await_args.kwargs["embed"]
    assert unit in embed.fields[0].value and "+" + unit in embed.fields[-1].value
    await reports.season.callback(reports, interaction)
    assert level in interaction.followup.send.await_args.kwargs["embed"].description
    await reports.progress.callback(reports, interaction)
    reply = interaction.followup.send.await_args.kwargs
    assert reply["ephemeral"] and goals in reply["embed"].fields[0].name


@pytest.mark.asyncio
async def test_empty_and_optout(reports):
    reports.stats.db.user_daily_series.return_value = {}
    reports.stats.db.season_scores.return_value = []
    interaction = invocation("fr")
    await reports.trend.callback(reports, interaction)
    assert "No messages" in interaction.followup.send.await_args.kwargs["embed"].description
    await reports.season.callback(reports, interaction, previous=True)
    embed = interaction.followup.send.await_args.kwargs["embed"]
    assert "2026-11" in embed.title and "XP" in embed.description
    reports.bot.settings.is_opted_out.return_value = True
    reports.stats.db.season_scores.reset_mock()
    await reports.progress.callback(reports, interaction)
    assert "/optin" in interaction.response.send_message.await_args.args[0]
    assert interaction.response.send_message.await_args.kwargs["ephemeral"]
    reports.stats.db.season_scores.assert_not_awaited()


@pytest.mark.asyncio
async def test_command_descriptions_and_options(reports):
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    translator = Translator()
    await tree.set_translator(translator)
    for command in (reports.season, reports.progress, reports.trend):
        payload = await command.get_translated_payload(tree, translator)
        assert payload["description"].isascii()
        assert payload["description_localizations"]["ru"]
        for option in payload.get("options", []):
            assert option["description_localizations"]["ru"]
            assert option["name_localizations"]["ru"]
