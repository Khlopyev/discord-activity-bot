"""Сценарий ивента целиком: обработчики команд и кнопок поверх настоящей базы.

Discord заменён заглушками взаимодействий, всё остальное — боевой код:
Database с общим соединением и блокировкой, перезапуск между шагами,
нажатие кнопки старого сообщения через шаблон custom_id.
"""

import itertools
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import discord
import pytest
from discord import app_commands

from bot.cogs.signups import SignupButton, SignupCommands
from bot.db import Database

GUILD, CHANNEL = 10, 20
ORG, A, B, C, STRANGER = 1, 101, 102, 103, 104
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


def interaction(db, user, *, manage=False, channel=CHANNEL):
    sent = SimpleNamespace(jump_url="https://discord.com/channels/10/20/1")
    return SimpleNamespace(
        id=next(_ids), guild_id=GUILD, channel_id=channel, user=SimpleNamespace(id=user),
        client=SimpleNamespace(db=db), response=Response(), followup=AsyncMock(),
        channel=SimpleNamespace(send=AsyncMock(return_value=sent)),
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


async def press(db, user, custom_id):
    """Нажатие кнопки так, как его разбирает discord.py: по шаблону custom_id."""
    match = re.fullmatch(SignupButton.__discord_ui_compiled_template__, custom_id)
    assert match, custom_id
    button = await SignupButton.from_custom_id(None, None, match)
    it = interaction(db, user)
    await button.callback(it)
    return reply(it)


async def command(db, name, user, *, manage=True, **kwargs):
    cog = SignupCommands(SimpleNamespace(db=db))
    cmd = SignupCommands.signup.get_command(name)
    it = interaction(db, user, manage=manage)
    try:
        for check in cmd.checks:
            check(it)
        await cmd.callback(cog, it, **kwargs)
    except (app_commands.MissingPermissions, app_commands.CommandInvokeError) as error:
        await cog.cog_app_command_error(it, error)
    except ValueError as error:
        # В боте discord.py оборачивает исключение в CommandInvokeError.
        wrapped = app_commands.CommandInvokeError(cmd, error)
        await cog.cog_app_command_error(it, wrapped)
    return it, reply(it)


@pytest.mark.asyncio
async def test_full_event_flow_with_restart(tmp_path):
    path = tmp_path / "activity.db"
    db = await open_db(path)

    it, text = await command(db, "create", ORG, title="Турнир", places=2)
    assert text.startswith("Приглашение опубликовано")
    published = it.channel.send.await_args.kwargs
    custom_ids = [item.custom_id for item in published["view"].children]
    event = int(custom_ids[0].rsplit(":", 1)[1])
    button = {cid.split(":")[1]: cid for cid in custom_ids}
    assert set(button) == {"join", "leave", "status", "checkin"}

    assert "место 1 из 2" in await press(db, A, button["join"])
    assert "место 2 из 2" in await press(db, B, button["join"])
    assert "в резерве, номер в очереди: 1" in await press(db, C, button["join"])
    # Повторный клик не меняет место.
    assert "место 1 из 2" in await press(db, A, button["join"])
    # Резервист не может отметиться.
    assert "после перехода в основу" in await press(db, C, button["checkin"])

    assert "Вы не записаны" in await press(db, A, button["leave"])
    assert "место 2 из 2" in await press(db, C, button["status"])
    assert "Присутствие подтверждено" in await press(db, B, button["checkin"])
    assert "Присутствие подтверждено" in await press(db, C, button["checkin"])

    # Обычный участник видит только своё место, состав и команды ему закрыты.
    for name, kwargs in [("roster", {"event": event}), ("teams", {"event": event, "count": 2}),
                         ("close", {"event": event, "confirm": True}), ("publish", {"event": event})]:
        _, text = await command(db, name, STRANGER, manage=False, **kwargs)
        assert "Управлять сервером" in text, name
    _, listing = await command(db, "list", STRANGER, manage=False)
    assert f"#{event} · Турнир" in listing

    _, roster = await command(db, "roster", ORG, event=event)
    assert roster.splitlines() == [f"1. <@{B}> · на месте", f"2. <@{C}> · на месте"]
    _, teams = await command(db, "teams", ORG, event=event, count=2)
    assert sorted(re.findall(r"<@(\d+)>", teams)) == sorted(map(str, (B, C)))
    assert teams.count("**Команда") == 2

    # Перезапуск: новое соединение, старое сообщение, те же кнопки.
    await db.close()
    db = await open_db(path)
    assert "место 2 из 2" in await press(db, C, button["status"])
    assert "Присутствие подтверждено" in await press(db, C, button["status"])
    _, again = await command(db, "teams", ORG, event=event, count=2)
    assert again == teams
    _, republished = await command(db, "publish", ORG, event=event)
    assert republished.startswith("Приглашение опубликовано")

    # Закрытие: без подтверждения ничего не происходит.
    cog = SignupCommands(SimpleNamespace(db=db))
    noconfirm = interaction(db, ORG, manage=True)
    await SignupCommands.close_signup.callback(cog, noconfirm, event=event, confirm=False)
    assert "подтвердите" in noconfirm.response.send_message.await_args.args[0]
    assert "место 2 из 2" in await press(db, C, button["status"])

    _, closed = await command(db, "close", ORG, event=event, confirm=True)
    assert "список участников удалён" in closed
    assert await press(db, C, button["status"]) == "Запись закрыта."
    for action in ("join", "leave", "checkin"):
        assert "закрыта" in await press(db, A, button[action]), action
    _, text = await command(db, "publish", ORG, event=event)
    assert text == "Запись уже закрыта."
    _, text = await command(db, "roster", ORG, event=event)
    assert text == "Запись закрыта, состав удалён."
    _, text = await command(db, "teams", ORG, event=event, count=2)
    assert text == "Ивент закрыт."
    _, listing = await command(db, "list", ORG)
    assert listing == "Пока пусто."

    for table in ("signup_entries", "signup_checkins"):
        async with db.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE event_id = ?", (event,)) as cur:
            assert (await cur.fetchone())[0] == 0, table
    await db.close()


@pytest.mark.asyncio
async def test_buttons_of_other_channel_do_not_leak(tmp_path):
    db = await open_db(tmp_path / "activity.db")
    try:
        it, _ = await command(db, "create", ORG, title="Чужой", places=1)
        event = int(it.channel.send.await_args.kwargs["view"].children[0].custom_id.rsplit(":", 1)[1])
        cog = SignupCommands(SimpleNamespace(db=db))
        other = interaction(db, ORG, manage=True, channel=CHANNEL + 1)
        try:
            await SignupCommands.signup.get_command("roster").callback(cog, other, event=event)
        except ValueError as error:
            assert "в этом канале нет" in str(error)
        else:
            pytest.fail("состав ивента виден из другого канала")
    finally:
        await db.close()
