"""Тексты бота на русском и английском.

Строки лежат в каталогах ru.py и en.py под одинаковыми ключами. Строки не
склеиваются из кусков: каждая фраза — один шаблон с подстановками, формы
множественного числа выбираются по правилам языка.

Личный ответ пишется на языке клиента того, кто нажал или вызвал команду.
Публичное сообщение (карточка ивента) — на языке, который выбрал организатор.
"""

from discord import Locale, app_commands

from . import en, ru

LANGUAGES = ("ru", "en")
CATALOGS = {"ru": ru.MESSAGES, "en": en.MESSAGES}
# Бот начинался как русский: где язык не сохранён, тексты были русскими.
LEGACY = "ru"


def lang_of(locale) -> str:
    """Язык бота для локали Discord: ru для русского клиента, иначе en."""
    value = getattr(locale, "value", locale) or ""
    return "ru" if str(value).lower().startswith("ru") else "en"


def interaction_lang(interaction) -> str:
    return lang_of(getattr(interaction, "locale", LEGACY))


def weekday_name(lang: str, sqlite_day: int) -> str:
    """SQLite numbers weekdays from Sunday."""
    return t(lang, f"weekday.{sqlite_day}")


def weekday_labels(lang: str) -> tuple[str, ...]:
    """Short labels in Monday-first order for charts and reports."""
    return tuple(t(lang, f"weekday.short.{day}") for day in range(7))


def plural(lang: str, n: int, forms: dict) -> str:
    """Форма по правилам CLDR: one / few / many для ru, one / other для en."""
    if lang == "ru":
        if n % 10 == 1 and n % 100 != 11:
            form = "one"
        elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            form = "few"
        else:
            form = "many"
    else:
        form = "one" if n == 1 else "other"
    return forms[form]


def t(lang: str, key: str, **values) -> str:
    message = CATALOGS.get(lang, CATALOGS["en"]).get(key)
    if message is None:
        message = CATALOGS["en"][key]
    if isinstance(message, dict):
        message = plural(lang, values["n"], message)
    return message.format(**values)


class UserError(ValueError):
    """Ошибка, которую видит участник. Текст выбирается по языку при показе."""

    def __init__(self, key: str, **values):
        self.key = key
        self.values = values
        super().__init__(t(LEGACY, key, **values))

    def text(self, lang: str) -> str:
        return t(lang, self.key, **self.values)


def error_text(lang: str, error: Exception) -> str:
    return error.text(lang) if isinstance(error, UserError) else str(error)


class Translator(app_commands.Translator):
    """Описания и параметры слэш-команд на языке клиента.

    Базовые строки команд — английские. Для русского клиента Discord получает перевод.
    """

    async def translate(self, string, locale, context):
        if lang_of(locale) != "ru":
            return None
        if context.location is app_commands.TranslationContextLocation.parameter_name:
            return ru.PARAMETERS.get(string.message)
        return ru.COMMANDS.get(string.message)


__all__ = ["LEGACY", "interaction_lang", "weekday_name", "weekday_labels", "LANGUAGES", "Locale", "Translator", "UserError", "error_text", "lang_of", "plural", "t"]
