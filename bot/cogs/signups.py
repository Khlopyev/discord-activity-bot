"""Карточки ивентов: публичный состав, ответы кнопками и личные подсказки.

Личный ответ — на языке клиента того, кто нажал. Карточка — на языке ивента.
"""

import logging
from io import BytesIO
from pathlib import PurePath

import discord
from discord import app_commands

from .localized import LocalizedCog
from ..community.schedule import parse_moment
from ..i18n import UserError, lang_of, t

log = logging.getLogger(__name__)

# Кнопки новой карточки. «Выйти» осталось только в шаблоне: старые приглашения
# продолжают работать, а новые предлагают ответить «не иду».
CARD_ACTIONS = ("join", "maybe", "no", "checkin", "status")
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
FIELD_LIMIT = 900  # Четыре списка по 900 плюс описание укладываются в 6000 символов embed.
CLEAR = "-"
LANGUAGE_CHOICES = [app_commands.Choice(name="Russian", value="ru"),
                    app_commands.Choice(name="English", value="en")]


class SignupButton(discord.ui.DynamicItem[discord.ui.Button],
                   template=r"signup:(?P<action>join|leave|status|checkin|maybe|no):(?P<event>[0-9]{1,18})"):
    EMOJI = {"join": "✅", "maybe": "❓", "no": "❌", "checkin": "📍"}

    def __init__(self, event: int, action: str, lang: str = "ru"):
        self.event = event
        self.action = action
        style = {"join": discord.ButtonStyle.success,
                 "checkin": discord.ButtonStyle.primary}.get(action, discord.ButtonStyle.secondary)
        super().__init__(discord.ui.Button(
            label=t(lang, f"signup.button.{action}"), emoji=self.EMOJI.get(action),
            custom_id=f"signup:{action}:{event}", style=style,
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["event"]), match["action"])

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        lang = lang_of(interaction.locale)
        store = interaction.client.db.signups
        try:
            state = await store.update(
                interaction.guild_id, interaction.channel_id, self.event, interaction.user.id, self.action,
                message_id=interaction.message.id,
            )
        except UserError as exc:
            await interaction.followup.send(exc.text(lang), ephemeral=True)
            # Кнопки закрытого ивента на старом сообщении убираем при первом же клике.
            await refresh(store, interaction.guild_id, interaction.channel_id, self.event, interaction.message)
            return
        if state.closed:
            body = t(lang, "signup.reply.closed")
        else:
            body = state.position(lang) + "\n" + t(
                lang, "signup.reply.counts", main=min(state.total, state.capacity),
                capacity=state.capacity, reserve=max(0, state.total - state.capacity))
        try:
            await interaction.followup.send(body, ephemeral=True)
        finally:
            if self.action != "status":
                # Ответ уже в БД. За время публикации карточка могла смениться,
                # поэтому выбираем сообщение под блокировкой внутри refresh.
                await refresh(store, interaction.guild_id, interaction.channel_id, self.event,
                              interaction.message, target=interaction.channel)


def mentions(lang, users, ready=(), limit=FIELD_LIMIT):
    """Список упоминаний для поля embed. Упоминание в embed показывает имя и никого не пингует."""
    ready = set(ready)
    lines = [f"<@{uid}>" + (" ✔" if uid in ready else "") for uid in users]
    text = ""
    for shown, line in enumerate(lines):
        tail = "\n" + t(lang, "signup.card.more", n=len(lines) - shown)
        if len(text) + len(line) + 1 + len(tail) > limit:
            return text + tail
        text += ("\n" if text else "") + line
    return text or "—"


