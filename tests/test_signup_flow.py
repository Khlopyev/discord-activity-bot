"""Сценарий ивента целиком: обработчики команд и кнопок поверх настоящей базы.

Discord заменён заглушками: канал хранит отправленные сообщения, сообщение
помнит последнюю правку. Всё остальное — боевой код: Database с общим
соединением и блокировкой, перезапуск между шагами, нажатие кнопки старого
сообщения через шаблон custom_id и перерисовка карточки после каждого клика.
"""

import asyncio
import io
import itertools
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import aiosqlite
import discord
import pytest
from discord import app_commands

from bot.cogs.signups import SignupButton, SignupCommands, card, ping_for
from bot.community.signups import Signup, migrate
from bot.db import Database

GUILD, CHANNEL = 10, 20
ORG, A, B, C, D, E, STRANGER = 1, 101, 102, 103, 104, 105, 199
ZONE = ZoneInfo("Europe/Moscow")
_ids = itertools.count(1000)


class Response:
    """Как InteractionResponse: ответить можно один раз, is_done синхронный."""

    def __init__(self):
        self.done = False
        self.send_message = AsyncMock(side_effect=self._mark)

    async def _mark(self, *args, **kwargs):
        assert not self.done, "второй первичный ответ на одно взаимодействие"
        self.done = True

    async def defer(self, **kwargs):
        await self._mark()

    def is_done(self):
        return self.done


class Message:
    def __init__(self, channel, **kwargs):
        self.id = next(_ids)
        self.channel = channel
        self.jump_url = f"https://discord.com/channels/{GUILD}/{channel.id}/{self.id}"
        self.state = kwargs
        file = kwargs.get("file")
        self.attachments = [SimpleNamespace(filename=file.filename,
                                            to_file=AsyncMock(return_value=file))] if file else []
        self.create_thread = AsyncMock()

    async def edit(self, **kwargs):
        self.state.update(kwargs)

    @property
    def embed(self):
        return self.state["embed"]

    @property
    def buttons(self):
        view = self.state.get("view")
        return {item.custom_id.split(":")[1]: item.custom_id for item in view.children} if view else {}

    def field(self, prefix):
        return next((f.value for f in self.embed.fields if f.name.startswith(prefix)), None)


class Channel:
    def __init__(self, channel_id=CHANNEL):
        self.id = channel_id
        self.messages = {}

    async def send(self, **kwargs):
        message = Message(self, **kwargs)
        self.messages[message.id] = message
        return message

    def get_partial_message(self, message_id):
        return self.messages[message_id]

    async def fetch_message(self, message_id):
        return self.messages[message_id]

    @property
    def last(self):
        return list(self.messages.values())[-1]


def bot(db):
    return SimpleNamespace(db=db, config=SimpleNamespace(timezone=ZONE))


def interaction(db, user, channel, *, manage=False, message=None, locale="ru"):
    return SimpleNamespace(
        id=next(_ids), locale=discord.Locale(locale), guild_id=GUILD, channel_id=channel.id, user=SimpleNamespace(id=user),
        client=bot(db), response=Response(), followup=AsyncMock(), channel=channel, message=message,
        permissions=discord.Permissions(manage_guild=manage),
    )


def reply(it):
    """Последний личный ответ: текст, описание embed или содержимое файла."""
    call = it.followup.send.await_args or it.response.send_message.await_args
    assert call.kwargs.get("ephemeral") is True
    if call.args:
        return call.args[0]
    if "embed" in call.kwargs:
        return call.kwargs["embed"].description
    return call.kwargs["file"].fp.getvalue().decode()


async def open_db(path):
    db = Database(str(path), ZoneInfo("UTC"))
    await db.connect()
    return db


def event_of(message):
    return int(re.search(r"#(\d+)", message.embed.footer.text)[1])


async def press(db, user, message, action, locale="ru"):
    """Нажатие кнопки так, как его разбирает discord.py: по шаблону custom_id.

    Кнопку, которой на сообщении уже нет, нажимаем по её прежнему custom_id —
    так ведёт себя клиент, открытый до перерисовки.
    """
    custom_id = message.buttons.get(action) or f"signup:{action}:{event_of(message)}"
    match = re.fullmatch(SignupButton.__discord_ui_compiled_template__, custom_id)
    assert match, custom_id
    button = await SignupButton.from_custom_id(None, None, match)
    it = interaction(db, user, message.channel, message=message, locale=locale)
    await button.callback(it)
    return reply(it)


