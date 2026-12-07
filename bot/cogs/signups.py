"""Карточки ивентов: публичный состав, ответы кнопками и личные подсказки."""

import logging
from io import BytesIO
from pathlib import PurePath

import discord
from discord import app_commands
from discord.ext import commands

from ..community.schedule import parse_moment

log = logging.getLogger(__name__)

# Кнопки новой карточки. «Выйти» осталось только в шаблоне: старые приглашения
# продолжают работать, а новые предлагают ответить «не иду».
CARD_ACTIONS = ("join", "maybe", "no", "checkin", "status")
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
FIELD_LIMIT = 900  # Четыре списка по 900 плюс описание укладываются в 6000 символов embed.
CLEAR = "-"


class SignupButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"signup:(?P<action>join|leave|status|checkin|maybe|no):(?P<event>[0-9]{1,18})"):
    LABELS = {"join": "Иду", "maybe": "Возможно", "no": "Не иду", "checkin": "Я на месте",
              "status": "Моё место", "leave": "Выйти"}
    EMOJI = {"join": "✅", "maybe": "❓", "no": "❌", "checkin": "📍"}

    def __init__(self, event: int, action: str):
        self.event = event
        self.action = action
        style = {"join": discord.ButtonStyle.success,
                 "checkin": discord.ButtonStyle.primary}.get(action, discord.ButtonStyle.secondary)
        super().__init__(discord.ui.Button(
            label=self.LABELS[action], emoji=self.EMOJI.get(action),
            custom_id=f"signup:{action}:{event}", style=style,
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["event"]), match["action"])

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        store = interaction.client.db.signups
        try:
            state = await store.update(
                interaction.guild_id, interaction.channel_id, self.event, interaction.user.id, self.action
            )
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            # Кнопки закрытого ивента на старом сообщении убираем при первом же клике.
            await refresh(store, interaction.guild_id, interaction.channel_id, self.event, interaction.message)
            return
        body = "Запись закрыта." if state.closed else state.position()
        if not state.closed:
            body += (f"\nВ составе: {min(state.total, state.capacity)}/{state.capacity}"
                     f" · в резерве: {max(0, state.total - state.capacity)}")
        await interaction.followup.send(body, ephemeral=True)
        if self.action != "status":
            await refresh(store, interaction.guild_id, interaction.channel_id, self.event, interaction.message)


def mentions(users, ready=(), limit=FIELD_LIMIT):
    """Список упоминаний для поля embed. Упоминание в embed показывает имя и никого не пингует."""
    ready = set(ready)
    lines = [f"<@{uid}>" + (" ✔" if uid in ready else "") for uid in users]
    text = ""
    for shown, line in enumerate(lines):
        tail = f"\n…и ещё {len(lines) - shown}"
        if len(text) + len(line) + 1 + len(tail) > limit:
            return text + tail
        text += ("\n" if text else "") + line
    return text or "—"


