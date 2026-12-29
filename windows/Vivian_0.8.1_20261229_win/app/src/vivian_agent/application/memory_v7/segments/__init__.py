"""Immutable source offsets. Only long or multi-paragraph messages need extra postings."""
import re
from contracts.v1 import Evidence
from ..privacy import disclose

STATEMENTS = (
    """CREATE TABLE v11_terms(
        term TEXT, session TEXT, message INTEGER, start INTEGER, stop INTEGER, weight REAL,
        PRIMARY KEY(term,session,message,start)) WITHOUT ROWID""",
    "CREATE INDEX v11_by_session ON v11_terms(session)",
    "CREATE TABLE v11_indexed(session TEXT PRIMARY KEY)",
)


def ranges(text, missed=False):
    from ...memory import features
    start = 0
    prior = set()
    for match in re.finditer(r"[^。！？；\n.!?]+[。！？；.!?]*\n*|[。！？；\n.!?]+", text):
        stop = match.end()
        terms = set(features(match.group()[:240]))
        shift = prior and terms and not prior.intersection(terms)
        if match.start() > start and (missed or shift or stop - start > 240):
            yield start, match.start()
            start = match.start()
        while stop - start > 240:
            yield start, start + 240
            start += 240
        prior = terms
    if start < len(text):
        yield start, len(text)


def acknowledgement(text):
    """Match receipts only when every clause is a receipt, never just a prefix."""
    clauses = re.split(r"[，,。.!！；;\s]+", text.casefold())
    return all(c in {"", "好", "好的", "嗯", "嗯嗯", "ok", "okay", "noted"}
               or re.fullmatch(r"我?(?:已(?:经)?)?(?:收到|明白|知道|记住|记下|记录|确认)[了啦]?", c)
               for c in clauses)


_SENTENCE = re.compile(r".+?(?:[。！？；\n]|(?<=[.!?])\s|\Z)", re.S)


def question(text):
    text = text.strip()
    # A follow-up question must not discard an earlier statement in the same chunk.
    if text and _SENTENCE.match(text).end() < len(text):
        return False
    if text.endswith(("？", "?")):
        return True
    return not text.endswith(("。", ".", "！", "!")) and bool(
        re.search(r"(?:吗|么|呢)$|什么|多少|哪[个种天里一]|如何|怎么|多久|是否", text))


def _statement(text, level, ceiling, query):
    """Filter questions and standalone receipts inside the existing disclosure budget."""
    clean = disclose(text, level=level, ceiling=ceiling)
    if not clean:
        return None
    parts = (match.group() for match in _SENTENCE.finditer(clean))
    eligible = "".join(part for part in parts if not question(part) and not acknowledgement(part))
    return disclose(eligible, level=level, ceiling=ceiling, query=query)


def reference(row, message, start, stop):
    sid = row["id"]
    return Evidence(version="1", kind="evidence", project_id=row["project"],
                    evidence_id=f'{sid}/{message}@{row["version"]}:{start}-{stop}',
                    session_id=sid, message_id=f"{sid}/{message}", span=(start, stop),
                    source_version=row["version"], level=row["level"])


def protected_span(text, start, stop):
    """Keep a redaction token intact even if an old index split it at a dot."""
    from ...memory_policy import ADDRESS, PERSONAL
    for pattern in (ADDRESS, PERSONAL):
        for match in pattern.finditer(text):
            if match.start() < start < match.end():
                start = match.start()
            if match.start() < stop < match.end():
                stop = match.end()
                if text[stop:stop + 1] in ("。", "；", "！", "？"):
                    stop += 1
    return start, stop


def _sentence_reference(row, message, start, stop, summary, ceiling):
    """Resolve the disclosed sentence against original offsets, including its terminator."""
    text = row[("prompt", "answer")[message]][start:stop]
    for match in _SENTENCE.finditer(text):
        part = match.group()
        if disclose(part, level=row["level"], ceiling=ceiling, query="") == summary:
            end = match.end()
            if part.startswith(summary) and len(summary) < len(part.rstrip("。！？；\n ")):
                end = match.start() + len(summary)
            return reference(row, message, start + match.start(), start + end)
    return reference(row, message, start, stop)


def outbound_hit(row, hit, query, level, ceiling):
    """Choose one supporting statement, never concatenate the two speakers."""
    if level > ceiling or level >= 3:
        return None
    text, ref = hit["summary"], hit.get("evidence")
    span = None
    if ref is None and text == (row["prompt"] + " " + row["answer"])[:400]:
        # A default sparse preview can contain both speakers, or only a long prompt.
        message = 0 if acknowledgement(row["answer"]) or question(row["answer"]) else 1
        text = row[("prompt", "answer")[message]]
        span = (0, len(text))
    elif isinstance(ref, dict):
        message = int(ref["message_id"].rsplit("/", 1)[-1])
        if message == 0 and question(text) and not acknowledgement(row["answer"]):
            message, text = 1, row["answer"]
            span = (0, len(text))
        elif message == 1 and (acknowledgement(text) or question(text)):
            message, text = 0, row["prompt"]
            span = (0, len(text))
        elif "fragment" in hit.get("routes", {}):
            span = ref["span"]
        elif level == 2:
            original = row[("prompt", "answer")[message]]
            span = protected_span(original, *ref["span"])
            text = original[slice(*span)]
    else:
        # Learned summaries have their own disclosure restrictions and no verbatim offset.
        clean = disclose(text, level=level, ceiling=ceiling, query=query)
        return dict(hit, summary=clean) if clean else None

    summary = _statement(text, level, ceiling, query)
    if not summary:
        return None
    if span and row["level"] is not None:
        citation = _sentence_reference(row, message, *span, summary, ceiling)
        hit = dict(hit, evidence=citation.model_dump(mode="json"))
    return dict(hit, summary=summary)


