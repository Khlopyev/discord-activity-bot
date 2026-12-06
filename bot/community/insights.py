"""Личная аналитика за 28 завершённых суток, включая дни без записей."""

from datetime import timedelta
from statistics import median

OPTIONS = {
    "summary": "Итоги 28 дней", "rhythm": "Ритм по дням недели",
    "streak": "Текущая серия", "record": "Рекордная серия",
    "absence": "Самый длинный перерыв", "comeback": "Возвращение после перерыва",
    "messages": "Рекорд сообщений за день", "voice": "Рекорд войса за день",
    "typical": "Типичный активный день", "split": "Текст, войс или оба",
    "weekend": "Будни и выходные", "weeks": "Динамика за четыре недели",
    "milestone": "Когда достигнута половина активности", "consistency": "Регулярность по неделям",
    "focus": "Концентрация в трёх днях", "calendar": "Календарь активности",
}


def insight(action, today, series):
    days = [today - timedelta(days=n) for n in range(28, 0, -1)]
    points = [series.get(d.isoformat()) for d in days]
    msgs = [p.message_count if p else 0 for p in points]
    voice = [p.voice_seconds if p else 0 for p in points]
    active = [bool(m or v) for m, v in zip(msgs, voice)]
    if not any(active):
        return "За последние 28 завершённых суток нет записей."
    count = sum(active)
    def totals(indices):
        indices = list(indices)
        return f"{sum(msgs[i] for i in indices)} сообщ. · {sum(voice[i] for i in indices) // 60} мин"
    def span(i, j):
        return f"{days[i]:%d.%m}–{days[j]:%d.%m}"
    runs = []
    for i, flag in enumerate(active):
        if not i or flag != active[i - 1]:
            runs.append([flag, i, i])
        else:
            runs[-1][2] = i
    if action == "summary":
        return f"{span(0, 27)} · {count}/28 активных дней\n{totals(range(28))}"
    if action == "rhythm":
        return "\n".join(f"{name}: {totals(i for i,d in enumerate(days) if d.weekday() == n)}"
                         for n, name in enumerate(("Пн","Вт","Ср","Чт","Пт","Сб","Вс")))
    if action == "streak":
        return f"На вчерашний день подряд: {28 - runs[-1][1] if active[-1] else 0} дн."
    if action in ("record", "absence", "comeback"):
        eligible = [(j-i+1,i,j) for flag,i,j in runs if flag == (action == "record")
                    and (action != "comeback" or (i > 0 and j < 27))]
        if not eligible:
            return "В этом окне такого периода нет."
        length, start, end = max(eligible)
        if action == "comeback":
            return f"После {length} дн. перерыва: {days[end+1]:%d.%m} · {totals([end+1])}"
        return f"{length} дн. · {span(start,end)}"
    if action in ("voice", "messages"):
        values = voice if action == "voice" else msgs
        if not max(values):
            return "По этой метрике записей нет."
        i = values.index(max(values))
        return f"{days[i]:%d.%m} · {values[i] // 60 if action == 'voice' else values[i]} {'мин' if action == 'voice' else 'сообщ.'}"
    if action == "typical":
        return (f"Медиана по {count} активным дням: "
                f"{median(m for m,a in zip(msgs,active) if a):g} сообщ. · "
                f"{median(v for v,a in zip(voice,active) if a) / 60:.1f} мин")
    if action == "split":
        both = sum(bool(m and v) for m,v in zip(msgs,voice))
        return f"Только текст: {sum(map(bool,msgs))-both} дн. · только войс: {sum(map(bool,voice))-both} дн. · оба: {both} дн."
    if action == "weekend":
        return "\n".join(f"{name}: {totals(i for i,d in enumerate(days) if (d.weekday() >= 5) == weekend)}"
                         for weekend,name in [(False,"Будни (20 дней)"),(True,"Выходные (8 дней)")])
    if action in ("weeks","consistency","calendar"):
        rows = []
        for i in range(0,28,7):
            if action == "calendar":
                value = "".join("●" if a else "·" for a in active[i:i+7])
            elif action == "consistency":
                value = f"{sum(active[i:i+7])}/7 активных дней"
            else:
                value = totals(range(i,i+7))
            rows.append(f"{span(i,i+6)}  {value}")
        return "\n".join(rows)
    rows = []
    for label,values in (("Текст",msgs),("Войс",voice)):
        total = sum(values)
        if total == 0:
            rows.append(f"{label}: нет данных")
        elif action == "focus":
            rows.append(f"{label}: {sum(sorted(values,reverse=True)[:3])*100/total:.0f}% за три самых активных дня")
        elif action == "milestone":
            cumulative = 0
            for i,value in enumerate(values):
                cumulative += value
                if cumulative * 2 >= total:
                    rows.append(f"{label}: половина объёма набрана к {days[i]:%d.%m}")
                    break
        else:
            raise ValueError("Неизвестный отчёт")
    return "\n".join(rows)
