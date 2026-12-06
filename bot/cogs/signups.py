"""Публичные приглашения, личные ответы и постоянные кнопки записи."""

from io import BytesIO

import discord
from discord import app_commands
from discord.ext import commands


class SignupButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"signup:(?P<action>join|leave|status|checkin):(?P<event>[0-9]{1,18})"):
    LABELS = {"join": "Записаться", "checkin": "Я на месте", "status": "Моё место", "leave": "Выйти"}

    def __init__(self, event: int, action: str):
        self.event = event
        self.action = action
        super().__init__(discord.ui.Button(
            label=self.LABELS[action], custom_id=f"signup:{action}:{event}",
            style=discord.ButtonStyle.success if action == "join" else discord.ButtonStyle.secondary,
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["event"]), match["action"])

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            state = await interaction.client.db.signups.update(
                interaction.guild_id, interaction.channel_id, self.event, interaction.user.id, self.action
            )
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        body = "Запись закрыта." if state.closed else state.position()
        if not state.closed:
            body += (f"\nВ составе: {min(state.total, state.capacity)}/{state.capacity}"
                     f" · в резерве: {max(0, state.total - state.capacity)}")
        await interaction.followup.send(body, ephemeral=True)


def invitation(state):
    embed = discord.Embed(title=state.title,
                          description=(f"Мест: **{state.capacity}**. Когда состав заполнится, "
                                       "следующие участники попадут в очередь."))
    embed.set_footer(text=f"Ивент #{state.event_id} · кнопка «Моё место» показывает текущее состояние")
    view = discord.ui.View(timeout=None)
    for action in SignupButton.LABELS:
        view.add_item(SignupButton(state.event_id, action))
    return {"embed": embed, "view": view}


class SignupCommands(commands.Cog):
    signup = app_commands.Group(name="signup", description="Запись на ивенты в этом канале", guild_only=True)

    def __init__(self, bot):
        self.store = bot.db.signups

    @signup.command(name="create", description="Открыть запись и опубликовать приглашение")
    @app_commands.describe(title="Название ивента", places="Количество мест в основе")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def create(self, interaction: discord.Interaction, title: str, places: app_commands.Range[int, 1, 100]):
        await interaction.response.defer(ephemeral=True)
        state = await self.store.create(interaction.guild_id, interaction.channel_id, interaction.id, title, places)
        await self._publish(interaction, state)

    async def _publish(self, interaction, state):
        if state.closed:
            await interaction.followup.send("Запись уже закрыта.", ephemeral=True)
            return
        try:
            message = await interaction.channel.send(**invitation(state))
        except discord.HTTPException:
            await interaction.followup.send(
                f"Ивент #{state.event_id} сохранён. Проверьте права бота и повторите /signup publish.", ephemeral=True)
            return
        await interaction.followup.send(f"Приглашение опубликовано: {message.jump_url}", ephemeral=True)

    @signup.command(name="publish", description="Повторно опубликовать кнопки того же ивента")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def publish(self, interaction: discord.Interaction, event: int):
        await interaction.response.defer(ephemeral=True)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "status")
        await self._publish(interaction, state)

    @signup.command(name="list", description="Открытые записи этого канала")
    async def listing(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        rows = await self.store.listing(interaction.guild_id, interaction.channel_id)
        text = "\n".join(f"#{row[0]} · {row[1]} · мест: {row[2]}" for row in rows)
        await interaction.followup.send(embed=discord.Embed(title="Открытая запись", description=text or "Пока пусто."),
                                        ephemeral=True)

    @signup.command(name="roster", description="Посмотреть состав и порядок резерва")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def roster(self, interaction: discord.Interaction, event: int):
        await interaction.response.defer(ephemeral=True)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "roster")
        ready = set(state.ready_users)
        lines = []
        for i, uid in enumerate(state.users, 1):
            if i > state.capacity:
                lines.append(f"Резерв {i-state.capacity}. <@{uid}>")
            else:
                status = "на месте" if uid in ready else "ожидаем"
                lines.append(f"{i}. <@{uid}> · {status}")
        body = "\n".join(lines) or ("Запись закрыта, состав удалён." if state.closed else "Пока никто не записался.")
        if len(body) > 3500:
            await interaction.followup.send(file=discord.File(BytesIO(body.encode()), filename="roster.txt"), ephemeral=True)
        else:
            await interaction.followup.send(embed=discord.Embed(title=state.title, description=body), ephemeral=True)

    @signup.command(name="teams", description="Разделить состав ивента на команды")
    @app_commands.describe(event="Номер ивента", count="Количество команд",
                           ready_only="Только подтвердившие присутствие. Выключите для всей основы.")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def teams(self, interaction: discord.Interaction, event: int,
                    count: app_commands.Range[int, 2, 20], ready_only: bool = True):
        await interaction.response.defer(ephemeral=True)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "roster")
        groups = state.teams(count, ready_only)
        lines = [f"**Команда {i}** · " + ", ".join(f"<@{uid}>" for uid in group)
                 for i, group in enumerate(groups, 1)]
        embed = discord.Embed(title=state.title, description="\n".join(lines))
        embed.set_footer(text="Только отметившиеся" if ready_only else "Весь основной состав")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @signup.command(name="close", description="Закрыть ивент и удалить список участников")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def close_signup(self, interaction: discord.Interaction, event: int, confirm: bool):
        if not confirm:
            await interaction.response.send_message("Для закрытия и удаления состава подтвердите действие.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "close")
        await interaction.followup.send("Запись закрыта, список участников удалён.", ephemeral=True)

    async def cog_app_command_error(self, interaction, error):
        if isinstance(error, app_commands.MissingPermissions):
            message = "Для этого действия нужно право «Управлять сервером»."
        elif isinstance(getattr(error, "original", None), ValueError):
            message = str(error.original)
        else:
            raise error
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