def card(state):
    """Embed и кнопки ивента. Закрытый ивент — без кнопок и без состава."""
    title = ("🔒 " if state.closed else "") + state.title
    embed = discord.Embed(title=title[:256], description=state.description, color=discord.Color.gold())
    if state.starts_at:
        when = f"<t:{state.starts_at}:F>"
        if state.duration:
            when += f" — <t:{state.starts_at + state.duration * 60}:t>"
        embed.add_field(name="Время", value=f"{when}\n<t:{state.starts_at}:R>", inline=False)
    if state.location:
        embed.add_field(name="Место", value=state.location, inline=False)
    if state.image:
        embed.set_image(url=f"attachment://{state.image}")
    if state.closed:
        embed.add_field(name="Запись закрыта", value="Состав удалён.", inline=False)
        embed.set_footer(text=f"Ивент #{state.event_id}")
        return {"embed": embed, "view": None}

    main, reserve = state.main, state.reserve
    if state.hidden:
        embed.add_field(name="Состав", inline=False, value=(
            f"✅ Идут: {len(main)}/{state.capacity} · ⏳ резерв: {len(reserve)}\n"
            f"❓ Возможно: {len(state.maybe_users)} · ❌ не идут: {len(state.no_users)}\n"
            "Список видит организатор. Своё место — кнопкой «Моё место»."))
    else:
        embed.add_field(name=f"✅ Идут ({len(main)}/{state.capacity})", value=mentions(main, state.ready_users))
        if reserve:
            embed.add_field(name=f"⏳ Резерв ({len(reserve)})", value=mentions(reserve))
        embed.add_field(name=f"❓ Возможно ({len(state.maybe_users)})", value=mentions(state.maybe_users))
        embed.add_field(name=f"❌ Не идут ({len(state.no_users)})", value=mentions(state.no_users))
    footer = f"Ивент #{state.event_id} · когда основа заполнится, следующие встают в резерв"
    if state.ready_users and not state.hidden:
        footer += " · ✔ на месте"
    embed.set_footer(text=footer)
    view = discord.ui.View(timeout=None)
    for action in CARD_ACTIONS:
        view.add_item(SignupButton(state.event_id, action))
    return {"embed": embed, "view": view}


# Совместимость: так приглашение называлось до карточек.
invitation = card


async def refresh(store, guild, channel, event, message):
    """Перерисовать карточку на сообщении. Ошибки Discord не мешают ответу участнику."""
    if message is None:
        return
    async with store.card_locks[event]:
        try:
            state = await store.update(guild, channel, event, 0, "roster")
        except ValueError:
            return
        try:
            await message.edit(**card(state))
        except discord.HTTPException:
            log.warning("Не удалось обновить карточку ивента #%s", event, exc_info=True)


def ping_for(role):
    if role is None:
        return {}
    if role.is_default():
        return {"content": "@everyone", "allowed_mentions": discord.AllowedMentions(everyone=True)}
    return {"content": role.mention, "allowed_mentions": discord.AllowedMentions(roles=[role])}


def image_name(attachment):
    suffix = PurePath(attachment.filename).suffix.lower()
    if suffix not in IMAGE_TYPES:
        raise ValueError("Картинка должна быть в формате PNG, JPG, GIF или WEBP.")
    return f"event{suffix}"


