"""Личная аналитика за 28 завершённых суток, включая дни без записей."""

from datetime import timedelta
from statistics import median

from ..i18n import LEGACY, UserError, t, weekday_labels

OPTIONS = {
    "summary": "insight.option.summary",
    "rhythm": "insight.option.rhythm",
    "streak": "insight.option.streak",
    "record": "insight.option.record",
    "absence": "insight.option.absence",
    "comeback": "insight.option.comeback",
    "messages": "insight.option.messages",
    "voice": "insight.option.voice",
    "typical": "insight.option.typical",
    "split": "insight.option.split",
    "weekend": "insight.option.weekend",
    "weeks": "insight.option.weeks",
    "milestone": "insight.option.milestone",
    "consistency": "insight.option.consistency",
    "focus": "insight.option.focus",
    "calendar": "insight.option.calendar",
}


def insight(action, today, series, *, lang=LEGACY):
    days = [today - timedelta(days=n) for n in range(28, 0, -1)]
    points = [series.get(d.isoformat()) for d in days]
    msgs = [p.message_count if p else 0 for p in points]
    voice = [p.voice_seconds if p else 0 for p in points]
    active = [bool(m or v) for m, v in zip(msgs, voice)]
    if not any(active):
        return t(lang, "insight.empty")
    count = sum(active)

    def totals(indices):
        indices = list(indices)
        return t(
            lang,
            "insight.totals",
            messages=sum((msgs[i] for i in indices)),
            minutes=sum((voice[i] for i in indices)) // 60,
        )

    def span(i, j):
        return t(lang, "insight.span", start=days[i], end=days[j])

    runs = []
    for i, flag in enumerate(active):
        if not i or flag != active[i - 1]:
            runs.append([flag, i, i])
        else:
            runs[-1][2] = i
    if action == "summary":
        return t(lang, "insight.summary", span=span(0, 27), count=count, totals=totals(range(28)))
    if action == "rhythm":
        return "\n".join(
            f"{name}: {totals(i for i, d in enumerate(days) if d.weekday() == n)}"
            for n, name in enumerate(weekday_labels(lang))
        )
    if action == "streak":
        return t(lang, "insight.streak", days=28 - runs[-1][1] if active[-1] else 0)
    if action in ("record", "absence", "comeback"):
        eligible = [
            (j - i + 1, i, j)
            for flag, i, j in runs
            if flag == (action == "record") and (action != "comeback" or (i > 0 and j < 27))
        ]
        if not eligible:
            return t(lang, "insight.missing")
        length, start, end = max(eligible)
        if action == "comeback":
            return t(lang, "insight.comeback", length=length, day=days[end + 1], totals=totals([end + 1]))
        return t(lang, "insight.run", days=length, span=span(start, end))
    if action in ("voice", "messages"):
        values = voice if action == "voice" else msgs
        if not max(values):
            return t(lang, "insight.none")
        i = values.index(max(values))
        return t(
            lang,
            "insight.best",
            day=days[i],
            value=values[i] // 60 if action == "voice" else values[i],
            unit=t(lang, "insight.minutes" if action == "voice" else "insight.messages"),
        )
    if action == "typical":
        return t(
            lang,
            "insight.typical",
            count=count,
            messages=median((m for m, a in zip(msgs, active) if a)),
            minutes=median((v for v, a in zip(voice, active) if a)) / 60,
        )
    if action == "split":
        both = sum(bool(m and v) for m, v in zip(msgs, voice))
        return t(
            lang,
            "insight.split",
            text=sum(map(bool, msgs)) - both,
            voice=sum(map(bool, voice)) - both,
            both=both,
        )
    if action == "weekend":
        return "\n".join(
            f"{name}: {totals(i for i, d in enumerate(days) if (d.weekday() >= 5) == weekend)}"
            for weekend, name in [(False, t(lang, "insight.weekdays")), (True, t(lang, "insight.weekend"))]
        )
    if action in ("weeks", "consistency", "calendar"):
        rows = []
        for i in range(0, 28, 7):
            if action == "calendar":
                value = "".join("●" if a else "·" for a in active[i : i + 7])
            elif action == "consistency":
                value = t(lang, "insight.consistency", count=sum(active[i : i + 7]))
            else:
                value = totals(range(i, i + 7))
            rows.append(f"{span(i, i + 6)}  {value}")
        return "\n".join(rows)
    rows = []
    for label, values in ((t(lang, "insight.text"), msgs), (t(lang, "insight.voice"), voice)):
        total = sum(values)
        if total == 0:
            rows.append(t(lang, "insight.no_data", label=label))
        elif action == "focus":
            rows.append(
                t(
                    lang,
                    "insight.focus",
                    label=label,
                    percent=sum(sorted(values, reverse=True)[:3]) * 100 / total,
                )
            )
        elif action == "milestone":
            cumulative = 0
            for i, value in enumerate(values):
                cumulative += value
                if cumulative * 2 >= total:
                    rows.append(t(lang, "insight.milestone", label=label, day=days[i]))
                    break
        else:
            raise UserError("insight.error")
    return "\n".join(rows)
