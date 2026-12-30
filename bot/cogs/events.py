"""Подбор времени и голосование по исторической активности сервера."""

from datetime import timedelta

import discord
from discord import app_commands

from .localized import LocalizedCog
from ..i18n import interaction_lang, t, weekday_name
from ..event_times import event_slots


class EventPlanner(LocalizedCog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="event-times", description="Find the best time for an event using server activity")
    @app_commands.describe(hours="Duration in hours", vote="Post a 24-hour poll (requires Manage Server)")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 10.0, key=lambda i: (i.guild_id, i.user.id))
    async def event_times(self, interaction: discord.Interaction,
                          hours: app_commands.Range[int, 1, 3] = 1, vote: bool = False):
        lang = interaction_lang(interaction)
        if vote and not interaction.permissions.manage_guild:
            await interaction.response.send_message(t(lang, "event.denied"), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        cfg = self.bot.config
        grid = await self.bot.db.heatmap_grid(interaction.guild_id, voice_weight=cfg.combined_voice_weight,
                                              message_weight=cfg.combined_message_weight)
        choices = []
        for day, hour in event_slots(grid, hours):
            end = hour + hours
            suffix = t(lang, "event.tomorrow") if end >= 24 else ""
            choices.append(f"{weekday_name(lang, day)} {hour:02}:00–{end % 24:02}:00{suffix}")
        if not choices:
            await interaction.followup.send(t(lang, "event.empty"))
            return
        summary = t(lang, "event.history", tz=cfg.timezone_name) + "\n".join(choices)
        if not vote or len(choices) < 2:
            if vote:
                summary += t(lang, "event.minimum")
            await interaction.followup.send(summary)
            return
        poll = discord.Poll(question=t(lang, "event.question", tz=cfg.timezone_name),
                            duration=timedelta(days=1), multiple=True)
        for choice in choices:
            poll.add_answer(text=choice)
        try:
            message = await interaction.channel.send(poll=poll)
        except discord.HTTPException:
            await interaction.followup.send(summary + t(lang, "event.rejected"))
            return
        await interaction.followup.send(t(lang, "event.posted", url=message.jump_url))

    async def cog_app_command_error(self, interaction, error):
        lang = interaction_lang(interaction)
        if isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(t(lang, "event.cooldown", seconds=error.retry_after), ephemeral=True)
            return
        await super().cog_app_command_error(interaction, error)