async def command(db, name, user, channel, *, manage=True, locale="ru", **kwargs):
    cog = SignupCommands(bot(db))
    cmd = SignupCommands.signup.get_command(name)
    it = interaction(db, user, channel, manage=manage, locale=locale)
    try:
        for check in cmd.checks:
            check(it)
        await cmd.callback(cog, it, **kwargs)
    except app_commands.MissingPermissions as error:
        await cog.cog_app_command_error(it, error)
    except ValueError as error:
        # В боте discord.py оборачивает исключение в CommandInvokeError.
        await cog.cog_app_command_error(it, app_commands.CommandInvokeError(cmd, error))
    return it, reply(it)


def ids(text):
    return [int(uid) for uid in re.findall(r"<@(\d+)>", text or "")]


@pytest.mark.asyncio
async def test_full_event_flow_with_restart(tmp_path):
    path = tmp_path / "activity.db"
    db = await open_db(path)
    channel = Channel()

    _, text = await command(db, "create", ORG, channel, title="Турнир", places=2,
                            when="2027-01-30 19:00", duration=120, location="Ростов",
                            description="Найти и вывезти цель.")
    assert text.startswith("Карточка опубликована")
    card_message = channel.last
    event = event_of(card_message)
    assert set(card_message.buttons) == {"join", "maybe", "no", "checkin", "status"}
    card_message.create_thread.assert_awaited_once_with(name="Турнир")
    start = int(datetime(2027, 1, 30, 16, tzinfo=timezone.utc).timestamp())
    assert card_message.field("Время").startswith(f"<t:{start}:F> — <t:{start + 7200}:t>")
    assert card_message.field("Место") == "Ростов"
    assert card_message.embed.description == "Найти и вывезти цель."

    assert "место 1 из 2" in await press(db, A, card_message, "join")
    assert "место 2 из 2" in await press(db, B, card_message, "join")
    assert "в резерве, номер в очереди: 1" in await press(db, C, card_message, "join")
    assert "«возможно»" in await press(db, D, card_message, "maybe")
    assert "не придёте" in await press(db, E, card_message, "no")
    # Повторный клик не меняет место.
    assert "место 1 из 2" in await press(db, A, card_message, "join")
    # Резервист не может отметиться.
    assert "после перехода в основу" in await press(db, C, card_message, "checkin")

    # Карточка показывает состав всем.
    assert ids(card_message.field("✅ Идут (2/2)")) == [A, B]
    assert ids(card_message.field("⏳ Резерв (1)")) == [C]
    assert ids(card_message.field("❓ Возможно (1)")) == [D]
    assert ids(card_message.field("❌ Не идут (1)")) == [E]

    # A отказывается: место переходит C, A уходит в «не идут».
    assert "не придёте" in await press(db, A, card_message, "no")
    assert "место 2 из 2" in await press(db, C, card_message, "status")
    assert card_message.field("⏳ Резерв") is None
    assert ids(card_message.field("❌ Не идут (2)")) == [E, A]
    assert "Присутствие подтверждено" in await press(db, B, card_message, "checkin")
    assert "Присутствие подтверждено" in await press(db, C, card_message, "checkin")
    assert card_message.field("✅ Идут (2/2)") == f"<@{B}> ✔\n<@{C}> ✔"

    # Обычный участник не управляет ивентом.
    for name, kwargs in [("roster", {"event": event}), ("teams", {"event": event, "count": 2}),
                         ("close", {"event": event, "confirm": True}), ("publish", {"event": event}),
                         ("edit", {"event": event, "title": "Чужое"})]:
        _, text = await command(db, name, STRANGER, channel, manage=False, **kwargs)
        assert "Управлять сервером" in text, name
    _, listing = await command(db, "list", STRANGER, channel, manage=False)
    assert f"#{event} · Турнир" in listing

    _, roster = await command(db, "roster", ORG, channel, event=event)
    assert roster.splitlines() == [f"1. <@{B}> · на месте", f"2. <@{C}> · на месте",
                                   f"Возможно: <@{D}>", f"Не идут: <@{E}>, <@{A}>"]
    _, teams = await command(db, "teams", ORG, channel, event=event, count=2)
    assert sorted(ids(teams)) == sorted((B, C))
    assert teams.count("**Команда") == 2

    # Перезапуск: новое соединение, старое сообщение, те же кнопки.
    await db.close()
    db = await open_db(path)
    assert "Присутствие подтверждено" in await press(db, C, card_message, "status")
    _, again = await command(db, "teams", ORG, channel, event=event, count=2)
    assert again == teams

    # Правка: одно место, C уходит в резерв.
    _, text = await command(db, "edit", ORG, channel, event=event, places=1, location="-")
    assert text == f"Ивент #{event} обновлён."
    assert ids(card_message.field("✅ Идут (1/1)")) == [B]
    assert ids(card_message.field("⏳ Резерв (1)")) == [C]
    assert card_message.field("Место") is None
    _, text = await command(db, "edit", ORG, channel, event=event)
    assert text == "Укажите хотя бы одно поле, которое нужно изменить."
    _, text = await command(db, "edit", ORG, channel, event=event, when="завтра")
    assert "Введите дату и время" in text

    # Повторная публикация: новое сообщение становится главным.
    _, republished = await command(db, "publish", ORG, channel, event=event)
    assert republished.startswith("Карточка опубликована")
    fresh = channel.last
    assert fresh is not card_message and ids(fresh.field("✅ Идут")) == [B]

    # Закрытие: без подтверждения ничего не происходит.
    _, text = await command(db, "close", ORG, channel, event=event, confirm=False)
    assert text.startswith("Подтвердите закрытие")
    _, closed = await command(db, "close", ORG, channel, event=event, confirm=True)
    assert "список участников удалён" in closed
    assert fresh.embed.title.startswith("🔒") and fresh.buttons == {}
    assert not ids(" ".join(f.value for f in fresh.embed.fields))

    # Старая карточка: клик отвечает, что запись закрыта, и убирает кнопки.
    assert "закрыта" in await press(db, A, card_message, "join")
    assert card_message.buttons == {}
    assert "закрыта" in await press(db, A, card_message, "leave")
    _, text = await command(db, "publish", ORG, channel, event=event)
    assert text == "Запись уже закрыта."
    _, text = await command(db, "roster", ORG, channel, event=event)
    assert text == "Запись закрыта, состав удалён."
    _, text = await command(db, "teams", ORG, channel, event=event, count=2)
    assert text == "Ивент закрыт."
    _, listing = await command(db, "list", ORG, channel)
    assert listing == "В этом канале нет открытых ивентов."

    for table in ("signup_entries", "signup_checkins", "signup_replies"):
        async with db.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE event_id = ?", (event,)) as cur:
            assert (await cur.fetchone())[0] == 0, table
    await db.close()


