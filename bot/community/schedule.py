"""Планирование ивента. Ввод времени по ISO 8601 в зоне сервера."""

from datetime import datetime, timedelta, timezone

OPTIONS = {
    "invite": "Время для приглашения", "deadline": "Дедлайн регистрации",
    "shifts": "Дежурства на сутки", "finish": "Время окончания",
    "checkpoints": "Контрольные точки", "sessions": "Раунды с перерывами",
    "reminders": "План напоминаний", "zones": "Время в разных зонах",
    "repeat": "Еженедельные встречи", "speakers": "Слоты выступающих",
}


def localize(wall, zone):
    candidates = []
    for fold in (0,1):
        instant = wall.replace(tzinfo=zone,fold=fold).astimezone(timezone.utc)
        if instant.astimezone(zone).replace(tzinfo=None) == wall and instant not in candidates:
            candidates.append(instant)
    if len(candidates) != 1:
        raise ValueError("Это время пропущено или неоднозначно при переводе часов. Укажите смещение, например +03:00.")
    return candidates[0]


def parse_moment(raw, zone):
    """«2027-01-30 19:00» в зоне сервера или со смещением → момент в UTC."""
    try:
        if not ("T" in raw or " " in raw):
            raise ValueError
        local = datetime.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValueError("Введите дату и время: 2027-01-30 19:00, при необходимости со смещением.") from exc
    if not 2000 <= local.year <= 2099:
        raise ValueError("Допустимы 2000–2099 гг., 1–1440 минут, 1–16 частей и перерывы до 120 минут.")
    return localize(local,zone) if local.tzinfo is None else local.astimezone(timezone.utc)


def timetable(action, raw, zone, minutes=60, parts=4, pause=5):
    if not 1 <= minutes <= 1440 or not 1 <= parts <= 16 or not 0 <= pause <= 120:
        raise ValueError("Допустимы 2000–2099 гг., 1–1440 минут, 1–16 частей и перерывы до 120 минут.")
    start = parse_moment(raw, zone)
    def stamp(t):
        return f"<t:{int(t.timestamp())}:F>"
    def at(offset):
        return stamp(start + timedelta(minutes=offset))
    if action == "invite":
        return f"Начало: {at(0)} · <t:{int(start.timestamp())}:R>"
    if action == "deadline":
        return f"Регистрация до {at(-minutes)}\nНачало: {at(0)}"
    if action == "shifts":
        return "\n".join(f"Дежурство {i+1}: {at(1440*i//parts)} → {at(1440*(i+1)//parts)}" for i in range(parts))
    if action == "finish":
        return f"Старт: {at(0)}\nФиниш: {at(minutes)}"
    if action == "zones":
        from zoneinfo import ZoneInfo
        return "\n".join(f"{z}: {start.astimezone(ZoneInfo(z)):%d.%m %H:%M %Z}" for z in
                         dict.fromkeys((str(zone),"Europe/Moscow","Europe/London","America/New_York","Asia/Tokyo")))
    if action == "repeat":
        wall = start.astimezone(zone).replace(tzinfo=None)
        return "\n".join(f"{i+1}. {stamp(start if i == 0 else localize(wall + timedelta(weeks=i),zone))}" for i in range(parts))
    if action == "reminders":
        return "\n".join(f"За {label}: {at(-delta)}" for label,delta in (("сутки",1440),("час",60),("10 минут",10)))
    if action == "sessions":
        return "\n".join(f"Раунд {i+1}: {at(i*(minutes+pause))} → {at(i*(minutes+pause)+minutes)}" for i in range(parts))
    if action not in ("checkpoints","speakers"):
        raise ValueError("Неизвестный план")
    if parts > minutes:
        raise ValueError("Каждой части нужна хотя бы минута.")
    boundaries = [minutes*i//parts for i in range(parts+1)]
    if action == "speakers":
        return "\n".join(f"Спикер {i+1}: {at(boundaries[i])} → {at(boundaries[i+1])}" for i in range(parts))
    return "\n".join(f"{i}/{parts}: {at(offset)}" for i,offset in enumerate(boundaries))
