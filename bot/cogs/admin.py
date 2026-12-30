"""Приватность и администрирование (раздел 6 брифа, этап v5).

`/optout` и `/optin` доступны всем — это управление собственными данными.
Группа `/admin` требует права «Управлять сервером»: Discord прячет такие
команды от остальных сам, но проверка продублирована на стороне бота, потому
что права на команду можно переопределить в настройках сервера.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import zipfile
from contextlib import AsyncExitStack

import discord
from discord import app_commands
from discord.ext import commands

from .localized import LocalizedCog
from ..i18n import interaction_lang, t
from ..db import EXPORTABLE_TABLES
from ..timeutil import utcnow
from ..settings import EXCLUDED_CHANNELS, SERVER_LANGUAGE, SUMMARY_CHANNEL, SUMMARY_MONTHLY, SUMMARY_WEEKLY

log = logging.getLogger(__name__)

# Discord отклоняет вложения больше лимита сервера; берём консервативный порог.
MAX_UPLOAD_BYTES = 7 * 1024 * 1024


class ExportTooLarge(Exception):
    """Выгрузка переросла лимит вложений — дальше собирать нечего.

    Бросается во время сборки, а не после: раньше файл собирался целиком, и
    только потом проверялся размер, так что на большой истории впустую
    тратились и десятки секунд, и сотни мегабайт памяти.
    """

    def __init__(self, rows: int) -> None:
        super().__init__(f"выгрузка превысила лимит после {rows} строк")
        self.rows = rows


class _ZipExport:
    """Пишет CSV прямо в архив, не собирая таблицы в памяти.

    Методы синхронные и вызываются через asyncio.to_thread: сжатие — это
    секунды процессорного времени, и в цикле событий им делать нечего, иначе
    бот на это время перестаёт отвечать Discord и рискует потерять соединение.
    """

    filename_suffix = "zip"

    def __init__(self) -> None:
        self._buffer = io.BytesIO()
        self._archive = zipfile.ZipFile(self._buffer, "w", zipfile.ZIP_DEFLATED)
        self._entry: object | None = None
        self._table: str | None = None

    def add(self, table: str, headers: list[str], rows: list[tuple]) -> int:
        """Дописать порцию строк. Возвращает текущий размер выгрузки."""
        if table != self._table:
            self._close_entry()
            self._table = table
            self._entry = self._archive.open(f"{table}.csv", "w")
            # BOM, иначе Excel открывает кириллицу как мусор.
            self._write("﻿")
            self._write(_to_csv([headers]))
        if rows:
            self._write(_to_csv(rows))
        return self._buffer.tell()

    def finish(self) -> bytes:
        self._close_entry()
        self._archive.close()
        return self._buffer.getvalue()

    def _close_entry(self) -> None:
        if self._entry is not None:
            self._entry.close()
            self._entry = None

    def _write(self, text: str) -> None:
        self._entry.write(text.encode("utf-8"))


class _JsonExport:
    """Тот же поток, но в JSON: по записи на строку.

    Раньше структура собиралась целиком и сериализовалась с indent=2. Отступы
    на миллионе записей — это лишние мегабайты, а собрать словарь целиком
    можно только удержав в памяти всю выгрузку.
    """

    filename_suffix = "json"

    def __init__(self) -> None:
        self._buffer = io.BytesIO()
        self._table: str | None = None
        self._first_row = True
        self._buffer.write(b"{")

    def add(self, table: str, headers: list[str], rows: list[tuple]) -> int:
        if table != self._table:
            if self._table is not None:
                self._buffer.write(b"\n  ],")
            self._table = table
            self._first_row = True
            self._buffer.write(f'\n  "{table}": ['.encode("utf-8"))
        for row in rows:
            record = json.dumps(dict(zip(headers, row)), ensure_ascii=False)
            separator = "\n    " if self._first_row else ",\n    "
            self._buffer.write((separator + record).encode("utf-8"))
            self._first_row = False
        return self._buffer.tell()

    def finish(self) -> bytes:
        if self._table is not None:
            self._buffer.write(b"\n  ]")
        self._buffer.write(b"\n}\n")
        return self._buffer.getvalue()


# Ячейка, начинающаяся с одного из этих символов, исполняется Excel и
# LibreOffice как формула, а не читается как текст (CWE-1236). Название игры
# приходит из Rich Presence, то есть его задаёт произвольное стороннее
# приложение, и попадает в выгрузку как есть. Кавычки CSV тут не помогают:
# ="..." внутри кавычек Excel всё равно разбирает как формулу.
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: object) -> object:
    """Обезвредить ячейку, которую Excel принял бы за формулу.

    Одинарная кавычка в начале — принятый способ сказать Excel «это текст».
    Обычные значения не трогаются.
    """
    if isinstance(value, str) and value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


def _to_csv(rows) -> str:
    text = io.StringIO()
    csv.writer(text, lineterminator="\n").writerows(
        [_csv_safe(value) for value in row] for row in rows
    )
    return text.getvalue()


class Admin(LocalizedCog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db
        self.settings = bot.settings
        self.stats = bot.stats
        self._privacy_lock = asyncio.Lock()

    # --- приватность, доступно всем ---

    @app_commands.command(name="privacy", description="Check how your activity is tracked on this server")
    @app_commands.guild_only()
    async def privacy(self, interaction: discord.Interaction) -> None:
        lang = interaction_lang(interaction)
        if self.settings.is_opted_out(interaction.guild_id, interaction.user.id):
            status = t(lang, "privacy.off")
        else:
            metrics = [t(lang, "privacy.voice"), t(lang, "privacy.messages")]
            if self.bot.config.track_char_count:
                metrics.append(t(lang, "privacy.characters"))
            if self.bot.config.enable_presence_tracking:
                metrics.append(t(lang, "privacy.presence"))
            status = t(lang, "privacy.info", metrics=", ".join(metrics))
        status += "\n" + t(lang, "privacy.events")
        await interaction.response.send_message(status, ephemeral=True)

    @app_commands.command(
        name="optout", description="Stop tracking and delete your activity history"
    )
    @app_commands.guild_only()
    async def optout(self, interaction: discord.Interaction) -> None:
        lang = interaction_lang(interaction)
        guild_id = interaction.guild.id
        user_id = interaction.user.id

        await interaction.response.defer(ephemeral=True)
        async with self._privacy_lock:
            removed = await self._clear_activity(guild_id, user_id, stop=True)

        await interaction.followup.send(
            t(lang, "privacy.deleted", removed=removed)
            + t(lang, "privacy.events"),
            ephemeral=True,
        )

    @app_commands.command(name="optin", description="Resume activity tracking")
    @app_commands.guild_only()
    async def optin(self, interaction: discord.Interaction) -> None:
        lang = interaction_lang(interaction)
        guild_id = interaction.guild.id
        await interaction.response.defer(ephemeral=True)
        async with self._privacy_lock:
            if not self.settings.is_opted_out(guild_id, interaction.user.id):
                await interaction.followup.send(t(lang, "privacy.already"), ephemeral=True)
                return
            await self.settings.set_optout(guild_id, interaction.user.id, False)
            # Участник мог всё это время оставаться в канале или игре.
            member = interaction.guild.get_member(interaction.user.id) or interaction.user
            voice = self.bot.get_cog("VoiceTracker")
            if voice is not None:
                await voice.apply_state(member, member.voice)
            presence = self.bot.get_cog("PresenceTracker")
            if presence is not None:
                await presence.apply_activity(member)
        await interaction.followup.send(t(lang, "privacy.resumed"), ephemeral=True)

    async def _resync_voice(self, guild: discord.Guild) -> None:
        """Привести открытые голосовые сессии в соответствие с исключениями."""
        voice = self.bot.get_cog("VoiceTracker")
        if voice is not None:
            await voice.resync_guild(guild)

    async def _clear_activity(self, guild_id, user_id, *, stop=False):
        # Один порядок блокировок для /optout и обеих разновидностей сброса.
        # Меняем состояние трекеров только после успешного коммита SQLite.
        async with AsyncExitStack() as stack:
            text = self.bot.get_cog("TextTracker")
            if text is not None:
                await stack.enter_async_context(text.reset_scope(guild_id, user_id))
            restart_at = None if stop else utcnow()
            for name in ("VoiceTracker", "PresenceTracker"):
                tracker = self.bot.get_cog(name)
                if tracker is not None:
                    await stack.enter_async_context(tracker.reset_scope(guild_id, user_id, restart_at))
            if stop:
                removed = await self.settings.opt_out_and_purge(guild_id, user_id)
            else:
                removed = await self.db.clear_activity(guild_id, user_id, restart_at=restart_at)
            self.stats.invalidate(guild_id)
            return removed

    # --- админ-группа ---

    admin = app_commands.Group(
        name="admin",
        description="Manage activity tracking",
        default_permissions=discord.Permissions(manage_guild=True),
        guild_only=True,
    )

    @admin.command(name="exclude-channel", description="Exclude a channel from tracking")
    @app_commands.describe(channel="Channel to exclude")
    async def exclude_channel(
        self,
        interaction: discord.Interaction,
        channel: discord.VoiceChannel | discord.TextChannel | discord.StageChannel,
    ) -> None:
        lang = interaction_lang(interaction)
        if not await self._ensure_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        added = await self.settings.exclude_channel(interaction.guild.id, channel.id)
        if added:
            # Тот, кто уже сидит в канале, иначе продолжит копить время:
            # фоновое начисление канал у открытых сессий не перепроверяет.
            await self._resync_voice(interaction.guild)
            await interaction.followup.send(
                t(lang, "admin.exclude", channel=channel.mention),
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                t(lang, "admin.excluded", channel=channel.mention), ephemeral=True
            )

    @admin.command(name="include-channel", description="Resume tracking a channel")
    @app_commands.describe(channel="Channel to include again")
    async def include_channel(
        self,
        interaction: discord.Interaction,
        channel: discord.VoiceChannel | discord.TextChannel | discord.StageChannel,
    ) -> None:
        lang = interaction_lang(interaction)
        if not await self._ensure_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        removed = await self.settings.include_channel(interaction.guild.id, channel.id)
        if removed:
            # Симметрично: тем, кто уже в канале, учёт должен начаться сразу,
            # а не со следующего их захода.
            await self._resync_voice(interaction.guild)
        guild = interaction.guild
        fixed = channel.id in self.bot.config.excluded_channel_ids or (
            self.bot.config.exclude_afk_channel and guild.afk_channel is not None
            and channel.id == guild.afk_channel.id
        )
        if fixed:
            await interaction.followup.send(t(lang, "admin.fixed", channel=channel.mention), ephemeral=True)
            return
        message = (
            t(lang, "admin.include", channel=channel.mention)
            if removed
            else t(lang, "admin.included", channel=channel.mention)
        )
        await interaction.followup.send(message, ephemeral=True)

    @admin.command(name="exclusions", description="List excluded channels")
    async def exclusions(self, interaction: discord.Interaction) -> None:
        lang = interaction_lang(interaction)
        if not await self._ensure_admin(interaction):
            return
        guild = interaction.guild
        settings = await self.settings.get(guild.id)
        ids = settings.get(EXCLUDED_CHANNELS, [])

        lines = []
        if guild.afk_channel is not None and self.bot.config.exclude_afk_channel:
            lines.append(t(lang, "admin.afk", channel=guild.afk_channel.mention))
        for channel_id in self.bot.config.excluded_channel_ids:
            lines.append(t(lang, "admin.env", channel=channel_id))
        for channel_id in ids:
            lines.append(t(lang, "admin.manual", channel=channel_id))

        body = "\n".join(lines) or t(lang, "admin.empty")
        if len(body.encode("utf-16-le")) // 2 > 2000:
            await interaction.response.send_message(
                t(lang, "admin.file"), ephemeral=True,
                file=discord.File(io.BytesIO(body.encode()), filename="exclusions.txt"),
            )
            return
        await interaction.response.send_message(body, ephemeral=True)

    @admin.command(name="reset-stats", description="Reset activity for the server or one member")
    @app_commands.describe(
        user="Member to reset (omit to reset the entire server)",
        confirm="Confirm this irreversible action",
    )
    async def reset_stats(
        self,
        interaction: discord.Interaction,
        confirm: bool,
        user: discord.Member | None = None,
    ) -> None:
        lang = interaction_lang(interaction)
        if not await self._ensure_admin(interaction):
            return
        if not confirm:
            await interaction.response.send_message(
                t(lang, "admin.confirm"), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        target = user.display_name if user is not None else t(lang, "admin.server")
        async with self._privacy_lock:
            removed = await self._clear_activity(interaction.guild.id, user.id if user is not None else None)

        await interaction.followup.send(
            t(lang, "admin.reset", target=target, removed=removed), ephemeral=True
        )

    @admin.command(name="export", description="Export server activity to a file")
    @app_commands.describe(fmt="Export format")
    @app_commands.choices(
        fmt=[
            app_commands.Choice(name="CSV (one file per table in a ZIP archive)", value="csv"),
            app_commands.Choice(name="JSON (single file)", value="json"),
        ]
    )
    async def export(
        self, interaction: discord.Interaction, fmt: app_commands.Choice[str] | None = None
    ) -> None:
        lang = interaction_lang(interaction)
        if not await self._ensure_admin(interaction):
            return

        await interaction.response.defer(ephemeral=True)
        chosen = fmt.value if fmt else "csv"
        guild = interaction.guild

        try:
            blob, total = await self._collect_export(guild.id, chosen)
        except ExportTooLarge as overflow:
            await interaction.followup.send(
                t(lang, "admin.overflow", rows=overflow.rows),
                ephemeral=True,
            )
            return

        writer = _JsonExport if chosen == "json" else _ZipExport
        filename = f"activity-{guild.id}.{writer.filename_suffix}"
        await interaction.followup.send(
            t(lang, "admin.export", total=total),
            file=discord.File(io.BytesIO(blob), filename=filename),
            ephemeral=True,
        )

    async def _collect_export(self, guild_id: int, fmt: str) -> tuple[bytes, int]:
        """Собрать выгрузку, читая таблицы кусками и сжимая их в отдельном потоке.

        Целиком в память не читается ничего: и выборка, и сжатие идут порциями,
        а как только собранное перерастает лимит вложений — сборка бросается,
        не дожидаясь конца.
        """
        export = _JsonExport() if fmt == "json" else _ZipExport()
        total = 0
        for table in EXPORTABLE_TABLES:
            async for headers, rows in self.db.stream_export_rows(guild_id, table):
                size = await asyncio.to_thread(export.add, table, headers, rows)
                total += len(rows)
                if size > MAX_UPLOAD_BYTES:
                    raise ExportTooLarge(total)
        blob = await asyncio.to_thread(export.finish)
        if len(blob) > MAX_UPLOAD_BYTES:
            raise ExportTooLarge(total)
        return blob, total

    @admin.command(name="language", description="Set the language for text commands and automatic summaries")
    @app_commands.describe(language="Server language")
    @app_commands.choices(language=[
        app_commands.Choice(name="Russian", value="ru"),
        app_commands.Choice(name="English", value="en"),
    ])
    async def language(self, interaction: discord.Interaction, language: app_commands.Choice[str]) -> None:
        if not await self._ensure_admin(interaction):
            return
        lang = interaction_lang(interaction)
        await self.settings.update(interaction.guild.id, {SERVER_LANGUAGE: language.value})
        await interaction.response.send_message(
            t(lang, "admin.language", language=t(lang, "language." + language.value)), ephemeral=True
        )

    @admin.command(name="summary-channel", description="Configure automatic summaries")
    @app_commands.describe(
        channel="Destination channel (omit to disable summaries)",
        weekly="Send weekly summaries",
        monthly="Send monthly summaries",
    )
    async def summary_channel(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        weekly: bool = True,
        monthly: bool = True,
    ) -> None:
        lang = interaction_lang(interaction)
        if not await self._ensure_admin(interaction):
            return

        if channel is None or not (weekly or monthly):
            await self.settings.update(interaction.guild.id, {SUMMARY_CHANNEL: None})
            key = "admin.disabled" if channel is None else "admin.schedule_off"
            await interaction.response.send_message(t(lang, key), ephemeral=True)
            return

        permissions = channel.permissions_for(interaction.guild.me)
        if not (permissions.send_messages and permissions.embed_links):
            await interaction.response.send_message(
                t(lang, "admin.permissions", channel=channel.mention),
                ephemeral=True,
            )
            return

        await self.settings.update(
            interaction.guild.id,
            {SUMMARY_CHANNEL: channel.id, SUMMARY_WEEKLY: weekly, SUMMARY_MONTHLY: monthly},
        )
        kinds = [k for k, on in ((t(lang, "admin.weekly"), weekly), (t(lang, "admin.monthly"), monthly)) if on]
        await interaction.response.send_message(
            t(lang, "admin.destination", channel=channel.mention, kinds=", ".join(kinds)),
            ephemeral=True,
        )

    # --- общее ---

    async def _ensure_admin(self, interaction: discord.Interaction) -> bool:
        """Права на слэш-команды можно переопределить в настройках сервера,
        поэтому проверяем сами, а не только через default_permissions."""
        lang = interaction_lang(interaction)
        permissions = interaction.user.guild_permissions
        if permissions.manage_guild or permissions.administrator:
            return True
        await interaction.response.send_message(
            t(lang, "admin.denied"),
            ephemeral=True,
        )
        return False
