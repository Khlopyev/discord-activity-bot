"""Подбор времени и голосование по исторической активности сервера."""

from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from ..event_times import event_slots
from ..timeutil import WEEKDAY_NAMES_SQLITE


class EventPlanner(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="event-times", description="Подобрать время для ивента по активности сервера")
    @app_commands.describe(hours="Длительность в часах", vote="Опубликовать голосование на сутки (Управлять сервером)")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 10.0, key=lambda i: (i.guild_id, i.user.id))
    async def event_times(self, interaction: discord.Interaction,
                          hours: app_commands.Range[int, 1, 3] = 1, vote: bool = False):
        if vote and not interaction.permissions.manage_guild:
            await interaction.response.send_message("Для публикации нужно право «Управлять сервером».", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        cfg = self.bot.config
        grid = await self.bot.db.heatmap_grid(interaction.guild_id, voice_weight=cfg.combined_voice_weight,
                                              message_weight=cfg.combined_message_weight)
        choices = []
        for day, hour in event_slots(grid, hours):
            end = hour + hours
            suffix = " (+1 день)" if end >= 24 else ""
            choices.append(f"{WEEKDAY_NAMES_SQLITE[day]} {hour:02}:00–{end % 24:02}:00{suffix}")
        if not choices:
            await interaction.followup.send("Для такой длительности пока мало истории. Попробуйте интервал короче.")
            return
        summary = f"По активности сервера за всё время · {cfg.timezone_name}\n" + "\n".join(choices)
        if not vote or len(choices) < 2:
            if vote:
                summary += "\nДля опроса нужны хотя бы два варианта."
            await interaction.followup.send(summary)
            return
        poll = discord.Poll(question=f"Когда удобнее провести ивент? ({cfg.timezone_name})",
                            duration=timedelta(days=1), multiple=True)
        for choice in choices:
            poll.add_answer(text=choice)
        try:
            message = await interaction.channel.send(poll=poll)
        except discord.HTTPException:
            await interaction.followup.send(summary + "\nDiscord отклонил публикацию опроса. Проверьте права бота в канале.")
            return
        await interaction.followup.send(f"Голосование открыто на сутки: {message.jump_url}")

    async def cog_app_command_error(self, interaction, error):
        if isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(f"Повторите через {error.retry_after:.0f} с.", ephemeral=True)
            return
        raise error
