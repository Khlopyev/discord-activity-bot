"""Сборка ответов со статистикой — общий слой для текстовых и слэш-команд.

Команды остаются тонкими: они только разбирают аргументы и отдают эмбед,
собранный здесь. Благодаря этому `!top voice week` и `/leaderboard` дают
идентичный результат.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import timedelta
from io import BytesIO

import discord

from .card import CHART_DAYS, CardData, render_card
from .config import Config
from .i18n import LEGACY, t, weekday_name
from .trends import completed_week
from .seasons import level_progress, season_bounds
from .heatmap import HeatmapData, render_heatmap
from .db import Database, GuildTotals, LeaderboardRow
from .timeutil import (
    ISO_DATE,
    format_duration,
    format_hour_range,
    local_date,
    period_start,
    utcnow,
)

log = logging.getLogger(__name__)

MAX_LIMIT = 25
MEDALS = ("🥇", "🥈", "🥉")

METRIC_ALIASES = {
    "voice": "voice", "войс": "voice", "голос": "voice", "v": "voice",
    "text": "text", "текст": "text", "msg": "text", "messages": "text", "t": "text",
    "combined": "combined", "all": "combined", "общий": "combined", "c": "combined",
}

PERIOD_ALIASES = {
    "day": "day", "today": "day", "день": "day", "сегодня": "day", "d": "day",
    "week": "week", "неделя": "week", "нед": "week", "w": "week",
    "month": "month", "месяц": "month", "мес": "month", "m": "month",
    "all": "all", "alltime": "all", "всё": "all", "все": "all", "a": "all",
}

# Название игры приходит из Rich Presence, то есть его задаёт произвольное
# стороннее приложение, и длина ничем не ограничена. Discord отклоняет эмбед
# целиком, если описание длиннее 4096 символов или поле длиннее 1024, так что
# одна игра с длинным названием ломала и /games, и автосводку.
#
# Предел выбран с запасом: escape_markdown в худшем случае удваивает длину,
# и 25 строк по (2 * 50 + служебные) укладываются в лимит описания.
MAX_GAME_NAME = 50

_WHITESPACE = re.compile(r"\s+")


def game_label(name: str) -> str:
    """Привести название игры к виду, пригодному для строки эмбеда."""
    label = _WHITESPACE.sub(" ", name).strip()
    if len(label) > MAX_GAME_NAME:
        label = label[: MAX_GAME_NAME - 1].rstrip() + "…"
    return label


class UnknownArgument(ValueError):
    """Пользователь передал неизвестную метрику или период."""


def resolve_metric(raw: str, *, lang: str = LEGACY) -> str:
    key = METRIC_ALIASES.get(raw.strip().lower())
    if key is None:
        raise UnknownArgument(
            t(lang, "stats.metric", raw=raw)
        )
    return key


def resolve_period(raw: str, *, lang: str = LEGACY) -> str:
    key = PERIOD_ALIASES.get(raw.strip().lower())
    if key is None:
        raise UnknownArgument(
            t(lang, "stats.period", raw=raw)
        )
    return key


class StatsService:
    def __init__(self, db: Database, config: Config) -> None:
        self.db = db
        self.config = config
        # Кэш лидербордов и сводок (раздел 7 брифа).
        self._cache: dict[tuple, tuple[float, object]] = {}

    # --- вспомогательное ---

    @property
    def _weights(self) -> dict[str, float]:
        return {
            "voice_weight": self.config.combined_voice_weight,
            "message_weight": self.config.combined_message_weight,
        }

    def since(self, period: str) -> str | None:
        today = local_date(utcnow(), self.config.timezone)
        return period_start(today, period)

    async def _cached(self, key: tuple, factory):
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
        # invalidate() заменяет словарь. Запрос, начатый до удаления, не
        # должен записать устаревшие данные в новый кэш после /optout.
        cache = self._cache
        value = await factory()
        if cache is self._cache and self.config.leaderboard_cache_ttl > 0:
            self._cache[key] = (now + self.config.leaderboard_cache_ttl, value)
        return value

    def invalidate(self, guild_id: int) -> None:
        """Забыть всё, что закэшировано по гильдии.

        Вызывается после удаления данных. Само по себе устаревание по TTL для
        этого не годится: после `/optout` человек получает ответ, что его
        история удалена, и всё это время продолжает висеть в лидерборде —
        ровно то, от чего он отказался.

        Ключи кэша строятся как (вид, guild_id, ...), поэтому гильдия
        определяется вторым элементом.
        """
        now = time.monotonic()
        self._cache = {
            key: entry
            for key, entry in self._cache.items()
            # Заодно выбрасываем протухшее: раньше записи оставались в словаре
            # навсегда, TTL лишь помечал их негодными при чтении.
            if key[1] != guild_id and entry[0] > now
        }

    def _footer(self, period: str, *, with_formula: bool, lang: str = LEGACY) -> str:
        base = t(lang, "stats.footer", period=t(lang, "period." + period), tz=self.config.timezone_name)
        if with_formula:
            base += (
                t(lang, "stats.formula", voice=self.config.combined_voice_weight, messages=self.config.combined_message_weight)
            )
        return base

    @staticmethod
    def display_name(guild: discord.Guild, row: LeaderboardRow) -> str:
        member = guild.get_member(row.user_id)
        if member is not None:
            return member.display_name
        return row.username or f"ID {row.user_id}"

    @staticmethod
    def _channel_label(guild: discord.Guild, channel_id: int, *, lang: str = LEGACY) -> str:
        channel = guild.get_channel(channel_id)
        if channel is not None:
            return channel.mention
        return t(lang, "stats.deleted", channel=channel_id)

    # --- лидерборд ---

    async def leaderboard_embed(
        self, guild: discord.Guild, metric: str, period: str, limit: int, *, lang: str = LEGACY
    ) -> discord.Embed:
        limit = max(1, min(limit, MAX_LIMIT))
        rows: list[LeaderboardRow] = await self._cached(
            ("top", guild.id, metric, period, limit),
            lambda: self.db.leaderboard(
                guild.id, metric, limit=limit, since=self.since(period), **self._weights
            ),
        )

        # В заголовке — сколько мест реально показано, а не сколько запрошено:
        # «Топ-25» при двенадцати строках выглядит как потерянные данные.
        embed = discord.Embed(
            title=t(lang, "stats.top", count=len(rows) or limit, metric=t(lang, "metric." + metric)),
            colour=discord.Colour.blurple(),
        )
        if not rows:
            embed.description = t(lang, "stats.empty")
            embed.set_footer(text=self._footer(period, lang=lang, with_formula=False))
            return embed

        lines = []
        for index, row in enumerate(rows, start=1):
            prefix = MEDALS[index - 1] if index <= len(MEDALS) else f"`{index:>2}.`"
            name = discord.utils.escape_markdown(self.display_name(guild, row))
            lines.append(f"{prefix} **{name}** — {self._metric_value(metric, row, lang=lang)}")

        embed.description = "\n".join(lines)
        embed.set_footer(text=self._footer(period, lang=lang, with_formula=metric == "combined"))
        return embed

    @staticmethod
    def _metric_value(metric: str, row: LeaderboardRow, *, lang: str = LEGACY) -> str:
        if metric == "voice":
            value = format_duration(row.voice_seconds, lang=lang)
            if row.stream_seconds:
                value += t(lang, "stats.streaming", time=format_duration(row.stream_seconds, lang=lang))
            return value
        if metric == "text":
            return t(lang, "stats.count", count=row.message_count)
        return (
            t(lang, "stats.score", score=row.combined_score, time=format_duration(row.voice_seconds, lang=lang), count=row.message_count)
        )

    # --- профиль участника ---

    async def user_embed(
        self, guild: discord.Guild, member: discord.abc.User, period: str, *, lang: str = LEGACY
    ) -> discord.Embed:
        since = self.since(period)
        totals = await self.db.user_totals(guild.id, member.id, since=since, **self._weights)

        embed = discord.Embed(
            title=t(lang, "stats.user", name=member.display_name), colour=discord.Colour.blurple()
        )
        embed.set_thumbnail(url=member.display_avatar.url)

        if totals is None:
            embed.description = t(lang, "stats.no_period", period=t(lang, "period." + period))
            embed.set_footer(text=self._footer(period, lang=lang, with_formula=False))
            return embed

        embed.add_field(name=t(lang, "stats.voice"), value=format_duration(totals.voice_seconds, lang=lang))
        embed.add_field(name=t(lang, "stats.messages"), value=str(totals.message_count))
        embed.add_field(name=t(lang, "stats.rating"), value=t(lang, "stats.points", score=totals.combined_score))
        if totals.stream_seconds:
            embed.add_field(name=t(lang, "stats.stream"), value=format_duration(totals.stream_seconds, lang=lang))

        rank = await self.db.user_rank(guild.id, member.id, since=since, **self._weights)
        if rank is not None:
            embed.add_field(name=t(lang, "stats.rank"), value=t(lang, "stats.place", place=rank[0], total=rank[1]))

        embed.set_footer(text=self._footer(period, lang=lang, with_formula=True))
        return embed

    # --- карточка профиля (раздел 3.5) ---

    async def season_embed(self, guild: discord.Guild, previous: bool = False, *, lang: str = LEGACY) -> discord.Embed:
        today = local_date(utcnow(), self.config.timezone)
        start, end = season_bounds(today, previous)
        scores = await self.db.season_scores(guild.id, start.isoformat(), min(today + timedelta(days=1), end).isoformat())
        embed = discord.Embed(title=t(lang, "season.title", start=start))
        lines = []
        for place, (user_id, xp) in enumerate(scores, 1):
            level, _, _ = level_progress(xp)
            lines.append(t(lang, "season.row", place=place, user=user_id, xp=xp, level=level))
        embed.description = "\n".join(lines) or t(lang, "season.empty")
        embed.set_footer(text=t(lang, "season.footer"))
        return embed

    async def progress_embed(self, guild: discord.Guild, member: discord.abc.User, *, lang: str = LEGACY) -> discord.Embed:
        today = local_date(utcnow(), self.config.timezone)
        start, _ = season_bounds(today)
        scores = await self.db.season_scores(guild.id, start.isoformat(), (today + timedelta(days=1)).isoformat(), member.id)
        xp = scores[0][1] if scores else 0
        level, earned, needed = level_progress(xp)
        monday = today - timedelta(days=today.weekday())
        series = await self.db.user_daily_series(guild.id, member.id, since=monday.isoformat(), **self._weights)
        week = completed_week(monday + timedelta(days=6), {k: v for k, v in series.items() if k <= today.isoformat()})
        embed = discord.Embed(title=t(lang, "progress.title", start=start))
        embed.description = t(lang, "progress.summary", level=level, xp=xp, next_level=level + 1, remaining=needed - earned)
        goals = ((t(lang, "progress.messages"), week.messages, 50), (t(lang, "progress.minutes"), week.voice // 60, 90),
                 (t(lang, "progress.days"), week.active_days, 3))
        lines = [f"{'✓' if value >= goal else '○'} {label}: **{min(value, goal)}/{goal}**"
                 for label, value, goal in goals]
        embed.add_field(name=t(lang, "progress.goals", start=monday, end=week.end), value="\n".join(lines))
        embed.set_footer(text=t(lang, "progress.footer", tz=self.config.timezone_name))
        return embed

    async def trend_embed(self, guild: discord.Guild, member: discord.abc.User, *, lang: str = LEGACY) -> discord.Embed:
        today = local_date(utcnow(), self.config.timezone)
        series = await self.db.user_daily_series(
            guild.id, member.id, since=(today - timedelta(days=14)).isoformat(), **self._weights
        )
        current = completed_week(today - timedelta(days=1), series)
        previous = completed_week(today - timedelta(days=8), series)
        embed = discord.Embed(title=t(lang, "trend.title", name=member.display_name))
        for key, week in (("trend.current", current), ("trend.previous", previous)):
            embed.add_field(
                name=t(lang, key, start=week.start, end=week.end),
                value=t(lang, "trend.week", messages=week.messages, voice=format_duration(week.voice, lang=lang),
                        days=week.active_days),
            )
        if current.active_days or previous.active_days:
            voice_delta = current.voice - previous.voice
            sign = "+" if voice_delta > 0 else "−" if voice_delta < 0 else ""
            embed.add_field(
                name=t(lang, "trend.change"),
                value=t(lang, "trend.delta", messages=current.messages - previous.messages,
                        voice=sign + format_duration(abs(voice_delta), lang=lang)),
                inline=False,
            )
        else:
            embed.description = t(lang, "trend.empty")
        embed.set_footer(text=t(lang, "trend.footer", tz=self.config.timezone_name))
        return embed

    async def profile_card(
        self, guild: discord.Guild, member: discord.Member | discord.abc.User, *, lang: str = LEGACY
    ) -> discord.File:
        """Собрать карточку-изображение. Рендер уходит в поток — Pillow блокирующий."""
        weights = self._weights
        totals_all = await self.db.user_totals(guild.id, member.id, **weights)
        totals_week = await self.db.user_totals(
            guild.id, member.id, since=self.since("week"), **weights
        )
        totals_month = await self.db.user_totals(
            guild.id, member.id, since=self.since("month"), **weights
        )
        rank = await self.db.user_rank(guild.id, member.id, **weights)

        today = local_date(utcnow(), self.config.timezone)
        first_day = today - timedelta(days=CHART_DAYS - 1)
        points = await self.db.user_daily_series(
            guild.id, member.id, since=first_day.strftime(ISO_DATE), **weights
        )
        series = []
        for offset in range(CHART_DAYS):
            day = first_day + timedelta(days=offset)
            point = points.get(day.strftime(ISO_DATE))
            series.append((str(day.day), point.score if point else 0.0))

        favourite = await self.db.user_favorite_voice_channel(guild.id, member.id)
        favourite_label = None
        if favourite is not None:
            channel = guild.get_channel(favourite[0])
            favourite_label = channel.name if channel is not None else None

        top_game = None
        if self.config.enable_presence_tracking:
            game = await self.db.user_top_game(guild.id, member.id)
            if game is not None:
                top_game = (game.name, game.seconds)

        slot = await self.db.busiest_slot(guild.id, user_id=member.id, **weights)
        peak = None
        if slot is not None:
            weekday, hour = slot
            peak = f"{weekday_name(lang, weekday)}, {format_hour_range(hour)}"

        data = CardData(
            lang=lang,
            display_name=member.display_name,
            guild_name=guild.name,
            avatar_png=await self._avatar_bytes(member),
            rank=rank[0] if rank else None,
            rank_total=rank[1] if rank else None,
            score=totals_all.combined_score if totals_all else 0.0,
            voice_all=totals_all.voice_seconds if totals_all else 0,
            voice_week=totals_week.voice_seconds if totals_week else 0,
            voice_month=totals_month.voice_seconds if totals_month else 0,
            messages_all=totals_all.message_count if totals_all else 0,
            messages_week=totals_week.message_count if totals_week else 0,
            messages_month=totals_month.message_count if totals_month else 0,
            stream_all=totals_all.stream_seconds if totals_all else 0,
            favourite_channel=favourite_label,
            top_game=top_game,
            peak_slot=peak,
            series=series,
            footer=t(lang, "card.footer", tz=self.config.timezone_name),
        )

        png = await asyncio.to_thread(render_card, data)
        return discord.File(BytesIO(png), filename=f"profile-{member.id}.png")

    @staticmethod
    async def _avatar_bytes(member: discord.abc.User) -> bytes | None:
        try:
            asset = member.display_avatar.replace(size=256, format="png")
            return await asset.read()
        except (discord.HTTPException, discord.NotFound, ValueError):
            log.warning("Не удалось скачать аватар %s, будет заглушка", member.id)
            return None

    # --- тепловая карта (раздел 3.2) ---

    async def heatmap_image(
        self, guild: discord.Guild, member: discord.Member | None = None, *, lang: str = LEGACY
    ) -> tuple[discord.File | None, str | None]:
        """Изображение тепловой карты. Второй элемент — текст ошибки, если данных нет."""
        user_id = member.id if member is not None else None
        slots = await self.db.heatmap_grid(guild.id, user_id=user_id, **self._weights)
        if not slots:
            who = t(lang, "heatmap.member", name=member.display_name) if member else t(lang, "heatmap.server")
            return None, t(lang, "heatmap.empty", who=who)

        if member is not None:
            title = t(lang, "heatmap.title", name=member.display_name)
            subtitle = t(lang, "heatmap.personal")
        else:
            title = t(lang, "heatmap.title", name=guild.name)
            subtitle = t(lang, "heatmap.guild")

        data = HeatmapData(
            lang=lang,
            title=title,
            subtitle=subtitle,
            slots=slots,
            footer=t(lang, "heatmap.footer", tz=self.config.timezone_name),
        )
        png = await asyncio.to_thread(render_heatmap, data)
        suffix = member.id if member else guild.id
        return discord.File(BytesIO(png), filename=f"heatmap-{suffix}.png"), None

    # --- игры (раздел 3.3) ---

    async def games_embed(self, guild: discord.Guild, period: str, limit: int = 10, *, lang: str = LEGACY) -> discord.Embed:
        if not self.config.enable_presence_tracking:
            return discord.Embed(
                title=t(lang, "games.disabled"),
                description=(
                    t(lang, "games.enable")
                ),
                colour=discord.Colour.blurple(),
            )

        limit = max(1, min(limit, MAX_LIMIT))
        rows = await self._cached(
            ("games", guild.id, period, limit),
            lambda: self.db.top_games(guild.id, limit=limit, since=self.since(period)),
        )

        embed = discord.Embed(
            title=t(lang, "games.top", count=len(rows) or limit), colour=discord.Colour.blurple()
        )
        if not rows:
            embed.description = t(lang, "stats.empty")
            embed.set_footer(text=self._footer(period, lang=lang, with_formula=False))
            return embed

        lines = []
        for index, row in enumerate(rows, start=1):
            prefix = MEDALS[index - 1] if index <= len(MEDALS) else f"`{index:>2}.`"
            name = discord.utils.escape_markdown(game_label(row.name))
            lines.append(
                t(lang, "games.row", prefix=prefix, name=name, time=format_duration(row.seconds, lang=lang), players=row.players)
            )
        embed.description = "\n".join(lines)
        embed.set_footer(text=self._footer(period, lang=lang, with_formula=False) + " · " + t(lang, "games.caveat"))
        return embed

    # --- сводка по серверу ---

    async def server_embed(self, guild: discord.Guild, period: str, *, lang: str = LEGACY) -> discord.Embed:
        since = self.since(period)
        totals: GuildTotals = await self._cached(
            ("server", guild.id, period), lambda: self.db.guild_totals(guild.id, since=since)
        )

        embed = discord.Embed(
            title=t(lang, "server.title", name=guild.name), colour=discord.Colour.blurple()
        )
        if guild.icon is not None:
            embed.set_thumbnail(url=guild.icon.url)

        if totals.active_users == 0:
            embed.description = t(lang, "stats.empty")
            embed.set_footer(text=self._footer(period, lang=lang, with_formula=False))
            return embed

        embed.add_field(name=t(lang, "server.voice"), value=format_duration(totals.voice_seconds, lang=lang))
        embed.add_field(name=t(lang, "stats.messages"), value=str(totals.message_count))
        embed.add_field(name=t(lang, "server.active"), value=str(totals.active_users))
        if totals.stream_seconds:
            embed.add_field(name=t(lang, "server.stream"), value=format_duration(totals.stream_seconds, lang=lang))

        voice_channels = await self.db.top_voice_channels(guild.id, since=since)
        if voice_channels:
            embed.add_field(
                name=t(lang, "server.channels"),
                value="\n".join(
                    f"{self._channel_label(guild, cid, lang=lang)} — {format_duration(seconds, lang=lang)}"
                    for cid, seconds in voice_channels
                ),
                inline=False,
            )

        text_channels = await self.db.top_text_channels(guild.id, since=since)
        if text_channels:
            embed.add_field(
                name=t(lang, "server.text"),
                value="\n".join(
                    t(lang, "server.row", channel=self._channel_label(guild, cid, lang=lang), count=count)
                    for cid, count in text_channels
                ),
                inline=False,
            )

        weekday = await self.db.busiest_weekday(guild.id, since=since, **self._weights)
        hour = await self.db.busiest_hour(guild.id, **self._weights)
        rhythm = []
        if weekday is not None:
            rhythm.append(t(lang, "server.day", day=weekday_name(lang, weekday)))
        if hour is not None:
            # Тепловая карта не хранит даты, поэтому час всегда за всё время.
            rhythm.append(t(lang, "server.hour", hour=format_hour_range(hour)))
        if rhythm:
            embed.add_field(name=t(lang, "server.peak"), value="\n".join(rhythm), inline=False)

        embed.set_footer(text=self._footer(period, lang=lang, with_formula=False))
        return embed
