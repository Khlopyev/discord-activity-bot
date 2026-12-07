"""Жеребьёвки без хранения состава. Имена разделяются запятыми."""

from random import SystemRandom
from itertools import combinations
from math import ceil, log2

OPTIONS = {
    "teams": "Сбалансировать размеры команд", "pairs": "Случайные пары",
    "feedback": "Круг взаимного ревью", "captains": "Выбрать капитанов",
    "order": "Порядок выступлений", "reserves": "Основа и резерв",
    "bracket": "Сетка на выбывание", "league": "Круговой турнир",
    "partners": "Все уникальные пары", "relay": "Эстафета по этапам",
    "draft": "Змейка выбора игроков", "seed": "Посев сильный против слабого",
}


def tournament(action, raw, size=2, rng=None):
    rng = rng or SystemRandom()
    names = [name.strip() for name in raw.split(",")]
    if not 2 <= len(names) <= 16 or any(not name or len(name)>32 for name in names):
        raise ValueError("Укажите 2–16 имён через запятую, каждое до 32 символов.")
    if len(set(n.casefold() for n in names)) != len(names):
        raise ValueError("Имена повторяются. Для тёзок добавьте отличительный знак.")
    n = len(names)
    if action in ("teams","captains","reserves","relay","draft") and not 1 <= size <= n:
        raise ValueError("Число должно быть от 1 до количества участников.")
    if action == "reserves" and size == n:
        raise ValueError("Оставьте хотя бы одно место в резерве.")
    if action == "seed":
        byes = 2**ceil(log2(n)) - n
        playing = names[byes:]
        matches = [f"{playing[i]} vs {playing[-i-1]}" for i in range(len(playing)//2)]
        if byes:
            matches.append("Проход дальше по посеву: " + ", ".join(names[:byes]))
        return "\n".join(matches)
    rng.shuffle(names)
    if action == "order":
        return "\n".join(f"{i}. {name}" for i,name in enumerate(names,1))
    if action == "captains":
        return "Капитаны: " + ", ".join(names[:size])
    if action == "reserves":
        return "Основа: " + ", ".join(names[:size]) + "\nРезерв: " + ", ".join(names[size:])
    if action == "teams":
        groups = [names[i::size] for i in range(size)]
    elif action == "feedback":
        return "\n".join(f"{name} проверяет {names[(i+1)%n]}" for i,name in enumerate(names))
    elif action == "pairs":
        groups = [names[i:i+2] for i in range(0,n,2)]
    elif action == "draft":
        if size == n:
            raise ValueError("Для драфта нужен хотя бы один игрок помимо капитанов.")
        captains = names[:size]
        order = captains + captains[::-1]
        picks = [order[i % len(order)] for i in range(n-size)]
        return ("Капитаны: " + ", ".join(captains) + "\nПул игроков: " + ", ".join(names[size:])
                + "\nПорядок выбора: " + " → ".join(picks))
    elif action == "relay":
        return "\n".join(f"Этап {i+1}: " + ", ".join(names[i::size]) for i in range(size))
    elif action == "partners":
        return "\n".join(f"{a} + {b}" for a,b in combinations(names,2))
    elif action == "bracket":
        byes = 2**ceil(log2(n)) - n
        first = [f"{a} vs {b}" for a,b in zip(names[byes::2],names[byes+1::2])]
        return "\n".join(first + ([f"Проход дальше: {', '.join(names[:byes])}"] if byes else []))
    elif action == "league":
        rotation = names + ([None] if n%2 else [])
        rows = []
        for round_no in range(len(rotation)-1):
            matches = [f"{a} vs {b}" for a,b in zip(rotation[:len(rotation)//2],reversed(rotation))
                       if a is not None and b is not None]
            rows.append(f"Тур {round_no+1}: " + " / ".join(matches))
            rotation = [rotation[0], rotation[-1], *rotation[1:-1]]
        return "\n".join(rows)
    else:
        raise ValueError("Неизвестная жеребьёвка")
    return "\n".join(f"{i}. " + ", ".join(g) for i,g in enumerate(groups,1))
