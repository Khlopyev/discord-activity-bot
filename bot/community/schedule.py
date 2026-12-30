"""Планирование ивента. Ввод времени по ISO 8601 в зоне сервера."""

from datetime import datetime, timedelta, timezone


from ..i18n import LEGACY, UserError, t

OPTIONS = {
    "invite": "schedule.option.invite",
    "deadline": "schedule.option.deadline",
    "shifts": "schedule.option.shifts",
    "finish": "schedule.option.finish",
    "checkpoints": "schedule.option.checkpoints",
    "sessions": "schedule.option.sessions",
    "reminders": "schedule.option.reminders",
    "zones": "schedule.option.zones",
    "repeat": "schedule.option.repeat",
    "speakers": "schedule.option.speakers",
}


def localize(wall, zone):
    candidates = []
    for fold in (0, 1):
        instant = wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        if instant.astimezone(zone).replace(tzinfo=None) == wall and instant not in candidates:
            candidates.append(instant)
    if len(candidates) != 1:
        raise UserError("time.error.ambiguous")
    return candidates[0]


def parse_moment(raw, zone):
    """«2027-01-30 19:00» в зоне сервера или со смещением → момент в UTC."""
    try:
        raw = raw.strip()
        if not ("T" in raw or " " in raw):
            raise ValueError
        local = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise UserError("time.error.format") from exc
    if not 2000 <= local.year <= 2099:
        raise UserError("time.error.year")
    return localize(local, zone) if local.tzinfo is None else local.astimezone(timezone.utc)


def timetable(action, raw, zone, minutes=60, parts=4, pause=5, *, lang=LEGACY):
    if not 1 <= minutes <= 1440 or not 1 <= parts <= 16 or not 0 <= pause <= 120:
        raise UserError("schedule.error.range")
    start = parse_moment(raw, zone)

    def stamp(t):
        return f"<t:{int(t.timestamp())}:F>"

    def at(offset):
        return stamp(start + timedelta(minutes=offset))

    if action == "invite":
        return t(lang, "schedule.invite", start=at(0), timestamp=int(start.timestamp()))
    if action == "deadline":
        return t(lang, "schedule.deadline", deadline=at(-minutes), start=at(0))
    if action == "shifts":
        return "\n".join(
            t(
                lang,
                "schedule.shift",
                number=i + 1,
                start=at(1440 * i // parts),
                end=at(1440 * (i + 1) // parts),
            )
            for i in range(parts)
        )
    if action == "finish":
        return t(lang, "schedule.finish", start=at(0), end=at(minutes))
    if action == "zones":
        from zoneinfo import ZoneInfo

        return "\n".join(
            f"{z}: {start.astimezone(zone if z == str(zone) else ZoneInfo(z)):%Y-%m-%d %H:%M %Z}"
            for z in dict.fromkeys(
                (str(zone), "Europe/Moscow", "Europe/London", "America/New_York", "Asia/Tokyo")
            )
        )
    if action == "repeat":
        wall = start.astimezone(zone).replace(tzinfo=None)
        return "\n".join(
            f"{i + 1}. {stamp(start if i == 0 else localize(wall + timedelta(weeks=i), zone))}"
            for i in range(parts)
        )
    if action == "reminders":
        return "\n".join(
            t(lang, "schedule.reminder", label=label, time=at(-delta))
            for label, delta in (
                (t(lang, "schedule.day"), 1440),
                (t(lang, "schedule.hour"), 60),
                (t(lang, "schedule.minutes"), 10),
            )
        )
    if action == "sessions":
        return "\n".join(
            t(
                lang,
                "schedule.round",
                number=i + 1,
                start=at(i * (minutes + pause)),
                end=at(i * (minutes + pause) + minutes),
            )
            for i in range(parts)
        )
    if action not in ("checkpoints", "speakers"):
        raise UserError("schedule.error.mode")
    if parts > minutes:
        raise UserError("schedule.error.short")
    boundaries = [minutes * i // parts for i in range(parts + 1)]
    if action == "speakers":
        return "\n".join(
            t(lang, "schedule.speaker", number=i + 1, start=at(boundaries[i]), end=at(boundaries[i + 1]))
            for i in range(parts)
        )
    return "\n".join(f"{i}/{parts}: {at(offset)}" for i, offset in enumerate(boundaries))
