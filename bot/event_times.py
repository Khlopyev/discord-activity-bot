"""Подбор времени по историческому распределению активности."""


def event_slots(grid: dict[tuple[int, int], float], hours: int) -> list[tuple[int, int]]:
    """До трёх вариантов в разные дни. Учитываем переход через полночь."""
    if hours not in (1, 2, 3):
        raise ValueError("Длительность должна быть от 1 до 3 часов")
    candidates = []
    for day in range(7):
        choices = []
        for hour in range(24):
            scores = []
            for offset in range(hours):
                slot = (day * 24 + hour + offset) % 168
                scores.append(grid.get(divmod(slot, 24), 0))
            if min(scores) > 0:
                choices.append((sum(scores), -hour))
        if choices:
            score, negative_hour = max(choices)
            candidates.append((-score, day, -negative_hour))
    return [(day, hour) for _, day, hour in sorted(candidates)[:3]]
