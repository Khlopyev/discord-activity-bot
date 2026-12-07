"""Русский каталог. Правила текста — в docs/LANGUAGE.md."""

MESSAGES = {
    # Время
    "time.error.format": "Введите дату и время в виде 2027-01-30 19:00. Можно добавить смещение, например +03:00.",
    "time.error.year": "Год должен быть от 2000 до 2099.",
    "time.error.ambiguous": "В это время переводят часы, и оно пропущено или повторяется. Укажите смещение, например +03:00.",

    # Ошибки записи
    "signup.error.input": "Название — до 100 символов, мест — от 1 до 100.",
    "signup.error.too_long": "Слишком длинный текст: не больше {limit} символов.",
    "signup.error.duration": "Длительность — от 1 до 1440 минут.",
    "signup.error.create_failed": "Не удалось создать ивент в этом канале.",
    "signup.error.not_found": "В этом канале нет ивента с таким номером.",
    "signup.error.closed": "Запись на этот ивент закрыта.",
    "signup.error.join_first": "Сначала запишитесь на ивент.",
    "signup.error.reserve_checkin": "Вы в резерве. Отметиться можно после перехода в основу.",
    "signup.error.event_closed": "Ивент закрыт.",
    "signup.error.players": "Доступно игроков: {count}. Для каждой команды нужен хотя бы один игрок.",
    "signup.error.image": "Картинка должна быть в формате PNG, JPG, GIF или WEBP.",
    "signup.error.permission": "Для этого действия нужно право «Управлять сервером».",

    # Личный ответ на кнопку
    "signup.position.none": "Вы не записаны.",
    "signup.position.maybe": "Вы ответили «возможно». Место за вами не закреплено.",
    "signup.position.no": "Вы отметили, что не придёте.",
    "signup.position.main": "Вы в основном составе, место {place} из {capacity}.",
    "signup.position.checked_in": "Присутствие подтверждено.",
    "signup.position.can_check_in": "Можно подтвердить присутствие.",
    "signup.position.reserve": "Вы в резерве, номер в очереди: {number}.",
    "signup.reply.closed": "Запись закрыта.",
    "signup.reply.counts": "В составе: {main}/{capacity} · в резерве: {reserve}",

    # Кнопки
    "signup.button.join": "Иду",
    "signup.button.maybe": "Возможно",
    "signup.button.no": "Не иду",
    "signup.button.checkin": "Я на месте",
    "signup.button.status": "Моё место",
    "signup.button.leave": "Выйти",

    # Карточка
    "signup.card.time": "Время",
    "signup.card.location": "Место",
    "signup.card.closed_name": "Запись закрыта",
    "signup.card.closed_value": "Состав удалён.",
    "signup.card.roster": "Состав",
    "signup.card.hidden_summary": ("✅ Идут: {main}/{capacity} · ⏳ резерв: {reserve}\n"
                                   "❓ Возможно: {maybe} · ❌ не идут: {no}\n"
                                   "Список видит организатор. Своё место — кнопкой «Моё место»."),
    "signup.card.going": "✅ Идут ({count}/{capacity})",
    "signup.card.reserve": "⏳ Резерв ({count})",
    "signup.card.maybe": "❓ Возможно ({count})",
    "signup.card.no": "❌ Не идут ({count})",
    "signup.card.more": "…и ещё {n}",
    "signup.card.footer": "Ивент #{event} · когда основа заполнится, следующие встают в резерв",
    "signup.card.footer_ready": "Ивент #{event} · когда основа заполнится, следующие встают в резерв · ✔ на месте",
    "signup.card.footer_closed": "Ивент #{event}",

    # Команды организатора
    "signup.publish.done": "Карточка опубликована: {url}",
    "signup.publish.failed": ("Ивент #{event} сохранён, но карточку отправить не удалось. Проверьте, что бот "
                              "может отправлять сообщения и встраивать ссылки в этом канале, и вызовите "
                              "/signup publish."),
    "signup.publish.thread_failed": "Ветку создать не удалось: у бота нет права «Создавать публичные ветки».",
    "signup.publish.closed": "Запись уже закрыта.",
    "signup.edit.done": "Ивент #{event} обновлён.",
    "signup.edit.empty": "Укажите хотя бы одно поле, которое нужно изменить.",
    "signup.list.title": "Открытые ивенты",
    "signup.list.row": "#{event} · {title} · мест: {capacity}",
    "signup.list.empty": "В этом канале нет открытых ивентов.",
    "signup.roster.main": "{place}. <@{user}> · {status}",
    "signup.roster.here": "на месте",
    "signup.roster.waiting": "ожидаем",
    "signup.roster.reserve": "Резерв {number}. <@{user}>",
    "signup.roster.maybe": "Возможно: {users}",
    "signup.roster.no": "Не идут: {users}",
    "signup.roster.closed": "Запись закрыта, состав удалён.",
    "signup.roster.empty": "Пока никто не записался.",
    "signup.teams.team": "**Команда {number}** · {players}",
    "signup.teams.ready_only": "Только отметившиеся",
    "signup.teams.everyone": "Весь основной состав",
    "signup.close.confirm": "Подтвердите закрытие: кнопки исчезнут, а список участников удалится.",
    "signup.close.done": "Запись закрыта, список участников удалён.",
}

