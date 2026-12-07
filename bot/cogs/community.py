"""Пятьдесят инструментов в четырёх разделах меню Discord."""

from datetime import timedelta
from io import BytesIO

import discord
from discord import app_commands
from discord.ext import commands

from ..community import board, insights, schedule, tournaments
from ..timeutil import local_date, utcnow


def choices(options):
    return [app_commands.Choice(name=label, value=key) for key, label in options.items()]


async def result(interaction, title, body):
    if len(body.encode("utf-16-le")) // 2 > 3500:
        attachment = discord.File(BytesIO(body.encode("utf-8")), filename="result.txt")
        await interaction.followup.send(title, file=attachment, ephemeral=True)
    else:
        await interaction.followup.send(embed=discord.Embed(title=title, description=body), ephemeral=True)


class Community(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="insight", description="Личный отчёт за последние 28 завершённых суток")
    @app_commands.choices(report=choices(insights.OPTIONS))
    @app_commands.guild_only()
    async def insight(self, interaction: discord.Interaction, report: app_commands.Choice[str]):
        await interaction.response.defer(ephemeral=True)
        guild, user = interaction.guild_id, interaction.user.id
        if self.bot.settings.is_opted_out(guild,user):
            await interaction.followup.send("Сбор отключён. Возобновить можно через /optin.", ephemeral=True)
            return
        cfg = self.bot.config
        today = local_date(utcnow(),cfg.timezone)
        series = await self.bot.db.user_daily_series(guild,user,since=(today-timedelta(days=28)).isoformat(),
                                                    voice_weight=cfg.combined_voice_weight,
                                                    message_weight=cfg.combined_message_weight)
        await result(interaction,report.name,insights.insight(report.value,today,series))

    @app_commands.command(name="draw", description="Команды, турнирные сетки и распределение участников")
    @app_commands.choices(mode=choices(tournaments.OPTIONS))
    @app_commands.describe(names="2–16 имён через запятую. Для посева перечислите по силе.",
                           size="Количество команд, капитанов, этапов или мест в основе")
    @app_commands.guild_only()
    async def draw(self, interaction: discord.Interaction, mode: app_commands.Choice[str], names: str,
                   size: app_commands.Range[int,1,16] = 2):
        await interaction.response.defer(ephemeral=True)
        try:
            body = tournaments.tournament(mode.value,names,size)
        except ValueError as exc:
            body = str(exc)
        await result(interaction,mode.name,body)

    @app_commands.command(name="timetable", description="Рассчитать расписание ивента в локальном времени участников")
    @app_commands.choices(mode=choices(schedule.OPTIONS))
    @app_commands.describe(start="Дата и время в зоне бота, например 2027-01-30 19:00",
                           minutes="Длительность, для раундов — каждого раунда", parts="Количество частей или встреч",
                           pause="Перерыв между раундами в минутах")
    @app_commands.guild_only()
    async def timetable(self, interaction: discord.Interaction, mode: app_commands.Choice[str], start: str,
                        minutes: app_commands.Range[int,1,1440] = 60, parts: app_commands.Range[int,1,16] = 4,
                        pause: app_commands.Range[int,0,120] = 5):
        await interaction.response.defer(ephemeral=True)
        try:
            body = schedule.timetable(mode.value,start,self.bot.config.timezone,minutes,parts,pause)
        except ValueError as exc:
            body = str(exc)
        await result(interaction,mode.name,body)

    @app_commands.command(name="board", description="Общая доска сервера, изменять могут управляющие сервером")
    @app_commands.choices(action=choices(board.OPTIONS))
    @app_commands.describe(task="Номер задачи", value="Описание или точный фрагмент для поиска",
                           priority="1 — высокий, 2 — обычный, 3 — низкий")
    @app_commands.guild_only()
    async def board_command(self, interaction: discord.Interaction, action: app_commands.Choice[str],
                            task: int = 0, value: str = "", priority: app_commands.Range[int,1,3] = 2):
        await interaction.response.defer(ephemeral=True)
        if action.value not in board.READ and not interaction.permissions.manage_guild:
            await interaction.followup.send("Для изменения доски нужно право «Управлять сервером».", ephemeral=True)
            return
        try:
            rows = await self.bot.db.community_board(action.value,interaction.guild_id,task,value,priority,interaction.id)
        except ValueError as exc:
            await interaction.followup.send(str(exc),ephemeral=True)
            return
        if action.value == "overview":
            lines = [f"{board.STATUS[r['state']]}: {r['n']}" for r in rows]
        else:
            lines = [f"#{r['id']} · P{r['priority']} · {board.STATUS[r['state']]} · {r['body']}" for r in rows]
        await result(interaction,action.name,"\n".join(lines) or "Подходящих задач нет. Проверьте номер и статус.")