class SignupCommands(commands.Cog):
    signup = app_commands.Group(name="signup", description="Запись на ивенты в этом канале", guild_only=True)

    def __init__(self, bot):
        self.store = bot.db.signups
        self.zone = bot.config.timezone

    def _moment(self, raw):
        if raw is None:
            return {}
        if raw.strip() == CLEAR:
            return {"starts_at": None}
        return {"starts_at": int(parse_moment(raw, self.zone).timestamp())}

    @signup.command(name="create", description="Открыть запись и опубликовать карточку ивента")
    @app_commands.describe(
        title="Название ивента", places="Количество мест в основе",
        when="Начало: 2027-01-30 19:00 по времени сервера или со смещением",
        duration="Длительность в минутах", description="Описание и правила",
        location="Где проходит: сервер, карта, голосовой канал", image="Картинка для карточки",
        ping="Кого упомянуть при публикации", thread="Создать ветку для обсуждения",
        hidden="Скрыть список участников: в карточке останутся только числа",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    async def create(self, interaction: discord.Interaction, title: str,
                     places: app_commands.Range[int, 1, 100],
                     when: str | None = None,
                     duration: app_commands.Range[int, 1, 1440] | None = None,
                     description: app_commands.Range[str, 1, 1500] | None = None,
                     location: app_commands.Range[str, 1, 200] | None = None,
                     image: discord.Attachment | None = None,
                     ping: discord.Role | None = None,
                     thread: bool = True, hidden: bool = False):
        await interaction.response.defer(ephemeral=True)
        details = {"description": description, "duration": duration, "location": location,
                   "hidden": hidden, **self._moment(when)}
        if image is not None:
            details["image"] = image_name(image)
        state = await self.store.create(interaction.guild_id, interaction.channel_id, interaction.id,
                                        title, places, **details)
        await self._publish(interaction, state, image=image, ping=ping, thread=thread)

    async def _publish(self, interaction, state, *, image=None, ping=None, thread=False):
        if state.closed:
            await interaction.followup.send("Запись уже закрыта.", ephemeral=True)
            return
        message_args = {**card(state), **ping_for(ping)}
        file = await self._image_file(interaction, state, image)
        if file is not None:
            message_args["file"] = file
        try:
            message = await interaction.channel.send(**message_args)
        except discord.HTTPException:
            await interaction.followup.send(
                f"Ивент #{state.event_id} сохранён. Проверьте права бота и повторите /signup publish.", ephemeral=True)
            return
        await self.store.set_message(interaction.guild_id, interaction.channel_id, state.event_id, message.id)
        note = ""
        if thread:
            try:
                await message.create_thread(name=state.title[:100])
            except discord.HTTPException:
                note = "\nВетку создать не удалось: проверьте у бота право «Создавать публичные ветки»."
        await interaction.followup.send(f"Приглашение опубликовано: {message.jump_url}{note}", ephemeral=True)

    async def _image_file(self, interaction, state, image):
        """Картинка для публикации: новая или взятая из прошлой карточки."""
        if not state.image:
            return None
        try:
            if image is not None:
                return await image.to_file(filename=state.image)
            if state.message_id:
                previous = await interaction.channel.fetch_message(state.message_id)
                for attachment in previous.attachments:
                    if attachment.filename == state.image:
                        return await attachment.to_file(filename=state.image)
        except discord.HTTPException:
            log.warning("Не удалось получить картинку ивента #%s", state.event_id, exc_info=True)
        return None

    async def _refresh_card(self, interaction, state):
        if state.message_id is None:
            return
        message = interaction.channel.get_partial_message(state.message_id)
        await refresh(self.store, interaction.guild_id, interaction.channel_id, state.event_id, message)

    @signup.command(name="edit", description="Изменить ивент. «-» очищает поле")
    @app_commands.describe(
        event="Номер ивента", title="Новое название", places="Мест в основе: лишние уйдут в резерв",
        when="Начало: 2027-01-30 19:00 или «-»", duration="Длительность в минутах",
        description="Описание или «-»", location="Место или «-»", hidden="Скрыть список участников",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    async def edit(self, interaction: discord.Interaction, event: int,
                   title: str | None = None,
                   places: app_commands.Range[int, 1, 100] | None = None,
                   when: str | None = None,
                   duration: app_commands.Range[int, 1, 1440] | None = None,
                   description: app_commands.Range[str, 1, 1500] | None = None,
                   location: app_commands.Range[str, 1, 200] | None = None,
                   hidden: bool | None = None):
        await interaction.response.defer(ephemeral=True)
        changes = {"title": title, "capacity": places, "duration": duration, "hidden": hidden,
                   "description": description, "location": location}
        changes = {key: value for key, value in changes.items() if value is not None}
        for key in ("description", "location"):
            if isinstance(changes.get(key), str) and changes[key].strip() == CLEAR:
                changes[key] = ""
        changes.update(self._moment(when))
        if not changes:
            await interaction.followup.send("Укажите, что изменить.", ephemeral=True)
            return
        state = await self.store.edit(interaction.guild_id, interaction.channel_id, event, **changes)
        await self._refresh_card(interaction, state)
        await interaction.followup.send(f"Ивент #{event} обновлён.", ephemeral=True)

    @signup.command(name="publish", description="Повторно опубликовать карточку того же ивента")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def publish(self, interaction: discord.Interaction, event: int):
        await interaction.response.defer(ephemeral=True)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "roster")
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
        for label, users in (("Возможно", state.maybe_users), ("Не идут", state.no_users)):
            if users:
                lines.append(f"{label}: " + ", ".join(f"<@{uid}>" for uid in users))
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
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "close")
        await self._refresh_card(interaction, state)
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