def card(state):
    """Embed и кнопки ивента. Закрытый ивент — без кнопок и без состава."""
    lang = state.lang
    title = ("🔒 " if state.closed else "") + state.title
    embed = discord.Embed(title=title[:256], description=state.description, color=discord.Color.gold())
    if state.starts_at:
        when = f"<t:{state.starts_at}:F>"
        if state.duration:
            when += f" — <t:{state.starts_at + state.duration * 60}:t>"
        embed.add_field(name=t(lang, "signup.card.time"), value=f"{when}\n<t:{state.starts_at}:R>", inline=False)
    if state.location:
        embed.add_field(name=t(lang, "signup.card.location"), value=state.location, inline=False)
    if state.image:
        embed.set_image(url=f"attachment://{state.image}")
    if state.closed:
        embed.add_field(name=t(lang, "signup.card.closed_name"), value=t(lang, "signup.card.closed_value"),
                        inline=False)
        embed.set_footer(text=t(lang, "signup.card.footer_closed", event=state.event_id))
        return {"embed": embed, "view": None}

    main, reserve = state.main, state.reserve
    if state.hidden:
        embed.add_field(name=t(lang, "signup.card.roster"), inline=False, value=t(
            lang, "signup.card.hidden_summary", main=len(main), capacity=state.capacity,
            reserve=len(reserve), maybe=len(state.maybe_users), no=len(state.no_users)))
    else:
        embed.add_field(name=t(lang, "signup.card.going", count=len(main), capacity=state.capacity),
                        value=mentions(lang, main, state.ready_users))
        if reserve:
            embed.add_field(name=t(lang, "signup.card.reserve", count=len(reserve)), value=mentions(lang, reserve))
        embed.add_field(name=t(lang, "signup.card.maybe", count=len(state.maybe_users)),
                        value=mentions(lang, state.maybe_users))
        embed.add_field(name=t(lang, "signup.card.no", count=len(state.no_users)),
                        value=mentions(lang, state.no_users))
    footer = "signup.card.footer_ready" if state.ready_users and not state.hidden else "signup.card.footer"
    embed.set_footer(text=t(lang, footer, event=state.event_id))
    view = discord.ui.View(timeout=None)
    for action in CARD_ACTIONS:
        view.add_item(SignupButton(state.event_id, action, lang))
    return {"embed": embed, "view": view}


# Совместимость: так приглашение называлось до карточек.
invitation = card


async def retire(message, state, guild, channel):
    """Старое сообщение больше не должно показывать имена и принимать ответы."""
    url = f"https://discord.com/channels/{guild}/{channel}/{state.message_id}"
    link = discord.Embed(description=t(state.lang, "signup.redirect", event=state.event_id, url=url))
    link.set_footer(text=t(state.lang, "signup.card.footer_closed", event=state.event_id))
    try:
        await message.edit(embed=link, view=None)
    except discord.NotFound:
        return True
    except discord.HTTPException:
        log.warning("Не удалось заменить старую карточку #%s", state.event_id, exc_info=True)
        return False
    return True


async def refresh(store, guild, channel, event, message=None, *, target=None):
    """Читаем состав и номер актуальной карточки под одной блокировкой."""
    async with store.card_locks[event]:
        try:
            state = await store.update(guild, channel, event, 0, "roster")
        except UserError:
            return False
        if target is not None and state.message_id and (message is None or message.id != state.message_id):
            message = target.get_partial_message(state.message_id)
        if message is None:
            return False
        if state.message_id and message.id != state.message_id:
            return await retire(message, state, guild, channel)
        try:
            await message.edit(**card(state))
        except discord.HTTPException:
            log.warning("Не удалось обновить карточку ивента #%s", event, exc_info=True)
            return False
        return True


def ping_for(role):
    if role is None:
        return {}
    if role.is_default():
        return {"content": "@everyone", "allowed_mentions": discord.AllowedMentions(everyone=True)}
    return {"content": role.mention, "allowed_mentions": discord.AllowedMentions(roles=[role])}


