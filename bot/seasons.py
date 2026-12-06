"""Календарные сезоны и задания на данных суточной статистики."""

from datetime import date, timedelta
from math import isqrt


def season_bounds(today: date, previous: bool = False) -> tuple[date, date]:
    """Границы календарного месяца. Конец не входит в интервал."""
    first = today.replace(day=1)
    if previous:
        return (first - timedelta(days=1)).replace(day=1), first
    return first, (first + timedelta(days=32)).replace(day=1)


def level_progress(xp: int) -> tuple[int, int, int]:
    """Пороги уровней 1, 2, 3... равны 0, 100, 300... XP."""
    level = (1 + isqrt(1 + 8 * (xp // 100))) // 2
    return level, xp - 50 * level * (level - 1), 100 * level


# Обе команды используют одну формулу. Сначала применяем лимиты за сутки,
# затем суммируем опыт. Голосовые минуты округляются вниз.
def season_query(personal: bool) -> str:
    participant = "AND s.user_id = :user" if personal else ""
    return f"""
        SELECT s.user_id,
               SUM(2 * MIN(s.message_count, 30)
                   + MIN(s.voice_seconds / 60, 60)) AS xp
        FROM daily_activity_summary AS s
        WHERE s.guild_id = :guild AND s.date >= :start AND s.date < :end
          {participant}
          AND NOT EXISTS (SELECT 1 FROM optouts AS o
                          WHERE o.guild_id = s.guild_id AND o.user_id = s.user_id)
          AND NOT EXISTS (SELECT 1 FROM users AS u
                          WHERE u.user_id = s.user_id AND u.is_bot = 1)
        GROUP BY s.user_id
        HAVING xp > 0
        ORDER BY xp DESC, s.user_id
        LIMIT 10
    """