@pytest.mark.asyncio
async def test_hidden_roster_shows_only_counts(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        await command(db, "create", ORG, channel, title="Закрытый", places=1, hidden=True, thread=False)
        message = channel.last
        message.create_thread.assert_not_awaited()
        for user, action in ((A, "join"), (B, "join"), (C, "maybe")):
            await press(db, user, message, action)
        text = " ".join(f.value for f in message.embed.fields)
        assert not ids(text)
        assert "Идут: 1/1 · ⏳ резерв: 1" in text and "Возможно: 1" in text
        # Организатор по-прежнему видит список.
        _, roster = await command(db, "roster", ORG, channel, event=event_of(message))
        assert ids(roster) == [A, B, C]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_image_and_ping_survive_republish(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        picture = discord.File(fp=io.BytesIO(b"png"), filename="event.png")
        image = SimpleNamespace(filename="Карта Ростова.PNG", to_file=AsyncMock(return_value=picture))
        role = SimpleNamespace(is_default=lambda: False, mention="<@&77>", mentionable=True)
        await command(db, "create", ORG, channel, title="С картой", places=3, image=image, ping=role)
        first = channel.last
        image.to_file.assert_awaited_once_with(filename="event.png")
        assert first.embed.image.url == "attachment://event.png"
        assert first.state["content"] == "<@&77>"
        assert first.state["allowed_mentions"].roles == [role]

        await command(db, "publish", ORG, channel, event=event_of(first))
        second = channel.last
        assert second.state["file"] is picture and "content" not in second.state

        _, text = await command(db, "create", ORG, channel, title="Документ", places=1,
                                image=SimpleNamespace(filename="brief.pdf"))
        assert "PNG, JPG" in text
    finally:
        await db.close()


def test_ping_everyone_is_explicit():
    args = ping_for(SimpleNamespace(is_default=lambda: True))
    assert args["content"] == "@everyone" and args["allowed_mentions"].everyone is True
    assert ping_for(None) == {}


@pytest.mark.asyncio
async def test_card_fits_discord_limits():
    # async: discord.py до 2.6 создаёт View только внутри цикла событий.
    many = tuple(range(10**17, 10**17 + 300))
    state = Signup(7, "Т" * 100, 100, False, 300, None, many, ready_users=many[:100],
                   maybe_users=many[:150], no_users=many[150:], description="О" * 1500,
                   starts_at=1800000000, duration=60, location="М" * 200)
    embed = card(state)["embed"]
    assert len(embed) <= 6000
    assert all(len(field.value) <= 1024 for field in embed.fields)
    assert "…и ещё" in embed.fields[2].value


@pytest.mark.asyncio
async def test_old_events_keep_roster_private_after_migration(tmp_path):
    path = tmp_path / "old.db"
    async with aiosqlite.connect(path) as conn:
        await conn.executescript("""
            CREATE TABLE signup_events (id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL UNIQUE,
                guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL, title TEXT NOT NULL,
                capacity INTEGER NOT NULL, closed INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE signup_entries (ticket INTEGER PRIMARY KEY, event_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL, UNIQUE(event_id, user_id));
            INSERT INTO signup_events VALUES (1, 500, 10, 20, 'Старый', 5, 0);
            INSERT INTO signup_entries VALUES (1, 1, 101);
        """)
        await conn.commit()
    db = await open_db(path)
    try:
        await migrate(db.conn)  # повторный запуск ничего не ломает
        old = await db.signups.update(10, 20, 1, 0, "roster")
        assert old.hidden and old.users == (101,)
        new = await db.signups.create(10, 20, 501, "Новый", 2)
        assert not new.hidden
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_buttons_of_other_channel_do_not_leak(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        await command(db, "create", ORG, Channel(), title="Чужой", places=1)
        event = (await db.signups.listing(GUILD, CHANNEL))[0][0]
        _, text = await command(db, "roster", ORG, Channel(CHANNEL + 1), event=event)
        assert text == "В этом канале нет ивента с таким номером."
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_card_language_follows_organizer_and_replies_follow_member(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        _, text = await command(db, "create", ORG, channel, locale="en-US", title="Raid", places=1,
                                location="Rostov", when="2027-01-30 19:00")
        assert text.startswith("Event card posted: ")
        english = channel.last
        assert [item.item.label for item in english.state["view"].children] == [
            "Going", "Maybe", "Not going", "I'm here", "My spot"]
        assert english.field("Time") and english.field("Location") == "Rostov"
        assert english.embed.footer.text.startswith(f"Event #{event_of(english)}")

        # Участник с русским клиентом получает ответ по-русски, карточка остаётся английской.
        assert "место 1 из 1" in await press(db, A, english, "join")
        assert ids(english.field("✅ Going (1/1)")) == [A]
        assert "You're on the waitlist, number 1." in await press(db, B, english, "join", locale="en-GB")
        assert ids(english.field("⏳ Waitlist (1)")) == [B]

        # Явный выбор языка важнее языка клиента; ошибки — на языке того, кто вызвал.
        await command(db, "create", ORG, channel, locale="en-US", title="Рейд", places=1,
                      language=app_commands.Choice(name="Русский", value="ru"))
        assert channel.last.field("✅ Идут (0/1)") == "—"
        _, text = await command(db, "edit", ORG, channel, locale="en-US", event=event_of(english), when="tomorrow")
        assert text.startswith("Enter a date and time like 2027-01-30 19:00.")
        _, text = await command(db, "roster", STRANGER, channel, manage=False, locale="en-US", event=1)
        assert text == "You need the Manage Server permission for this."
        _, text = await command(db, "edit", ORG, channel, locale="en-US", event=event_of(english),
                                language=app_commands.Choice(name="Русский", value="ru"))
        assert text == f"Event #{event_of(english)} updated."
        assert ids(english.field("✅ Идут (1/1)")) == [A]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_republish_retires_previous_card_and_rejects_stale_clicks(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        await command(db, "create", ORG, channel, title="Game", places=1)
        old = channel.last
        event = event_of(old)
        await press(db, A, old, "join")
        await command(db, "publish", ORG, channel, event=event)
        current = channel.last
        assert old.buttons == {} and not old.embed.fields
        assert current.jump_url in old.embed.description
        assert "старая карточка" in await press(db, A, old, "no")
        assert "место 1" in await press(db, A, current, "status")
        await command(db, "edit", ORG, channel, event=event, hidden=True)
        assert not ids(str(current.embed.to_dict()) + str(old.embed.to_dict()))
        await press(db, B, current, "join")
        _, listing = await command(db, "list", C, channel, manage=False)
        assert current.jump_url in listing and "занято 1/1 · резерв 1" in listing
        assert not ids(listing)
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["join", "no"])
async def test_reply_during_republish_updates_current_card(tmp_path, action):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        await command(db, "create", ORG, channel, title="Game", places=1)
        old = channel.last
        event = event_of(old)
        if action == "no":
            await press(db, A, old, "join")
            await press(db, B, old, "join")

        # Discord ещё отправляет новую карточку со снимком прежнего состава.
        # Дожидаемся подтверждения записи в БД до возврата из send().
        send = channel.send
        confirmed = asyncio.Event()
        click = interaction(db, A, channel, message=old)
        click.followup.send.side_effect = lambda *a, **kw: confirmed.set()

        async with asyncio.TaskGroup() as tasks:
            async def delayed_send(**kwargs):
                tasks.create_task(SignupButton(event, action).callback(click))
                await asyncio.wait_for(confirmed.wait(), timeout=5)
                return await send(**kwargs)

            channel.send = delayed_send
            await command(db, "publish", ORG, channel, event=event)

        current = channel.last
        assert not old.buttons and current.jump_url in old.embed.description
        assert ids(current.field("✅ Идут (1/1)")) == [A if action == "join" else B]
        assert current.field("⏳ Резерв") is None
        if action == "no":
            assert ids(current.field("❌ Не идут (1)")) == [A]
        assert "старая карточка" in await press(db, C, old, "join")
        assert ids(current.field("✅ Идут (1/1)")) == [A if action == "join" else B]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_card_updates_even_if_private_confirmation_fails(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        await command(db, "create", ORG, channel, title="Game", places=1)
        message = channel.last
        click = interaction(db, A, channel, message=message)
        click.followup.send.side_effect = TimeoutError("confirmation")
        with pytest.raises(TimeoutError, match="confirmation"):
            await SignupButton(event_of(message), "join").callback(click)
        assert ids(message.field("✅ Идут (1/1)")) == [A]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_mass_ping_requires_permission_before_creation(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        for default in (True, False):
            role = SimpleNamespace(is_default=lambda: default, mentionable=False)
            _, text = await command(db, "create", ORG, channel, title="Game", places=1, ping=role)
            assert "@everyone" in text
        assert not channel.messages and not await db.signups.listing(GUILD, CHANNEL)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_event_pages_and_missing_image(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        channel = Channel()
        for i in range(9):
            await command(db, "create", ORG, channel, title=f"Game {i}", places=2)
        _, page1 = await command(db, "list", A, channel, manage=False)
        _, page2 = await command(db, "list", A, channel, manage=False, page=2)
        assert "Game 0" not in page1 and "Game 0" in page2 and "Game 1" not in page2
        event = event_of(channel.last)
        await db.signups.edit(GUILD, CHANNEL, event, image="missing.png")
        _, result = await command(db, "publish", ORG, channel, event=event)
        assert "Картинка недоступна" in result
        await press(db, A, channel.last, "join")
        assert channel.last.embed.image.url is None
    finally:
        await db.close()
