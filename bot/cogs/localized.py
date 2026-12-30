"""Общий ответ на ошибки команд. Подробности неожиданных ошибок остаются в логах."""

import logging

from discord.ext import commands

from ..i18n import UserError, interaction_lang, t

log = logging.getLogger(__name__)


class LocalizedCog(commands.Cog):
    error_key = "command.failed"

    async def cog_app_command_error(self, interaction, error):
        lang = interaction_lang(interaction)
        cause = getattr(error, "original", error)
        if isinstance(cause, UserError):
            message = cause.text(lang)
        else:
            log.error("Ошибка слэш-команды", exc_info=error)
            message = t(lang, self.error_key)
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
