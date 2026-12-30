"""Жеребьёвки без хранения состава. Имена разделяются запятыми."""

from random import SystemRandom
from itertools import combinations
from math import ceil, log2

from ..i18n import LEGACY, UserError, t

OPTIONS = {
    "teams": "draw.option.teams",
    "pairs": "draw.option.pairs",
    "feedback": "draw.option.feedback",
    "captains": "draw.option.captains",
    "order": "draw.option.order",
    "reserves": "draw.option.reserves",
    "bracket": "draw.option.bracket",
    "league": "draw.option.league",
    "partners": "draw.option.partners",
    "relay": "draw.option.relay",
    "draft": "draw.option.draft",
    "seed": "draw.option.seed",
}


def tournament(action, raw, size=2, rng=None, *, lang=LEGACY):
    rng = rng or SystemRandom()
    names = [name.strip() for name in raw.split(",")]
    if not 2 <= len(names) <= 16 or any(not name or len(name) > 32 for name in names):
        raise UserError("draw.error.names")
    if len(set(n.casefold() for n in names)) != len(names):
        raise UserError("draw.error.duplicate")
    n = len(names)
    if action in ("teams", "captains", "reserves", "relay", "draft") and not 1 <= size <= n:
        raise UserError("draw.error.size")
    if action == "reserves" and size == n:
        raise UserError("draw.error.reserve")
    if action == "seed":
        byes = 2 ** ceil(log2(n)) - n
        playing = names[byes:]
        matches = [f"{playing[i]} vs {playing[-i - 1]}" for i in range(len(playing) // 2)]
        if byes:
            matches.append(t(lang, "draw.seed", names=", ".join(names[:byes])))
        return "\n".join(matches)
    rng.shuffle(names)
    if action == "order":
        return "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1))
    if action == "captains":
        return t(lang, "draw.captains", names=", ".join(names[:size]))
    if action == "reserves":
        return t(lang, "draw.main", names=", ".join(names[:size])) + t(
            lang, "draw.reserve", names=", ".join(names[size:])
        )
    if action == "teams":
        groups = [names[i::size] for i in range(size)]
    elif action == "feedback":
        return "\n".join(
            t(lang, "draw.review", reviewer=name, player=names[(i + 1) % n]) for i, name in enumerate(names)
        )
    elif action == "pairs":
        pairs = [f"{i // 2 + 1}. {names[i]}, {names[i+1]}" for i in range(0, n-1, 2)]
        if n % 2:
            pairs.append(t(lang, "draw.unpaired", name=names[-1]))
        return "\n".join(pairs)
    elif action == "draft":
        if size == n:
            raise UserError("draw.error.draft")
        captains = names[:size]
        order = captains + captains[::-1]
        picks = [order[i % len(order)] for i in range(n - size)]
        return (
            t(lang, "draw.captains", names=", ".join(captains))
            + t(lang, "draw.pool", names=", ".join(names[size:]))
            + t(lang, "draw.order", names=" → ".join(picks))
        )
    elif action == "relay":
        return "\n".join(
            t(lang, "draw.stage", number=i + 1, names=", ".join(names[i::size])) for i in range(size)
        )
    elif action == "partners":
        return "\n".join(f"{a} + {b}" for a, b in combinations(names, 2))
    elif action == "bracket":
        byes = 2 ** ceil(log2(n)) - n
        first = [f"{a} vs {b}" for a, b in zip(names[byes::2], names[byes + 1 :: 2])]
        return "\n".join(first + ([t(lang, "draw.bye", names=", ".join(names[:byes]))] if byes else []))
    elif action == "league":
        rotation = names + ([None] if n % 2 else [])
        rows = []
        for round_no in range(len(rotation) - 1):
            matches = [
                f"{a} vs {b}"
                for a, b in zip(rotation[: len(rotation) // 2], reversed(rotation))
                if a is not None and b is not None
            ]
            rows.append(t(lang, "draw.round", number=round_no + 1, names=" / ".join(matches)))
            rotation = [rotation[0], rotation[-1], *rotation[1:-1]]
        return "\n".join(rows)
    else:
        raise UserError("draw.error.mode")
    return "\n".join(f"{i}. " + ", ".join(g) for i, g in enumerate(groups, 1))
