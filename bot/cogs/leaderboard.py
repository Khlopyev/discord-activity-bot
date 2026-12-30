"""Текстовые команды статистики.

Оставлены для совместимости с MVP и как запасной вариант, если слэш-команды
не синхронизировались. Вся логика — в `StatsService`.
"""

from __future__ import annotations

import discord
from discord.ext import commands

from ..i18n import LEGACY, t
from ..settings import server_language
from ..stats import MAX_LIMIT, StatsService, UnknownArgument, resolve_metric, resolve_period


async def text_language(ctx: commands.Context) -> str:
    if ctx.guild is None:
        return LEGACY
    return server_language(await ctx.bot.settings.get(ctx.guild.id))


class ActivityHelp(commands.HelpCommand):
    """Show the commands enabled for this bot, including aliases."""

    async def command_callback(self, ctx, *, command=None):
        lang = await text_language(ctx)
        if command:
            target = ctx.bot.get_command(command)
            if target is None or target.hidden:
                await ctx.reply(t(lang, "help.unknown", prefix=ctx.clean_prefix), mention_author=False)
                return
            items = [target]
        else:
            items = sorted((c for c in ctx.bot.commands if not c.hidden), key=lambda c: c.name)
        lines = [t(lang, "help.title")]
        for item in items:
            usage = t(lang, "usage." + item.name)
            lines.append(f"`{ctx.clean_prefix}{item.name}{usage}` · " + t(lang, "help." + item.name))
            if command and item.aliases:
                aliases = ", ".join(ctx.clean_prefix + alias for alias in item.aliases)
                lines.append(t(lang, "help.aliases", aliases=aliases))
        await ctx.reply("\n".join(lines), mention_author=False)


class Leaderboard(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.stats: StatsService = bot.stats

    @commands.command(ignore_extra=False, name="top", aliases=["leaderboard", "лидеры"])
    @commands.guild_only()
    async def top(
        self,
        ctx: commands.Context,
        metric: str = "combined",
        period: str = "all",
        limit: int = 10,
    ) -> None:
        """Топ активных участников.

        Примеры: `!top`, `!top voice week`, `!top text month 15`
        """
        lang = await text_language(ctx)
        try:
            metric_key = resolve_metric(metric, lang=lang)
            period_key = resolve_period(period, lang=lang)
        except UnknownArgument as exc:
            await ctx.reply(t(lang, "text.args", reason=exc), mention_author=False)
            return

        if not 1 <= limit <= MAX_LIMIT:
            await ctx.reply(t(lang, "text.limit"), mention_author=False)
            return
        embed = await self.stats.leaderboard_embed(ctx.guild, metric_key, period_key, limit, lang=lang)
        await ctx.reply(embed=embed, mention_author=False)

    @commands.command(ignore_extra=False, name="trend", aliases=["динамика"])
    @commands.guild_only()
    async def trend(self, ctx: commands.Context, member: discord.Member | None = None):
        """Активность за две недели. Примеры: `!trend`, `!trend @user`"""
        lang = await text_language(ctx)
        embed = await self.stats.trend_embed(ctx.guild, member or ctx.author, lang=lang)
        await ctx.reply(embed=embed, mention_author=False)

    @commands.command(ignore_extra=False, name="stats", aliases=["me", "стата"])
    @commands.guild_only()
    async def stats_command(
        self,
        ctx: commands.Context,
        member: discord.Member | None = None,
        period: str = "all",
    ) -> None:
        """Статистика участника. Примеры: `!stats`, `!stats @user week`"""
        lang = await text_language(ctx)
        try:
            period_key = resolve_period(period, lang=lang)
        except UnknownArgument as exc:
            await ctx.reply(t(lang, "text.args", reason=exc), mention_author=False)
            return

        embed = await self.stats.user_embed(ctx.guild, member or ctx.author, period_key, lang=lang)
        await ctx.reply(embed=embed, mention_author=False)

    @commands.command(ignore_extra=False, name="heatmap", aliases=["карта"])
    @commands.guild_only()
    async def heatmap(
        self, ctx: commands.Context, member: discord.Member | None = None
    ) -> None:
        """Тепловая карта активности. Примеры: `!heatmap`, `!heatmap @user`"""
        lang = await text_language(ctx)
        async with ctx.typing():
            image, error = await self.stats.heatmap_image(ctx.guild, member, lang=lang)
        if image is None:
            await ctx.reply(error, mention_author=False)
            return
        await ctx.reply(file=image, mention_author=False)

    @commands.command(ignore_extra=False, name="games", aliases=["игры"])
    @commands.guild_only()
    async def games(self, ctx: commands.Context, period: str = "all", limit: int = 10) -> None:
        """Топ игр на сервере. Примеры: `!games`, `!games week`"""
        lang = await text_language(ctx)
        try:
            period_key = resolve_period(period, lang=lang)
        except UnknownArgument as exc:
            await ctx.reply(t(lang, "text.args", reason=exc), mention_author=False)
            return

        if not 1 <= limit <= MAX_LIMIT:
            await ctx.reply(t(lang, "text.limit"), mention_author=False)
            return
        embed = await self.stats.games_embed(ctx.guild, period_key, limit, lang=lang)
        await ctx.reply(embed=embed, mention_author=False)

    @commands.command(ignore_extra=False, name="profile", aliases=["card", "профиль"])
    @commands.guild_only()
    async def profile(
        self, ctx: commands.Context, member: discord.Member | None = None
    ) -> None:
        """Карточка активности картинкой. Примеры: `!profile`, `!profile @user`"""
        lang = await text_language(ctx)
        async with ctx.typing():
            card = await self.stats.profile_card(ctx.guild, member or ctx.author, lang=lang)
        await ctx.reply(file=card, mention_author=False)

    @commands.command(ignore_extra=False, name="serverstats", aliases=["сервер"])
    @commands.guild_only()
    async def serverstats(self, ctx: commands.Context, period: str = "all") -> None:
        """Сводка по серверу. Примеры: `!serverstats`, `!serverstats week`"""
        lang = await text_language(ctx)
        try:
            period_key = resolve_period(period, lang=lang)
        except UnknownArgument as exc:
            await ctx.reply(t(lang, "text.args", reason=exc), mention_author=False)
            return

        embed = await self.stats.server_embed(ctx.guild, period_key, lang=lang)
        await ctx.reply(embed=embed, mention_author=False)
