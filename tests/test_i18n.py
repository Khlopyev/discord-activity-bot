"""Каталоги русского и английского: полнота, формы, лимиты Discord и правила текста."""

import ast
import re
import string
from pathlib import Path

import discord
import pytest
from discord import app_commands

from bot.cogs.signups import SignupCommands
from bot.i18n import CATALOGS, Translator, UserError, error_text, lang_of, plural, t
from bot.i18n import ru

ROOT = Path(__file__).resolve().parent.parent


def placeholders(message):
    texts = message.values() if isinstance(message, dict) else [message]
    return {name for text in texts for _, name, _, _ in string.Formatter().parse(text) if name}


def test_catalogs_have_same_keys_and_placeholders():
    assert CATALOGS["ru"].keys() == CATALOGS["en"].keys()
    for key in CATALOGS["ru"]:
        assert placeholders(CATALOGS["ru"][key]) == placeholders(CATALOGS["en"][key]), key


def used_keys():
    """Ключи, которые код передаёт в t(), UserError() или _reply() строковым литералом."""
    keys = set()
    for path in (ROOT / "bot").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                for arg in node.args:
                    if (isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                            and re.fullmatch(r"(signup|time)\.[a-z_.]+", arg.value)):
                        keys.add(arg.value)
    return keys


def test_every_used_key_is_translated():
    keys = used_keys()
    assert len(keys) > 40
    for lang, catalog in CATALOGS.items():
        assert not keys - catalog.keys(), lang
    # Кнопки собираются из действия: signup.button.<action>.
    for action in ("join", "maybe", "no", "checkin", "status", "leave"):
        assert f"signup.button.{action}" in CATALOGS["en"]


@pytest.mark.parametrize("n,form", [(1, "one"), (2, "few"), (4, "few"), (5, "many"), (11, "many"),
                                    (12, "many"), (14, "many"), (21, "one"), (22, "few"), (25, "many"),
                                    (101, "one"), (111, "many"), (0, "many")])
def test_russian_plural_forms(n, form):
    assert plural("ru", n, {"one": "one", "few": "few", "many": "many"}) == form


def test_english_plural_and_language_detection():
    assert [plural("en", n, {"one": "item", "other": "items"}) for n in (0, 1, 2)] == ["items", "item", "items"]
    assert lang_of(discord.Locale.russian) == "ru"
    assert lang_of("ru") == "ru"
    assert lang_of(discord.Locale.american_english) == "en"
    assert lang_of(discord.Locale.ukrainian) == "en"
    assert lang_of(None) == "en"


def test_user_error_renders_in_each_language():
    error = UserError("signup.error.players", count=1)
    assert isinstance(error, ValueError)
    assert error_text("en", error) == "Players available: 1. Each team needs at least one player."
    assert str(error).startswith("Доступно игроков: 1.")
    assert error_text("ru", ValueError("plain")) == "plain"
    # Неизвестный язык откатывается на английский.
    assert t("de", "signup.button.join") == "Going"


@pytest.mark.asyncio
async def test_slash_commands_are_translated_within_discord_limits():
    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    tree.add_command(SignupCommands.signup)
    translator = Translator()
    await tree.set_translator(translator)
    payload = await SignupCommands.signup.get_translated_payload(tree, translator)
    assert payload["description_localizations"]["ru"] == "Запись на ивенты в этом канале"
    for command in payload["options"]:
        assert len(command["description"]) <= 100
        assert command["description_localizations"].get("ru"), command["name"]
        for option in command.get("options", []):
            name_ru = option["name_localizations"].get("ru")
            assert name_ru and re.fullmatch(r"[-_\w]{1,32}", name_ru) and name_ru == name_ru.lower(), option
            assert len(option["description"]) <= 100
            assert 0 < len(option["description_localizations"].get("ru", "")) <= 100, option["name"]
    # Внутри одной команды русские названия параметров не повторяются.
    for command in payload["options"]:
        names = [o["name_localizations"]["ru"] for o in command.get("options", [])]
        assert len(names) == len(set(names)), command["name"]


def strings(catalog):
    for key, message in catalog.items():
        for text in (message.values() if isinstance(message, dict) else [message]):
            yield key, text


def test_russian_texts_follow_language_rules():
    """Правила из docs/LANGUAGE.md, которые проверяются машиной."""
    for key, text in [*strings(ru.MESSAGES), *(("command", text) for text in ru.COMMANDS.values())]:
        assert not re.search(r"(^|\s)[Мм]ы\s", text), key          # говорит сервис, а не «мы»
        assert "!" not in text, key                                 # спокойный тон
        assert '"' not in text, key                                 # кавычки «ёлочки»
        assert " - " not in text, key                               # тире, а не дефис
        assert not re.search(r"\b(ты|тебя|тебе|твой|твоё)\b", text, re.I), key  # на «вы»
    # «ё» пишется везде: в каталоге не должно быть слов, где она обязательна, но заменена на «е».
    for key, text in strings(ru.MESSAGES):
        for word in ("идет", "придете", "еще", "свое", "мое"):
            assert not re.search(rf"\b{word}\b", text, re.I), (key, word)


def test_english_texts_have_no_cyrillic():
    for key, text in strings(CATALOGS["en"]):
        assert not re.search(r"[а-яё]", text, re.I), key