# Описания слэш-команд: английская базовая строка → русская.
COMMANDS = {
    "Event sign-ups in this channel": "Запись на ивенты в этом канале",
    "Open sign-ups and post the event card": "Открыть запись и опубликовать карточку ивента",
    "Event title": "Название ивента",
    "Places in the main roster": "Количество мест в основе",
    "Start: 2027-01-30 19:00 in server time or with an offset": "Начало: 2027-01-30 19:00 по времени сервера или со смещением",
    "Duration in minutes": "Длительность в минутах",
    "Description and rules": "Описание и правила",
    "Where: game server, map, voice channel": "Где проходит: сервер, карта, голосовой канал",
    "Image for the card": "Картинка для карточки",
    "Who to mention when posting": "Кого упомянуть при публикации",
    "Create a discussion thread": "Создать ветку для обсуждения",
    "Hide the roster: the card shows only counts": "Скрыть список участников: в карточке останутся только числа",
    "Card language. Default: your Discord language": "Язык карточки. По умолчанию — язык вашего Discord",
    "Edit an event. \"-\" clears a field": "Изменить ивент. «-» очищает поле",
    "Event number": "Номер ивента",
    "New title": "Новое название",
    "Places in the main roster: extra people move to the waitlist": "Мест в основе: лишние уйдут в резерв",
    "Start: 2027-01-30 19:00 or \"-\"": "Начало: 2027-01-30 19:00 или «-»",
    "Description or \"-\"": "Описание или «-»",
    "Location or \"-\"": "Место или «-»",
    "Hide the roster": "Скрыть список участников",
    "Post the card for the same event again": "Повторно опубликовать карточку того же ивента",
    "Open events in this channel": "Открытые ивенты этого канала",
    "Show the roster and waitlist order": "Посмотреть состав и порядок резерва",
    "Split the event roster into teams": "Разделить состав ивента на команды",
    "Number of teams": "Количество команд",
    "Only checked-in players. Turn off to use the whole main roster": "Только отметившиеся. Выключите, чтобы взять всю основу",
    "Close the event and delete the roster": "Закрыть ивент и удалить список участников",
    "Confirm that the roster will be deleted": "Подтвердить удаление списка участников",
}

# Названия параметров слэш-команд. Только строчные буквы, цифры, _ и -.
PARAMETERS = {
    "title": "название",
    "places": "места",
    "when": "начало",
    "duration": "длительность",
    "description": "описание",
    "location": "место",
    "image": "картинка",
    "ping": "упомянуть",
    "thread": "ветка",
    "hidden": "скрыть_состав",
    "language": "язык",
    "event": "ивент",
    "count": "команд",
    "ready_only": "только_на_месте",
    "confirm": "подтверждаю",
}
