"""Внутрисерверная доска. Содержимое открыто участникам сервера."""

OPTIONS = {
    "new": "Создать задачу", "list": "Открытые задачи", "show": "Карточка задачи",
    "edit": "Изменить описание", "priority": "Назначить приоритет", "start": "Взять в работу",
    "done": "Завершить", "reopen": "Вернуть в очередь", "archive": "Архивировать",
    "search": "Найти по тексту", "history": "Завершённые и архив", "overview": "Сводка по статусам",
}
READ = {"list","show","search","history","overview"}
STATUS = {"open":"в очереди","busy":"в работе","done":"готово","archived":"архив"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS community_tasks (
    id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    request_id INTEGER UNIQUE,
    body TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 2,
    state TEXT NOT NULL DEFAULT 'open'
);
CREATE INDEX IF NOT EXISTS ix_community_task_guild ON community_tasks(guild_id, state, priority, id);
"""


def board_query(action, guild, task=0, value="", priority=2, request_id=None):
    """Каждая операция атомарна и ограничена сервером. Возвращает SQL и параметры."""
    args = {"g":guild,"id":task,"v":value.strip(),"p":priority,"request":request_id}
    if action not in OPTIONS or not 1 <= priority <= 3:
        raise ValueError("Проверьте действие и приоритет (1 — высокий, 3 — низкий).")
    if action in ("new","edit","search") and not 1 <= len(args["v"]) <= 300:
        raise ValueError("Введите текст длиной от 1 до 300 символов.")
    if action not in {"new","list","history","search","overview"} and task < 1:
        raise ValueError("Укажите номер задачи.")
    if action == "new":
        return ("""INSERT INTO community_tasks(guild_id,body,priority,request_id)
                   VALUES (:g,:v,:p,:request)
                   ON CONFLICT(request_id) DO UPDATE SET request_id=excluded.request_id
                   WHERE guild_id=excluded.guild_id RETURNING *""",args)
    if action == "overview":
        return ("SELECT state, COUNT(*) AS n FROM community_tasks WHERE guild_id=:g GROUP BY state",args)
    if action in READ:
        conditions = {"list":"state IN ('open','busy')","show":"id=:id","search":"instr(body,:v)>0",
                      "history":"state IN ('done','archived')"}
        order = "id DESC" if action=="history" else "priority, id DESC"
        return (f"SELECT * FROM community_tasks WHERE guild_id=:g AND {conditions[action]} ORDER BY {order} LIMIT 20",args)
    if action in ("edit","priority"):
        assignment = "body=:v" if action=="edit" else "priority=:p"
        return (f"UPDATE community_tasks SET {assignment} WHERE guild_id=:g AND id=:id AND state!='archived' RETURNING *",args)
    transitions = {"start":("busy",("open",)), "done":("done",("open","busy")),
                   "archive":("archived",("done",)), "reopen":("open",("done","archived","busy"))}
    target, sources = transitions[action]
    args["target"] = target
    args.update({f"s{i}":s for i,s in enumerate(sources)})
    allowed = ",".join(f":s{i}" for i in range(len(sources)))
    return (f"UPDATE community_tasks SET state=:target WHERE guild_id=:g AND id=:id AND state IN ({allowed}) RETURNING *",args)
