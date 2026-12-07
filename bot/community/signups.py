"""Очередь FIFO. Первые capacity записей образуют основной состав.

Кроме записи участник может ответить «возможно» или «не иду». Такие ответы
места не занимают и хранятся отдельно, в порядке ответа.
"""

import asyncio
from collections import defaultdict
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
    closed INTEGER NOT NULL DEFAULT 0,
    description TEXT,
    starts_at INTEGER,
    duration INTEGER,
    location TEXT,
    image TEXT,
    message_id INTEGER,
    hidden INTEGER NOT NULL DEFAULT 0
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
CREATE TABLE IF NOT EXISTS signup_replies (
    ticket INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    answer TEXT NOT NULL CHECK (answer IN ('maybe', 'no')),
    UNIQUE(event_id, user_id)
);
CREATE INDEX IF NOT EXISTS signup_reply_order ON signup_replies(event_id, ticket);
"""

# Колонки, которых нет в базах, созданных до карточек ивентов.
# hidden у старых ивентов — 1: их создавали с обещанием, что состав видит
# только организатор, и публиковать его задним числом нельзя.
MIGRATIONS = {
    "description": "TEXT",
    "starts_at": "INTEGER",
    "duration": "INTEGER",
    "location": "TEXT",
    "image": "TEXT",
    "message_id": "INTEGER",
    "hidden": "INTEGER NOT NULL DEFAULT 1",
}

# Поля, которые организатор задаёт при создании и может менять потом.
DETAILS = ("title", "capacity", "description", "starts_at", "duration", "location", "image", "hidden")

# Карточка — один embed, а у Discord лимит 6000 символов на embed целиком.
LIMITS = {"title": 100, "description": 1500, "location": 200, "image": 40}


async def migrate(conn):
    """Довести схему существующей базы до текущей. Повторный вызов ничего не меняет.

    Сначала колонки, потом схема целиком: в старой базе CREATE TABLE IF NOT
    EXISTS для signup_events пропускается, а индексы новых таблиц создаются.
    """
    async with conn.execute("PRAGMA table_info(signup_events)") as cursor:
        present = {row[1] for row in await cursor.fetchall()}
    if present:
        for column, kind in MIGRATIONS.items():
            if column not in present:
                await conn.execute(f"ALTER TABLE signup_events ADD COLUMN {column} {kind}")
    await conn.executescript(SCHEMA)
    await conn.commit()


def clean_details(details):
    """Проверить и нормализовать поля ивента. Пустая строка очищает поле."""
    result = {}
    for key, value in details.items():
        if key not in DETAILS:
            raise ValueError(f"Неизвестное поле: {key}")
        if isinstance(value, str):
            value = value.strip() or None
            limit = LIMITS.get(key, 200)
            if value is not None and len(value) > limit:
                raise ValueError(f"Слишком длинное значение: не больше {limit} символов.")
        result[key] = value
    if "title" in result and not result["title"]:
        raise ValueError("Введите название до 100 символов и от 1 до 100 мест.")
    if "capacity" in result and not 1 <= result["capacity"] <= 100:
        raise ValueError("Введите название до 100 символов и от 1 до 100 мест.")
    if result.get("duration") is not None and not 1 <= result["duration"] <= 1440:
        raise ValueError("Длительность — от 1 до 1440 минут.")
    if "hidden" in result:
        result["hidden"] = int(bool(result["hidden"]))
    return result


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
    answer: str | None = None
    maybe_users: tuple[int, ...] = ()
    no_users: tuple[int, ...] = ()
    description: str | None = None
    starts_at: int | None = None
    duration: int | None = None
    location: str | None = None
    image: str | None = None
    message_id: int | None = None
    hidden: bool = False

    @property
    def main(self):
        return self.users[:self.capacity]

    @property
    def reserve(self):
        return self.users[self.capacity:]

    def teams(self, count: int, ready_only: bool = True):
        if self.closed:
            raise ValueError("Ивент закрыт.")
        players = self.ready_users if ready_only else self.main
        if not 2 <= count <= len(players):
            raise ValueError(f"Доступно игроков: {len(players)}. Для каждой команды нужен хотя бы один игрок.")
        # Стабильный порядок: повторный вызов для того же состава воспроизводим.
        order = sorted(players, key=lambda uid: sha256(f"{self.event_id}:{uid}".encode()).digest())
        return [order[i::count] for i in range(count)]

    def position(self):
        if self.place is None:
            if self.answer == "maybe":
                return "Вы ответили «возможно». Место за вами не закреплено."
            if self.answer == "no":
                return "Вы отметили, что не придёте."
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
        # Перерисовка карточки: чтение состава и правка сообщения идут под одной
        # блокировкой ивента, иначе поздняя правка может вернуть старый состав.
        self.card_locks = defaultdict(asyncio.Lock)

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

    async def create(self, guild, channel, request, title, capacity, **details):
        # hidden всегда пишется явно: в мигрированной базе у колонки умолчание 1.
        fields = clean_details({"title": title, "capacity": capacity, "hidden": False, **details})
        names = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        async with self.transaction():
            # Имена колонок — только из DETAILS, значения идут параметрами.
            async with self.conn.execute(
                f"""INSERT INTO signup_events(request_id,guild_id,channel_id,{names})
                   VALUES (?,?,?,{marks}) ON CONFLICT(request_id) DO UPDATE SET request_id=excluded.request_id
                   WHERE guild_id=excluded.guild_id AND channel_id=excluded.channel_id RETURNING id""",
                (request, guild, channel, *fields.values()),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                raise ValueError("Не удалось создать запись в этом канале.")
            return await self._state(guild, channel, row[0], roster=True)

    async def edit(self, guild, channel, event, **details):
        fields = clean_details(details)
        async with self.transaction():
            state = await self._state(guild, channel, event)
            if state.closed:
                raise ValueError("Запись на этот ивент закрыта.")
            if fields:
                assignments = ", ".join(f"{name}=?" for name in fields)
                await self.conn.execute(f"UPDATE signup_events SET {assignments} WHERE id=?",
                                        (*fields.values(), event))
            return await self._state(guild, channel, event, roster=True)

    async def set_message(self, guild, channel, event, message_id):
        async with self.transaction():
            await self._state(guild, channel, event)
            await self.conn.execute("UPDATE signup_events SET message_id=? WHERE id=?", (message_id, event))

    async def _state(self, guild, channel, event, user=None, roster=False):
        async with self.conn.execute(
            """SELECT title,capacity,closed,
                      (SELECT COUNT(*) FROM signup_entries WHERE event_id=e.id),
                      (SELECT COUNT(*) FROM signup_entries WHERE event_id=e.id AND ticket <=
                          (SELECT ticket FROM signup_entries WHERE event_id=e.id AND user_id=?)),
                      EXISTS (SELECT 1 FROM signup_checkins WHERE event_id=e.id AND user_id=?),
                      (SELECT answer FROM signup_replies WHERE event_id=e.id AND user_id=?),
                      description,starts_at,duration,location,image,message_id,hidden
               FROM signup_events AS e WHERE guild_id=? AND channel_id=? AND id=?""",
            (user,user,user,guild,channel,event),
        ) as cursor:
            row = await cursor.fetchone()
        if row is None:
            raise ValueError("Такого ивента в этом канале нет.")
        users = ready_users = maybe_users = no_users = ()
        if roster:
            async with self.conn.execute("SELECT s.user_id, c.user_id IS NOT NULL FROM signup_entries s "
                                         "LEFT JOIN signup_checkins c USING (event_id,user_id) "
                                         "WHERE s.event_id=? ORDER BY s.ticket",
                                         (event,)) as cursor:
                entries = await cursor.fetchall()
            users = tuple(entry[0] for entry in entries)
            ready_users = tuple(uid for uid, ready in entries[:row[1]] if ready)
            async with self.conn.execute("SELECT user_id, answer FROM signup_replies "
                                         "WHERE event_id=? ORDER BY ticket", (event,)) as cursor:
                replies = await cursor.fetchall()
            maybe_users = tuple(uid for uid, answer in replies if answer == "maybe")
            no_users = tuple(uid for uid, answer in replies if answer == "no")
        return Signup(event, row[0], row[1], bool(row[2]), row[3], row[4] or None, users, bool(row[5]),
                      ready_users, row[6], maybe_users, no_users,
                      row[7], row[8], row[9], row[10], row[11], row[12], bool(row[13]))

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
                await self.conn.execute("DELETE FROM signup_replies WHERE event_id=? AND user_id=?", (event,user))
                await self.conn.execute("INSERT INTO signup_entries(event_id,user_id) VALUES (?,?) "
                                        "ON CONFLICT(event_id,user_id) DO NOTHING", (event,user))
            elif action in ("leave", "maybe", "no"):
                await self.conn.execute("DELETE FROM signup_checkins WHERE event_id=? AND user_id=?", (event,user))
                await self.conn.execute("DELETE FROM signup_entries WHERE event_id=? AND user_id=?", (event,user))
                if action == "leave":
                    await self.conn.execute("DELETE FROM signup_replies WHERE event_id=? AND user_id=?",
                                            (event,user))
                elif state.answer != action:
                    # Новый ответ встаёт в конец своего списка; повторный клик порядок не меняет.
                    await self.conn.execute("DELETE FROM signup_replies WHERE event_id=? AND user_id=?",
                                            (event,user))
                    await self.conn.execute("INSERT INTO signup_replies(event_id,user_id,answer) VALUES (?,?,?)",
                                            (event,user,action))
            elif action == "checkin":
                if state.place is None:
                    raise ValueError("Сначала запишитесь на ивент.")
                if state.place > state.capacity:
                    raise ValueError("Вы в резерве. Подтвердить присутствие можно после перехода в основу.")
                await self.conn.execute("INSERT OR IGNORE INTO signup_checkins VALUES (?,?)", (event,user))
            elif action == "close":
                await self.conn.execute("UPDATE signup_events SET closed=1 WHERE id=?", (event,))
                for table in ("signup_checkins", "signup_entries", "signup_replies"):
                    await self.conn.execute(f"DELETE FROM {table} WHERE event_id=?", (event,))
            else:
                raise ValueError("Неизвестное действие.")
            return await self._state(guild,channel,event,user)

    async def listing(self, guild, channel):
        async with self.conn.execute("SELECT id,title,capacity FROM signup_events "
                                     "WHERE guild_id=? AND channel_id=? AND closed=0 ORDER BY id DESC LIMIT 20",
                                     (guild,channel)) as cursor:
            return await cursor.fetchall()