class SignupCommands(LocalizedCog):
    signup = app_commands.Group(name="signup", description="Event sign-ups in this channel", guild_only=True)

    def __init__(self, bot):
        self.store = bot.db.signups
        self.zone = bot.config.timezone

    def _moment(self, raw):
        if raw is None:
            return {}
        if raw.strip() == CLEAR:
            return {"starts_at": None}
        return {"starts_at": int(parse_moment(raw, self.zone).timestamp())}

    async def _reply(self, interaction, key, **values):
        await interaction.followup.send(t(lang_of(interaction.locale), key, **values), ephemeral=True)

    @signup.command(name="create", description="Open sign-ups and post the event card")
    @app_commands.describe(
        title="Event title", places="Places in the main roster",
        when="Start: 2027-01-30 19:00 in server time or with an offset",
        duration="Duration in minutes", description="Description and rules",
        location="Where: game server, map, voice channel", image="Image for the card",
        ping="Who to mention when posting", thread="Create a discussion thread",
        hidden="Hide the roster: the card shows only counts",
        language="Card language. Default: your Discord language",
    )
    @app_commands.choices(language=LANGUAGE_CHOICES)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def create(self, interaction: discord.Interaction, title: str,
                     places: app_commands.Range[int, 1, 100],
                     when: str | None = None,
                     duration: app_commands.Range[int, 1, 1440] | None = None,
                     description: app_commands.Range[str, 1, 1500] | None = None,
                     location: app_commands.Range[str, 1, 200] | None = None,
                     image: discord.Attachment | None = None,
                     ping: discord.Role | None = None,
                     thread: bool = True, hidden: bool = False,
                     language: app_commands.Choice[str] | None = None):
        await interaction.response.defer(ephemeral=True)
        if (ping is not None and (ping.is_default() or not ping.mentionable)
                and not interaction.permissions.mention_everyone):
            await self._reply(interaction, "signup.ping_denied")
            return
        lang = language.value if language else lang_of(interaction.locale)
        details = {"description": description, "duration": duration, "location": location,
                   "hidden": hidden, "lang": lang, **self._moment(when)}
        if image is not None:
            suffix = PurePath(image.filename).suffix.lower()
            if suffix not in IMAGE_TYPES:
                await self._reply(interaction, "signup.error.image")
                return
            details["image"] = f"event{suffix}"
        state = await self.store.create(interaction.guild_id, interaction.channel_id, interaction.id,
                                        title, places, **details)
        await self._publish(interaction, state, image=image, ping=ping, thread=thread)

    async def _publish(self, interaction, state, *, image=None, ping=None, thread=False):
        async with self.store.card_locks[state.event_id]:
            latest = await self.store.update(
                interaction.guild_id, interaction.channel_id, state.event_id, 0, "roster"
            )
            await self._publish_locked(interaction, latest, image=image, ping=ping, thread=thread)

    async def _publish_locked(self, interaction, state, *, image, ping, thread):
        if state.closed:
            await self._reply(interaction, "signup.publish.closed")
            return
        message_args = {**card(state), **ping_for(ping)}
        file = await self._image_file(interaction, state, image)
        if file is not None:
            message_args["file"] = file
        elif state.image:
            message_args["embed"].set_image(url=None)
        try:
            message = await interaction.channel.send(**message_args)
        except discord.HTTPException:
            await self._reply(interaction, "signup.publish.failed", event=state.event_id)
            return
        await self.store.set_message(
            interaction.guild_id, interaction.channel_id, state.event_id, message.id,
            clear_image=bool(state.image and file is None),
        )
        lang = lang_of(interaction.locale)
        body = t(lang, "signup.publish.done", url=message.jump_url)
        if state.image and file is None:
            body += "\n" + t(lang, "signup.image_missing")
        if state.message_id and state.message_id != message.id:
            previous = interaction.channel.get_partial_message(state.message_id)
            current = await self.store.update(
                interaction.guild_id, interaction.channel_id, state.event_id, 0, "roster"
            )
            if not await retire(previous, current, interaction.guild_id, interaction.channel_id):
                body += "\n" + t(lang, "signup.old_warning")
        if thread:
            try:
                await message.create_thread(name=state.title[:100])
            except discord.HTTPException:
                body += "\n" + t(lang, "signup.publish.thread_failed")
        await interaction.followup.send(body, ephemeral=True)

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
        return await refresh(
            self.store, interaction.guild_id, interaction.channel_id, state.event_id,
            target=interaction.channel,
        )

    @signup.command(name="edit", description="Edit an event. \"-\" clears a field")
    @app_commands.describe(
        event="Event number", title="New title",
        places="Places in the main roster: extra people move to the waitlist",
        when="Start: 2027-01-30 19:00 or \"-\"", duration="Duration in minutes",
        description="Description or \"-\"", location="Location or \"-\"", hidden="Hide the roster",
        language="Card language. Default: your Discord language",
    )
    @app_commands.choices(language=LANGUAGE_CHOICES)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def edit(self, interaction: discord.Interaction, event: int,
                   title: str | None = None,
                   places: app_commands.Range[int, 1, 100] | None = None,
                   when: str | None = None,
                   duration: app_commands.Range[int, 1, 1440] | None = None,
                   description: app_commands.Range[str, 1, 1500] | None = None,
                   location: app_commands.Range[str, 1, 200] | None = None,
                   hidden: bool | None = None,
                   language: app_commands.Choice[str] | None = None):
        await interaction.response.defer(ephemeral=True)
        changes = {"title": title, "capacity": places, "duration": duration, "hidden": hidden,
                   "description": description, "location": location,
                   "lang": language.value if language else None}
        changes = {key: value for key, value in changes.items() if value is not None}
        for key in ("description", "location"):
            if isinstance(changes.get(key), str) and changes[key].strip() == CLEAR:
                changes[key] = ""
        changes.update(self._moment(when))
        if not changes:
            await self._reply(interaction, "signup.edit.empty")
            return
        state = await self.store.edit(interaction.guild_id, interaction.channel_id, event, **changes)
        updated = await self._refresh_card(interaction, state)
        await self._reply(interaction, "signup.edit.done" if updated else "signup.unavailable", event=event)

    @signup.command(name="publish", description="Post the card for the same event again")
    @app_commands.describe(event="Event number")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def publish(self, interaction: discord.Interaction, event: int):
        await interaction.response.defer(ephemeral=True)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "roster")
        await self._publish(interaction, state)

    @signup.command(name="list", description="Open events in this channel")
    @app_commands.describe(page="Page number (starts at 1)")
    async def listing(self, interaction: discord.Interaction, page: app_commands.Range[int, 1, 1000000] = 1):
        await interaction.response.defer(ephemeral=True)
        lang = lang_of(interaction.locale)
        size = 8
        rows = await self.store.listing(
            interaction.guild_id, interaction.channel_id, page=page, size=size, lookahead=True
        )
        lines = []
        for event, title, capacity, message_id, start, count in rows[:size]:
            seats = t(lang, "signup.seats", taken=min(count, capacity), capacity=capacity,
                      waiting=max(0, count - capacity))
            title = discord.utils.escape_markdown(" ".join(title.split()))
            line = t(lang, "signup.list.row", event=event, title=title, seats=seats)
            if start:
                line += f" · <t:{start}:R>"
            if message_id:
                url = f"https://discord.com/channels/{interaction.guild_id}/{interaction.channel_id}/{message_id}"
                line += f" · [{t(lang, 'signup.card_link')}]({url})"
            else:
                line += " · " + t(lang, "signup.not_posted")
            lines.append(line)
        empty = "page.empty" if page > 1 else "signup.list.empty"
        embed = discord.Embed(title=t(lang, "signup.list.title"), description="\n".join(lines) or t(lang, empty))
        if page > 1 or len(rows) > size:
            key = "page.next" if len(rows) > size else "page.last"
            embed.set_footer(text=t(lang, key, page=page, next_page=page + 1))
        await interaction.followup.send(embed=embed, ephemeral=True)

    @signup.command(name="roster", description="Show the roster and waitlist order")
    @app_commands.describe(event="Event number")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def roster(self, interaction: discord.Interaction, event: int):
        await interaction.response.defer(ephemeral=True)
        lang = lang_of(interaction.locale)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "roster")
        ready = set(state.ready_users)
        lines = []
        for i, uid in enumerate(state.users, 1):
            if i > state.capacity:
                lines.append(t(lang, "signup.roster.reserve", number=i - state.capacity, user=uid))
            else:
                status = t(lang, "signup.roster.here" if uid in ready else "signup.roster.waiting")
                lines.append(t(lang, "signup.roster.main", place=i, user=uid, status=status))
        for key, users in (("signup.roster.maybe", state.maybe_users), ("signup.roster.no", state.no_users)):
            if users:
                lines.append(t(lang, key, users=", ".join(f"<@{uid}>" for uid in users)))
        body = "\n".join(lines) or t(lang, "signup.roster.closed" if state.closed else "signup.roster.empty")
        if len(body) > 3500:
            await interaction.followup.send(file=discord.File(BytesIO(body.encode()), filename="roster.txt"), ephemeral=True)
        else:
            await interaction.followup.send(embed=discord.Embed(title=state.title, description=body), ephemeral=True)

    @signup.command(name="teams", description="Split the event roster into teams")
    @app_commands.describe(event="Event number", count="Number of teams",
                           ready_only="Only checked-in players. Turn off to use the whole main roster")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def teams(self, interaction: discord.Interaction, event: int,
                    count: app_commands.Range[int, 2, 20], ready_only: bool = True):
        await interaction.response.defer(ephemeral=True)
        lang = lang_of(interaction.locale)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "roster")
        groups = state.teams(count, ready_only)
        lines = [t(lang, "signup.teams.team", number=i, players=", ".join(f"<@{uid}>" for uid in group))
                 for i, group in enumerate(groups, 1)]
        embed = discord.Embed(title=state.title, description="\n".join(lines))
        embed.set_footer(text=t(lang, "signup.teams.ready_only" if ready_only else "signup.teams.everyone"))
        await interaction.followup.send(embed=embed, ephemeral=True)

    @signup.command(name="close", description="Close the event and delete the roster")
    @app_commands.describe(event="Event number", confirm="Confirm that the roster will be deleted")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def close_signup(self, interaction: discord.Interaction, event: int, confirm: bool):
        if not confirm:
            await interaction.response.send_message(t(lang_of(interaction.locale), "signup.close.confirm"),
                                                    ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        state = await self.store.update(interaction.guild_id, interaction.channel_id, event, interaction.user.id, "close")
        updated = await self._refresh_card(interaction, state)
        body = t(lang_of(interaction.locale), "signup.close.done")
        if not updated and state.message_id:
            body += "\n" + t(lang_of(interaction.locale), "signup.old_warning")
        await interaction.followup.send(body, ephemeral=True)

    async def cog_app_command_error(self, interaction, error):
        lang = lang_of(interaction.locale)
        if isinstance(error, app_commands.MissingPermissions):
            message = t(lang, "signup.error.permission")
        else:
            return await super().cog_app_command_error(interaction, error)
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
