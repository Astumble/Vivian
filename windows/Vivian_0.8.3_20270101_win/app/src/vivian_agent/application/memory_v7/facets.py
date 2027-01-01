"""Sentence-level subject/attribute postings and complementary evidence selection."""
import re
import sqlite3

import numpy as np

from .intent import Subject, subject
from .privacy import disclose
from .segments import _SENTENCE, acknowledgement, question, reference

_LABELS = ("time", "place", "person", "weather")
_ASK = tuple(map(re.compile, (r"日期|时间|几点|何时|哪天|什么时候", r"地点|在[哪何]|场地|何处|位置",
                              r"人物|谁|何人|负责人|联系人|带队人", r"天气|气象|气温")))
_HINTS = tuple(map(re.compile, (
    r"(周|星期|礼拜)[一二三四五六日天]|[零〇一二三四五六七八九十两\d]{1,4}(年|月|号|点[钟半]?|时|[:：]\d\d)|今天|明[早天晚]|后天|今晚|清晨|傍晚|中午|上午|下午|午后|午休",
    r"地点[为是]|位于|碰面在|集合点|场地|会址|(?:在|去|到|选在|选了|改到).{2,10}(?:集合|见面|会合|碰头|开会|签到)|(?:厅|室|馆|店|场|院|站|楼|码头|公园|中心|剧场|门口|教室|展厅|广场)(?:[，。！？\s]|$)",
    r"(?:人物|主角|角色)(?:是|为|叫|名叫|[：:])|负责|联络人|联系人|队长|带队|领队|牵头|统筹|主持|主讲|发起人|召集人|组织者|对接人|领头|带头人|由.{2,6}(组织|安排|经办|协调|带路)",
    r"天气|气温|大雾|下雨|下雪|晴天|多云|阴天")))
_PROBES = ("事情是在哪一天、几点钟发生的？请给出具体日期和时刻。",
           "具体地点在哪里，约定的场所叫什么名字？",
           "是哪一个人负责组织带队？这个人的姓名叫什么？", "天气是什么样的？")
_UNKNOWN = re.compile(r"另行通知|没填|暂未|尚未|未定|不知道|不清楚|尚无|待定|待确认|无法确定|没有记录|未提供")


def requested(query: str) -> list[int]:
    return [i for i, pattern in enumerate(_ASK) if pattern.search(query)]


