"""High precision subject clues. An empty match must not silently become a different object."""
from dataclasses import dataclass
import re

from .privacy import disclose
from .segments import _SENTENCE, acknowledgement, question, reference, outbound_hit

_CODE = re.compile(r"(?<![a-z0-9_.-])[a-z]{1,10}[-_]?\d{4,12}(?![a-z0-9_-]|\.[a-z0-9])", re.I)
_GROUP = re.compile(r"([\u3400-\u9fff]{2}组)(?!成|织|合|装|件|建|别|队|图|团|态)")
_GENERIC = ("小组", "分组", "重组", "数组", "本组", "各组", "模组", "班组", "机组", "编组", "一组")


@dataclass(frozen=True)
class Subject:
    value: str
    code: bool

    def matches(self, text: str) -> bool:
        if self.code:
            return self.value in (m.group().lower() for m in _CODE.finditer(text))
        return self.value in text and subject(text) == self

    def permits(self, row, excerpt: str) -> bool:
        if self.matches(excerpt):
            return True
        # A reply may omit the name if its question unambiguously identifies it.
        return (question(row["prompt"]) and self.matches(row["prompt"])
                and subject(row["prompt"]) == self and not (_CODE if self.code else _GROUP).search(excerpt))


def subject(query: str) -> Subject | None:
    codes = {m.group().lower() for m in _CODE.finditer(query)}
    if codes:
        return Subject(codes.pop(), True) if len(codes) == 1 else None
    names = {s for s in _GROUP.findall(query) if not s.endswith(_GENERIC)
             and not s.endswith("个组") and s not in {"工作组", "项目组", "上一组", "下一组", "实验组", "对照组"}}
    return Subject(names.pop(), False) if len(names) == 1 else None


def checked(memory, hits: list, target: Subject | None, query: str) -> list:
    """Verify the original sentence, including on model failure and long records."""
    if not hits:
        return []
    result = []
    with memory.connect() as db:
        db.execute("BEGIN")
        for h in hits:
            row = db.execute("""SELECT s.id,s.project,n.version,p.level,s.prompt,s.answer
                FROM sessions s JOIN nodes n USING(id) JOIN privacy p USING(id)
                WHERE s.id=? AND s.project=? AND n.version=? AND p.level<=?""",
                (h["id"], h["project"], h["version"], min(memory.ceiling, 2))).fetchone()
            if not row or row["project"] not in memory.projects:
                continue
            clean = disclose(h["summary"], level=row["level"], ceiling=memory.ceiling)
            if target is None:
                if row["level"] == 2:
                    excerpt = outbound_hit(row, h, query, row["level"], memory.ceiling)
                    if excerpt:
                        result.append(excerpt)
                elif clean:
                    result.append(dict(h, summary=clean))
                continue
            choices = []
            for i, key in enumerate(("prompt", "answer")):
                for part in _SENTENCE.finditer(row[key]):
                    text = disclose(part.group(), level=row["level"], ceiling=memory.ceiling)
                    if (not text or acknowledgement(text) or question(text)
                            or re.search(r"如果|假如|假设|要是|或许|尚未决定|还没确定", text)):
                        continue
                    if target.code and len(set(_CODE.findall(text.lower()))) > 1:
                        continue
                    if not target.matches(text) and not (i == 1 and target.permits(row, text)):
                        continue
                    if clean and text in clean and h.get("evidence"):
                        choices.insert(0, (text, i, part))
                    else:
                        choices.append((text, i, part))
            if choices:
                text, i, part = choices[0]
                ref = reference(row, i, *part.span()).model_dump(mode="json")
                result.append(dict(h, summary=text, evidence=ref))
    return result
