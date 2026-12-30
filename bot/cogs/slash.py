"""Слэш-команды (раздел 4 брифа: стандарт де-факто, этап v2).

Логика общая с текстовыми командами — обе обёртки зовут `StatsService`.
"""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from .localized import LocalizedCog
from ..i18n import interaction_lang, t
from ..stats import MAX_LIMIT, StatsService

METRIC_CHOICES = [
    app_commands.Choice(name="Voice channels", value="voice"),
    app_commands.Choice(name="Messages", value="text"),
    app_commands.Choice(name="Overall score", value="combined"),
]

PERIOD_CHOICES = [
    app_commands.Choice(name="Today", value="day"),
    app_commands.Choice(name="This week", value="week"),
    app_commands.Choice(name="This month", value="month"),
    app_commands.Choice(name="All time", value="all"),
]


class SlashCommands(LocalizedCog):
    error_key = "activity.error"

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.stats: StatsService = bot.stats

    @app_commands.command(name="help", description="Find commands and see what they do")
    @app_commands.guild_only()
    async def guide(self, interaction: discord.Interaction):
        lang = interaction_lang(interaction)
        embed = discord.Embed(title=t(lang, "guide.title"), description=t(lang, "guide.welcome"))
        sections = ["stats", "events", "privacy"]
        if interaction.permissions.manage_guild:
            sections.append("admin")
        for section in sections:
            embed.add_field(name=t(lang, f"guide.{section}"), value=t(lang, f"guide.{section}_body"), inline=False)
        embed.set_footer(text=t(lang, "guide.zone", zone=self.bot.config.timezone_name))
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="leaderboard", description="Show the most active server members")
    @app_commands.describe(
        metric="Ranking metric", period="Time period", limit="Number of places to show (1–25)"
    )
    @app_commands.choices(metric=METRIC_CHOICES, period=PERIOD_CHOICES)
    @app_commands.guild_only()
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        metric: app_commands.Choice[str] | None = None,
        period: app_commands.Choice[str] | None = None,
        limit: app_commands.Range[int, 1, MAX_LIMIT] = 10,
    ) -> None:
        embed = await self.stats.leaderboard_embed(
            interaction.guild,
            metric.value if metric else "combined",
            period.value if period else "all",
            limit, lang=interaction_lang(interaction),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="season", description="Show the top 10 members by season XP")
    @app_commands.describe(previous="Show last month’s results")
    @app_commands.guild_only()
    async def season(self, interaction: discord.Interaction, previous: bool = False):
        await interaction.response.defer()
        embed = await self.stats.season_embed(interaction.guild, previous, lang=interaction_lang(interaction))
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="progress", description="View your level, XP and weekly goals")
    @app_commands.guild_only()
    async def progress(self, interaction: discord.Interaction):
        lang = interaction_lang(interaction)
        if self.bot.settings.is_opted_out(interaction.guild_id, interaction.user.id):
            await interaction.response.send_message(t(lang, "progress.off"), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        embed = await self.stats.progress_embed(interaction.guild, interaction.user, lang=lang)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="trend", description="Compare activity over two weeks")
    @app_commands.describe(user="Member to compare (defaults to you)")
    @app_commands.guild_only()
    async def trend(self, interaction: discord.Interaction, user: discord.Member | None = None):
        await interaction.response.defer()
        embed = await self.stats.trend_embed(interaction.guild, user or interaction.user, lang=interaction_lang(interaction))
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="stats", description="View a member’s activity")
    @app_commands.describe(user="Member to show", period="Time period")
    @app_commands.choices(period=PERIOD_CHOICES)
    @app_commands.guild_only()
    async def stats_command(
        self,
        interaction: discord.Interaction,
        user: discord.Member | None = None,
        period: app_commands.Choice[str] | None = None,
    ) -> None:
        embed = await self.stats.user_embed(
            interaction.guild, user or interaction.user, period.value if period else "all", lang=interaction_lang(interaction)
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="heatmap", description="Show activity by weekday and hour"
    )
    @app_commands.describe(user="Member to show (defaults to the entire server)")
    @app_commands.guild_only()
    async def heatmap(
        self, interaction: discord.Interaction, user: discord.Member | None = None
    ) -> None:
        await interaction.response.defer()
        image, error = await self.stats.heatmap_image(interaction.guild, user, lang=interaction_lang(interaction))
        if image is None:
            await interaction.followup.send(error)
            return
        await interaction.followup.send(file=image)

    @app_commands.command(name="games", description="Show the most played games on this server")
    @app_commands.describe(period="Time period", limit="Number of games to show (1–25)")
    @app_commands.choices(period=PERIOD_CHOICES)
    @app_commands.guild_only()
    async def games(
        self,
        interaction: discord.Interaction,
        period: app_commands.Choice[str] | None = None,
        limit: app_commands.Range[int, 1, MAX_LIMIT] = 10,
    ) -> None:
        # Топ игр читает всю таблицу игровых событий гильдии. Даже с
        # индексами на двухлетней истории это сотни миллисекунд, а на сервере
        # медленнее, чем на машине разработчика: в три секунды Discord лучше
        # не упираться.
        await interaction.response.defer()
        embed = await self.stats.games_embed(
            interaction.guild, period.value if period else "all", limit, lang=interaction_lang(interaction)
        )
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="profile", description="Show a member’s activity card")
    @app_commands.describe(user="Member whose card to show")
    @app_commands.guild_only()
    async def profile(
        self, interaction: discord.Interaction, user: discord.Member | None = None
    ) -> None:
        # Рендер и скачивание аватара занимают заметное время — отвечаем отложенно,
        # иначе Discord закроет взаимодействие по трёхсекундному таймауту.
        await interaction.response.defer()
        card = await self.stats.profile_card(interaction.guild, user or interaction.user, lang=interaction_lang(interaction))
        await interaction.followup.send(file=card)

    @app_commands.command(name="serverstats", description="View server activity")
    @app_commands.describe(period="Time period")
    @app_commands.choices(period=PERIOD_CHOICES)
    @app_commands.guild_only()
    async def serverstats(
        self,
        interaction: discord.Interaction,
        period: app_commands.Choice[str] | None = None,
    ) -> None:
        # Самая тяжёлая команда: сводка складывается из полудюжины запросов,
        # каждый из которых читает гильдию целиком.
        await interaction.response.defer()
        embed = await self.stats.server_embed(
            interaction.guild, period.value if period else "all", lang=interaction_lang(interaction)
        )
        await interaction.followup.send(embed=embed)