def index(db, key, prompt, answer):
    from ...memory import features
    if not db.execute("INSERT OR IGNORE INTO v11_indexed VALUES(?)", (key,)).rowcount:
        return
    for message, text in enumerate((prompt, answer)):
        if len(text) <= 160 and "\n\n" not in text:
            continue
        for a, b in ranges(text):
            # Small overlap protects a token split by the maximum chunk length.
            end = min(b + 32, len(text)) if b-a == 240 else b
            db.executemany("INSERT INTO v11_terms VALUES(?,?,?,?,?,?)",
                           ((term, key, message, a, end, weight)
                            for term, weight in features(text[a:end]).items()))


class Segments:
    def __init__(self, memory):
        self.memory = memory

    def _source(self, key):
        with self.memory.connect() as db:
            db.execute("BEGIN")
            row = self.memory._get(db, key)
            level = db.execute("SELECT level FROM privacy WHERE id=?", (key,)).fetchone()
            return dict(row, level=level[0] if level else 3)

    def split(self, key, message, *, missed=False):
        if type(message) is not int or message not in (0, 1):
            raise ValueError("INVALID_MESSAGE")
        row = self._source(key)
        text = row[("prompt", "answer")[message]]
        return [reference(row, message, a, b) for a, b in ranges(text, missed)]

    def text(self, ref):
        row = self._source(ref.session_id)
        if row["version"] != ref.source_version:
            raise ValueError("STALE_SOURCE")
        message = int(ref.message_id.rsplit("/", 1)[-1])
        if message not in (0, 1) or reference(row, message, *ref.span) != ref:
            raise ValueError("INVALID_EVIDENCE")
        text = row[("prompt", "answer")[message]]
        a, b = ref.span
        if b > len(text):
            raise ValueError("INVALID_SPAN")
        return text[a:b]

    def merge(self, parts):
        if not parts:
            raise ValueError("EMPTY_PARTS")
        first = parts[0]
        message = int(first.message_id.rsplit("/", 1)[-1])
        row = self._source(first.session_id)
        text = row[("prompt", "answer")[message]]
        offset = 0
        for part in parts:
            if part.span[0] != offset or reference(row, message, *part.span) != part:
                raise ValueError("NONCONTIGUOUS")
            offset = part.span[1]
        if offset != len(text):
            raise ValueError("INCOMPLETE")
        return text

    def _refine(self, db, point, hit):
        """If the indexed summary misses the term, retry on sentence boundaries."""
        from ...memory import features
        text = hit["summary"]
        if point.keys() & features(text[:160]).keys():
            return hit
        row = db.execute("""SELECT s.id,s.project,s.answer,n.version,coalesce(p.level,3) level
                            FROM sessions s JOIN nodes n USING(id) LEFT JOIN privacy p USING(id)
                            WHERE s.id=? AND s.project=?""", (hit["id"], hit["project"])).fetchone()
        best = 0
        for a, b in ranges(row["answer"], missed=True):
            part = row["answer"][a:b]
            score = sum(point.get(k, 0)*v for k, v in features(part).items())
            if score > best:
                best = score
                hit = dict(hit, summary=part, evidence=reference(row, 1, a, b).model_dump())
        return hit

    def extend(self, db, point, hits, limit):
        import json
        projects = self.memory.projects
        marks = ",".join("?" for _ in projects)
        scores = db.execute(f"""
            WITH pieces AS (
                SELECT t.session,t.message,t.start,t.stop,sum(q.value*t.weight)*n.weight AS score
                FROM json_each(?) q JOIN v11_terms t ON t.term=q.key
                JOIN sessions s ON s.id=t.session JOIN nodes n ON n.id=t.session
                WHERE s.project IN ({marks})
                GROUP BY t.session,t.message,t.start HAVING sum(q.value*t.weight)*n.weight>0.025
            ), best AS (
                SELECT *,row_number() OVER(PARTITION BY session ORDER BY score DESC,message DESC,start) rn
                FROM pieces
            )
            SELECT b.*,s.id,s.project,n.version,n.weight,coalesce(p.level,3) level,
                   substr(CASE b.message WHEN 0 THEN s.prompt ELSE s.answer END,
                          b.start+1,b.stop-b.start) AS body
            FROM best b JOIN sessions s ON s.id=b.session JOIN nodes n USING(id)
            LEFT JOIN privacy p USING(id) WHERE b.rn=1 ORDER BY b.score DESC,s.rowid DESC LIMIT ?
            """, (json.dumps(point), *projects, limit))
        by_id = {h["id"]: h for h in hits}
        for row in scores:
            key = row["id"]
            ref = reference(row, row["message"], row["start"], row["stop"])
            by_id[key] = dict(id=key, project=row["project"], summary=row["body"],
                              version=row["version"], weight=row["weight"], evidence=ref.model_dump(),
                              score=max(row["score"], by_id.get(key, {}).get("score", 0)))
        selected = sorted(by_id.values(), key=lambda h: -h["score"])[:limit]
        return [self._refine(db, point, hit) for hit in selected]
