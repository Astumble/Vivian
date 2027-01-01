"""Add supporting statements only after scope, privacy and revision checks."""
import re
from .privacy import disclose
from .segments import _SENTENCE, acknowledgement, question, reference

# Only a question about implicit local conditions needs a location hint.
# A named destination, a hypothetical location or an assistant guess is not a user fact.
_LOCAL = re.compile(r"(?:请问|帮我看看|查一下|你觉得|你知道|能告诉我|我想知道)*"
                    r"(?:今天|明天|现在|本地|当地|这边|这里|我这里|我这边|所在城市|的)*"
                    r"(?:天气|气温|天气预报|会下雨|下雨|冷不冷|热不热)"
                    r"(?:如何|怎么样|怎样|好不好|是多少|吗|呢|么|呀|啊|了)*")
_CITY = re.compile(r"我(?:现在|目前|一直)?(?:居住在|住在|常住在|常住|住的城市是)"
                   r"([\u3400-\u9fff]{1,6}(?:市|县)|北京|上海|天津|重庆|广州|深圳|成都|杭州|武汉|南京|西安|苏州)")
_REFUSAL = re.compile(r"(?:无法|不能|没法|没有|缺少|不清楚|不确定|不知道|不能够|获取不到).{0,30}"
                      r"(?:天气|气温|气象|位置|联网|查询工具)|(?:天气|气象).{0,12}(?:无法|未知|查询不到)")
_FIELDS = (("地点","场地","位置","地址","在哪","哪里"), ("时间","几点","何时","日期","哪天"),
           ("颜色","色彩"), ("负责人","联系人","谁负责"), ("费用","价格","多少钱","预算"),
           ("编号","代号"), ("数量","几个","多少个"), ("型号","规格"), ("名称","名字"),
           ("尺寸","大小"), ("主题","议题"), ("方式","方法"), ("限制","条件","要求"))


def _slots(text):
    return {i for i, labels in enumerate(_FIELDS) if any(label in text for label in labels)}


def _city(db, project, ceiling):
    # Inspect only first-person user statements, never stored replies or other projects.
    rows = db.execute("""SELECT s.id,s.project,s.prompt,n.version,p.level
        FROM sessions s JOIN nodes n USING(id) JOIN privacy p USING(id)
        WHERE s.project=? AND p.level<=? AND (s.prompt LIKE '%我%住%'
           OR s.prompt LIKE '%我%搬%' OR s.prompt LIKE '%我%换了城市%')
        ORDER BY s.rowid DESC LIMIT 32""", (project, min(ceiling, 2)))
    for row in rows:
        for part in reversed(list(_SENTENCE.finditer(row["prompt"]))):
            text = part.group().strip().rstrip("。！；.")
            if re.match(r"我(?:已经|现在|目前|已)?(?:不再住|不住|搬走|搬离|搬到|搬家|换了城市)", text):
                return None
            if not _CITY.fullmatch(text):
                continue
            clean = disclose(text, level=row["level"], ceiling=ceiling)
            if not clean or clean != text:
                return None
            ref = reference(row, 0, *part.span()).model_dump(mode="json")
            return dict(id=row["id"], project=project, version=row["version"], summary=clean,
                        evidence=ref, context="historical_city")
    return None


def _expand(db, hit, query, requested, ceiling):
    from ..memory import features
    from .intent import subject as extract_subject
    target = extract_subject(query)
    evidence = hit.get("evidence")
    if not evidence or not isinstance(evidence, dict):
        return hit
    row = db.execute("""SELECT s.id,s.project,s.prompt,s.answer,n.version,p.level
        FROM sessions s JOIN nodes n USING(id) JOIN privacy p USING(id)
        WHERE s.id=? AND s.project=? AND n.version=? AND p.level<=?""",
        (hit["id"], hit["project"], hit["version"], min(2, ceiling))).fetchone()
    if not row:
        return hit
    message = int(evidence["message_id"].rsplit("/", 1)[-1])
    text = row[("prompt", "answer")[message]]
    # Distinct requested attributes, same speaker and same subject. Avoid scattering
    # unrelated details just because they happen to share a turn.
    # Anchor on the requested subject, not generic words shared by all meetings.
    terms = re.split(r"时间|地点|位置|场地|日期|何时|几点|在哪|和|及|与|、", query, maxsplit=1)[0]
    terms = re.sub(r"^(?:请问|告诉我|请告诉我|帮我查一下)|(?:的|会议|开会|安排)+$", "", terms)
    subject = set(features(terms)) & set(features(text))
    generic = set(features("是什么 怎么样 还有 以及 哪个 多少 时间 地点 位置 日期 名字 颜色 会议"))
    subject -= generic
    items, covered = [], set()
    budget = 160 if row["level"] == 2 else 400
    for part in _SENTENCE.finditer(text):
        raw = part.group()
        if target:
            bare = any(raw.startswith(label) for i in requested for label in _FIELDS[i])
            if not target.matches(raw) and (not bare or extract_subject(raw)):
                continue
            if re.search(r"如果|假如|假设|暂未|尚未决定|还没确定", raw):
                continue
        clean = disclose(raw, level=row["level"], ceiling=ceiling, query=query)
        if not clean or question(raw) or acknowledgement(raw) or len(clean) > budget:
            continue
        attrs = _slots(clean) & requested
        if not attrs - covered:
            continue
        if subject and len(subject.intersection(features(clean))) * 3 < 2 * len(subject):
            if not any(clean.startswith(label) for i in attrs for label in _FIELDS[i]):
                continue
        ref = reference(row, message, *part.span()).model_dump(mode="json")
        items.append((clean, ref))
        covered.update(attrs)
        budget -= len(clean) + 1
        if len(items) == 3 or covered == requested:
            break
    if len(items) < 2:
        return hit
    combined = "。".join(s for s, _ in items)
    if disclose(combined, level=row["level"], ceiling=ceiling) != combined:
        return hit
    return dict(hit, summary=combined, evidence=items[0][1], citations=[r for _, r in items])


def contextualize(db, hits, project, ceiling, query):
    if _LOCAL.fullmatch(re.sub(r"[\s，,。！？!?]", "", query)):
        # A past forecast, refusal or unrelated previous turn is not live evidence.
        city = _city(db, project, ceiling)
        return [city] if city else []
    if re.search("天气|气温|气象", query):
        hits = [h for h in hits if not _REFUSAL.search(h["summary"])]
    attrs = _slots(query)
    if len(attrs) < 2:
        return hits
    return [_expand(db, h, query, attrs, ceiling) for h in hits[:5]]
