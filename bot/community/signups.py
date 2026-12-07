"""Очередь FIFO. Первые capacity записей образуют основной состав."""

from contextlib import asynccontextmanager
from dataclasses import dataclass
from hashlib import sha256


SCHEMA = """
CREATE TABLE IF NOT EXISTS signup_events (
    id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL UNIQUE,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity BETWEEN 1 AND 100),
    closed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS signup_channel ON signup_events(guild_id, channel_id, closed, id);
CREATE TABLE IF NOT EXISTS signup_entries (
    ticket INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    UNIQUE(event_id, user_id)
);
CREATE INDEX IF NOT EXISTS signup_queue ON signup_entries(event_id, ticket);
CREATE TABLE IF NOT EXISTS signup_checkins (
    event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (event_id, user_id)
);
"""


@dataclass(frozen=True)
class Signup:
    event_id: int
    title: str
    capacity: int
    closed: bool
    total: int
    place: int | None
    users: tuple[int, ...]
    checked_in: bool = False
    ready_users: tuple[int, ...] = ()

    def teams(self, count: int, ready_only: bool = True):
        if self.closed:
            raise ValueError("Ивент закрыт.")
        players = self.ready_users if ready_only else self.users[:self.capacity]
        if not 2 <= count <= len(players):
            raise ValueError(f"Доступно игроков: {len(players)}. Для каждой команды нужен хотя бы один игрок.")
        # Стабильный порядок: повторный вызов для того же состава воспроизводим.
        order = sorted(players, key=lambda uid: sha256(f"{self.event_id}:{uid}".encode()).digest())
        return [order[i::count] for i in range(count)]

    def position(self):
        if self.place is None:
            return "Вы не записаны."
        place = self.place
        if place <= self.capacity:
            ready = "Присутствие подтверждено." if self.checked_in else "Можно подтвердить присутствие."
            return f"Вы в основном составе, место {place} из {self.capacity}. {ready}"
        return f"Вы в резерве, номер в очереди: {place - self.capacity}."


class Signups:
    def __init__(self, conn, lock):
        self.conn = conn
        self.lock = lock

    @asynccontextmanager
    async def transaction(self, *, write=True):
        async with self.lock:
            try:
                await self.conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield
                await self.conn.commit()
            except BaseException:
                await self.conn.rollback()
                raise

    async def create(self, guild, channel, request, title, capacity):
        title = title.strip()
        if not title or len(title) > 100 or not 1 <= capacity <= 100:
            raise ValueError("Введите название до 100 символов и от 1 до 100 мест.")
        async with self.transaction():
            async with self.conn.execute(
                """INSERT INTO signup_events(request_id,guild_id,channel_id,title,capacity)
                   VALUES (?,?,?,?,?) ON CONFLICT(request_id) DO UPDATE SET request_id=excluded.request_id
                   WHERE guild_id=excluded.guild_id AND channel_id=excluded.channel_id RETURNING id""",
                (request,guild,channel,title,capacity),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                raise ValueError("Не удалось создать запись в этом канале.")
            return await self._state(guild, channel, row[0])

    async def _state(self, guild, channel, event, user=None, roster=False):
        async with self.conn.execute(
            """SELECT title,capacity,closed,
                      (SELECT COUNT(*) FROM signup_entries WHERE event_id=e.id),
                      (SELECT COUNT(*) FROM signup_entries WHERE event_id=e.id AND ticket <=
                          (SELECT ticket FROM signup_entries WHERE event_id=e.id AND user_id=?)),
                      EXISTS (SELECT 1 FROM signup_checkins WHERE event_id=e.id AND user_id=?)
               FROM signup_events AS e WHERE guild_id=? AND channel_id=? AND id=?""",
            (user,user,guild,channel,event),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            raise ValueError("Такого ивента в этом канале нет.")
        users = ()
        ready_users = ()
        if roster:
            async with self.conn.execute("SELECT s.user_id, c.user_id IS NOT NULL FROM signup_entries s "
                                         "LEFT JOIN signup_checkins c USING (event_id,user_id) "
                                         "WHERE s.event_id=? ORDER BY s.ticket",
                                         (event,)) as cursor:
                entries = await cursor.fetchall()
            users = tuple(entry[0] for entry in entries)
            ready_users = tuple(uid for uid, ready in entries[:row[1]] if ready)
        return Signup(event,row[0],row[1],bool(row[2]),row[3],row[4] or None,users,bool(row[5]),ready_users)

    async def update(self, guild, channel, event, user, action):
        if action == "roster":
            # Метаданные и список читаются двумя запросами из одного снимка.
            async with self.transaction(write=False):
                return await self._state(guild, channel, event, user, roster=True)
        if action == "status":
            async with self.lock:
                return await self._state(guild,channel,event,user)
        async with self.transaction():
            state = await self._state(guild,channel,event,user)
            if state.closed:
                raise ValueError("Запись на этот ивент закрыта.")
            if action == "join":
                await self.conn.execute("INSERT INTO signup_entries(event_id,user_id) VALUES (?,?) "
                                        "ON CONFLICT(event_id,user_id) DO NOTHING", (event,user))
            elif action == "leave":
                await self.conn.execute("DELETE FROM signup_checkins WHERE event_id=? AND user_id=?", (event,user))
                await self.conn.execute("DELETE FROM signup_entries WHERE event_id=? AND user_id=?", (event,user))
            elif action == "checkin":
                if state.place is None:
                    raise ValueError("Сначала запишитесь на ивент.")
                if state.place > state.capacity:
                    raise ValueError("Вы в резерве. Подтвердить присутствие можно после перехода в основу.")
                await self.conn.execute("INSERT OR IGNORE INTO signup_checkins VALUES (?,?)", (event,user))
            elif action == "close":
                await self.conn.execute("UPDATE signup_events SET closed=1 WHERE id=?", (event,))
                await self.conn.execute("DELETE FROM signup_checkins WHERE event_id=?", (event,))
                await self.conn.execute("DELETE FROM signup_entries WHERE event_id=?", (event,))
            else:
                raise ValueError("Неизвестное действие.")
            return await self._state(guild,channel,event,user)

    async def listing(self, guild, channel):
        async with self.conn.execute("SELECT id,title,capacity FROM signup_events "
                                     "WHERE guild_id=? AND channel_id=? AND closed=0 ORDER BY id DESC LIMIT 20",
                                     (guild,channel)) as cursor:
            return await cursor.fetchall()