def install(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS v8_clue (
        project TEXT, source TEXT REFERENCES sessions(id), topic TEXT, field INTEGER,
        message INTEGER, start INTEGER, stop INTEGER,
        PRIMARY KEY(project,source,message,start,field)) WITHOUT ROWID""")
    db.execute("CREATE INDEX IF NOT EXISTS v8_by_topic ON v8_clue(project,topic,field)")


def index(db: sqlite3.Connection, row: sqlite3.Row, ceiling: int) -> None:
    # Original messages are immutable. Store offsets, not a second copy of facts.
    for msg, key in enumerate(("prompt", "answer")):
        for match in _SENTENCE.finditer(row[key]):
            text = disclose(match.group(), level=row["level"], ceiling=ceiling)
            if not text or acknowledgement(text) or question(text) or _UNKNOWN.search(text):
                continue
            entity = subject(text)
            fields = [i for i, regex in enumerate(_HINTS) if regex.search(text)]
            if entity and not fields:
                fields.append(-1)
            db.executemany("INSERT OR IGNORE INTO v8_clue VALUES(?,?,?,?,?,?,?)",
                ((row["project"], row["id"], entity.value if entity else "", i, msg, *match.span())
                 for i in fields))


def supplement(memory, target: Subject | None, slots: list[int], hits: list, query: str) -> list:
    if not target and (len(slots) < 2 or not re.search("记忆|记得|回忆|故事|之前记录", query)):
        return hits
    found = {h["id"]: h for h in hits}
    with memory.connect() as db:
        db.execute("BEGIN")
        for slot in slots or [-1]:
            rows = db.execute("""SELECT s.id,s.project,n.version,p.level,c.message,c.start,c.stop,
                substr(CASE c.message WHEN 0 THEN s.prompt ELSE s.answer END,
                       c.start+1,c.stop-c.start) AS part
                FROM v8_clue c JOIN sessions s ON s.id=c.source AND s.project=c.project
                JOIN privacy p ON p.id=s.id JOIN nodes n ON n.id=s.id
                WHERE c.project=? AND c.topic=? AND c.field=? AND p.level<=?
                ORDER BY s.rowid DESC LIMIT 12""", (memory.project, target.value if target else "",
                                                     slot, min(2, memory.ceiling)))
            for row in rows:
                text = disclose(row["part"], level=row["level"], ceiling=memory.ceiling)
                if text and (not target or target.matches(text)):
                    ref = reference(row, row["message"], row["start"], row["stop"])
                    found.setdefault(row["id"], dict(id=row["id"], project=memory.project,
                        summary=text, score=0., version=row["version"], evidence=ref.model_dump(mode="json")))
    return list(found.values())


def cover(model, hits: list, target: Subject | None, slots: list[int], trace: dict) -> list:
    if len(slots) < 2:
        return hits
    valid = [h for h in hits if not _UNKNOWN.search(h["summary"]) and not question(h["summary"])]
    pool = valid[:16]
    trace["aspects"] = dict(requested=[_LABELS[i] for i in slots], supported=[], compared=len(pool))
    if not pool:
        return []
    texts = [h["summary"].replace(target.value, "") if target else h["summary"] for h in pool]
    scores = np.zeros((len(slots), len(pool)))
    if model is not None:
        # A common subject should not win all the slots by itself.
        docs = np.stack(model.encode(texts))
        probes = np.stack(model.encode([_PROBES[i] for i in slots], query=True))
        scores = probes @ docs.T
        scores -= scores.mean(axis=0, keepdims=True)
    chosen = {}
    for i, slot in enumerate(slots):
        hints = np.array([bool(_HINTS[slot].search(t)) for t in texts])
        ranking = scores[i] + .16 * hints
        # Do not label a semantic guess as a confirmed fact.
        if hints.any():
            trace["aspects"]["supported"].append(_LABELS[slot])
        if hints.any() or ranking.max() > .015:
            h = pool[int(np.argmax(ranking))]
            chosen[h["id"]] = h
    for h in valid:
        chosen.setdefault(h["id"], h)
    return list(chosen.values())


_DATE = re.compile(r"(?:截至|截止到|截至到|在)\s*(\d{4}-\d{2}-\d{2})")
_CHANGE = re.compile(r"(?<!没)(?<!不)(?<!未)(?:改到|改成|改为|改在|更正为|调整至|变更为)")


def timeline(memory, query: str, as_of: str | None) -> list | None:
    """Only an explicitly named fact can replace open-ended retrieval."""
    with memory.connect() as db:
        names = db.execute("""SELECT DISTINCT f.name FROM v14_facts f JOIN sessions s
            ON s.id=f.session AND s.project=f.project JOIN privacy p ON p.id=s.id
            WHERE f.project=? AND p.level<=? AND instr(?,f.name)>0
            ORDER BY length(f.name) DESC LIMIT 6""", (memory.project, min(memory.ceiling, 1), query)).fetchall()
    if not names:
        return None
    day = _DATE.search(query)
    at = as_of or (day[1] if day else None)
    hits = {}
    for name, in names:
        for item in memory.facts.resolve(name, at=at, ceiling=min(memory.ceiling, 1)):
            ref = item["evidence"]
            text = disclose(item["value"], level=ref.level, ceiling=memory.ceiling)
            if not text:
                continue
            hits.setdefault(ref.session_id, dict(id=ref.session_id, project=memory.project,
                version=ref.source_version, score=item["freshness"], summary=text,
                evidence=ref.model_dump(mode="json"), since=item["since"],
                context="conflict" if item["conflict"] else "fact"))
    return list(hits.values())


def current(memory, query: str, target: Subject, slots: list[int], hits: list) -> list:
    """An explicit user correction supersedes older statements only in that field."""
    if not slots or not hits or re.search(r"历史|原来|最早|之前的变化|改[前过]|以前|曾经", query):
        return hits
    head = {}
    order = {}
    with memory.connect() as db:
        rows = db.execute("""SELECT s.rowid AS seq,s.id,c.field,c.message,
                substr(s.prompt,c.start+1,c.stop-c.start) AS part
            FROM v8_clue c JOIN sessions s ON s.id=c.source AND s.project=c.project
            JOIN privacy p ON p.id=s.id WHERE c.project=? AND c.topic=? AND p.level<=?
            ORDER BY s.rowid DESC""", (memory.project, target.value, min(memory.ceiling, 2)))
        for row in rows:
            slot = row["field"]
            order.setdefault(row["id"], {})[slot] = row["seq"]
            if (slot in slots and row["message"] == 0 and _CHANGE.search(row["part"])
                    and not re.search(r"如果|可能|假如|考虑|打算|是否|不要|并未|尚未|暂不", row["part"])):
                head.setdefault(slot, row["seq"])
    def superseded(hit):
        fields = order.get(hit["id"], {})
        relevant = fields.keys() & set(slots)
        return relevant and all(fields[i] < head.get(i, 0) for i in relevant)
    return [h for h in hits if not superseded(h)]
