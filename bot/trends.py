"""Подсчёт активности за семь завершённых локальных суток."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping, Protocol


class ActivityPoint(Protocol):
    @property
    def message_count(self) -> int: ...

    @property
    def voice_seconds(self) -> int: ...


@dataclass(frozen=True)
class Week:
    start: date
    end: date
    messages: int
    voice: int
    active_days: int


def completed_week(end: date, series: Mapping[str, ActivityPoint]) -> Week:
    start = end - timedelta(days=6)
    messages = voice = active_days = 0
    for offset in range(7):
        point = series.get((start + timedelta(days=offset)).isoformat())
        if point is not None:
            messages += point.message_count
            voice += point.voice_seconds
            active_days += int(bool(point.message_count or point.voice_seconds))
    return Week(start, end, messages, voice, active_days)
