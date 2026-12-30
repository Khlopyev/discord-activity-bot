"""Пятьдесят инструментов в четырёх разделах меню Discord."""

from datetime import timedelta
from io import BytesIO

import discord
from discord import app_commands

from .localized import LocalizedCog
from ..i18n import UserError, interaction_lang, t
from ..community import board, insights, schedule, tournaments
from ..timeutil import local_date, utcnow


def choices(options):
    items = []
    for value, key in options.items():
        choice = app_commands.Choice(name=t("en", key), value=value)
        choice.name_localizations[discord.Locale.russian] = t("ru", key)
        items.append(choice)
    return items


async def result(interaction, title, body):
    if len(body.encode("utf-16-le")) // 2 > 3500:
        attachment = discord.File(BytesIO(body.encode("utf-8")), filename="result.txt")
        await interaction.followup.send(title, file=attachment, ephemeral=True)
    else:
        await interaction.followup.send(embed=discord.Embed(title=title, description=body), ephemeral=True)


class Community(LocalizedCog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="insight", description="View your activity over the last 28 complete days")
    @app_commands.choices(report=choices(insights.OPTIONS))
    @app_commands.describe(report="Report type")
    @app_commands.guild_only()
    async def insight(self, interaction: discord.Interaction, report: app_commands.Choice[str]):
        lang = interaction_lang(interaction)
        await interaction.response.defer(ephemeral=True)
        guild, user = interaction.guild_id, interaction.user.id
        if self.bot.settings.is_opted_out(guild, user):
            await interaction.followup.send(t(lang, "insight.off"), ephemeral=True)
            return
        cfg = self.bot.config
        today = local_date(utcnow(), cfg.timezone)
        series = await self.bot.db.user_daily_series(
            guild,
            user,
            since=(today - timedelta(days=28)).isoformat(),
            voice_weight=cfg.combined_voice_weight,
            message_weight=cfg.combined_message_weight,
        )
        await result(
            interaction,
            t(lang, insights.OPTIONS[report.value]),
            insights.insight(report.value, today, series, lang=lang),
        )

    @app_commands.command(name="draw", description="Create teams, brackets and player assignments")
    @app_commands.choices(mode=choices(tournaments.OPTIONS))
    @app_commands.describe(mode="Draw type")
    @app_commands.describe(
        names="Enter 2–16 comma-separated names. For seeding, list strongest first.",
        size="Number of teams, captains, stages or starting players",
    )
    @app_commands.guild_only()
    async def draw(
        self,
        interaction: discord.Interaction,
        mode: app_commands.Choice[str],
        names: str,
        size: app_commands.Range[int, 1, 16] = 2,
    ):
        lang = interaction_lang(interaction)
        await interaction.response.defer(ephemeral=True)
        try:
            body = tournaments.tournament(mode.value, names, size, lang=lang)
        except UserError as exc:
            body = exc.text(lang)
        await result(interaction, t(lang, tournaments.OPTIONS[mode.value]), body)

    @app_commands.command(name="timetable", description="Plan an event in each participant’s local time")
    @app_commands.choices(mode=choices(schedule.OPTIONS))
    @app_commands.describe(mode="Schedule type")
    @app_commands.describe(
        start="Date and time in the bot’s time zone, e.g. 2027-01-30 19:00",
        minutes="Duration in minutes (per round for multi-round events)",
        parts="Number of parts or meetings",
        pause="Break between rounds in minutes",
    )
    @app_commands.guild_only()
    async def timetable(
        self,
        interaction: discord.Interaction,
        mode: app_commands.Choice[str],
        start: str,
        minutes: app_commands.Range[int, 1, 1440] = 60,
        parts: app_commands.Range[int, 1, 16] = 4,
        pause: app_commands.Range[int, 0, 120] = 5,
    ):
        lang = interaction_lang(interaction)
        await interaction.response.defer(ephemeral=True)
        try:
            body = schedule.timetable(
                mode.value, start, self.bot.config.timezone, minutes, parts, pause, lang=lang
            )
        except UserError as exc:
            body = exc.text(lang)
        await result(interaction, t(lang, schedule.OPTIONS[mode.value]), body)

    @app_commands.command(
        name="board", description="View the server task board (editing requires Manage Server)"
    )
    @app_commands.choices(action=choices(board.OPTIONS))
    @app_commands.describe(action="Board action")
    @app_commands.describe(
        task="Task number", page="Page number (starts at 1)",
        value="Description or exact text to search for",
        priority="1 = high, 2 = normal, 3 = low",
    )
    @app_commands.guild_only()
    async def board_command(
        self,
        interaction: discord.Interaction,
        action: app_commands.Choice[str],
        task: int = 0,
        value: str = "",
        priority: app_commands.Range[int, 1, 3] = 2,
        page: app_commands.Range[int, 1, 1000000] = 1,
    ):
        lang = interaction_lang(interaction)
        await interaction.response.defer(ephemeral=True)
        if action.value not in board.READ and not interaction.permissions.manage_guild:
            await interaction.followup.send(t(lang, "board.denied"), ephemeral=True)
            return
        try:
            rows = await self.bot.db.community_board(
                action.value, interaction.guild_id, task, value, priority, interaction.id, page=page
            )
        except UserError as exc:
            await interaction.followup.send(exc.text(lang), ephemeral=True)
            return
        more = len(rows) > board.PAGE_SIZE
        rows = rows[:board.PAGE_SIZE]
        if action.value == "overview":
            lines = [f"{t(lang, 'board.state.' + r['state'])}: {r['n']}" for r in rows]
        else:
            lines = [
                f"#{r['id']} · P{r['priority']} · {t(lang, 'board.state.' + r['state'])} · {r['body']}"
                for r in rows
            ]
        title = t(lang, board.OPTIONS[action.value])
        if action.value in board.PAGED and (more or page > 1):
            title += " · " + t(lang, "page.next" if more else "page.last", page=page, next_page=page + 1)
        empty = "board.transition" if action.value not in board.READ else "board.empty"
        await result(interaction, title, "\n".join(lines) or t(lang, "page.empty" if page > 1 else empty))
