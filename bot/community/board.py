"""Внутрисерверная доска. Содержимое открыто участникам сервера."""

from ..i18n import UserError

OPTIONS = {
    "new": "board.option.new", "list": "board.option.list", "show": "board.option.show",
    "edit": "board.option.edit", "priority": "board.option.priority", "start": "board.option.start",
    "done": "board.option.done", "reopen": "board.option.reopen", "archive": "board.option.archive",
    "search": "board.option.search", "history": "board.option.history", "overview": "board.option.overview",
}
PAGED = {"list", "search", "history"}
PAGE_SIZE = 10
READ = {"list","show","search","history","overview"}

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


def board_query(action, guild, task=0, value="", priority=2, request_id=None, *, page=1, page_size=20, lookahead=False):
    """Каждая операция атомарна и ограничена сервером. Возвращает SQL и параметры."""
    args = {"g":guild,"id":task,"v":value.strip(),"p":priority,"request":request_id}
    if page < 1 or (page != 1 and action not in PAGED):
        raise UserError("board.error.page")
    if action not in OPTIONS or not 1 <= priority <= 3:
        raise UserError("board.error.priority")
    if action in ("new","edit","search") and not 1 <= len(args["v"]) <= 300:
        raise UserError("board.error.text")
    if action not in {"new","list","history","search","overview"} and task < 1:
        raise UserError("board.error.task")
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
        args.update(limit=page_size + int(lookahead), offset=(page-1)*page_size)
        return (f"SELECT * FROM community_tasks WHERE guild_id=:g AND {conditions[action]} "
                f"ORDER BY {order} LIMIT :limit OFFSET :offset", args)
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
