"""Select a cited sentence within an already ranked, visible turn."""
import re

from .privacy import disclose
from .segments import _SENTENCE, acknowledgement, question, reference

# A label can identify the conversation while saying little about a requested rule.
_INTRO = re.compile(r"项目名|名字叫|项目叫|^.{0,6}(?:做|有)一个项目|(?:请|帮我).{0,8}(?:记下|保留|保存|记录)|阶段记录")
_DECISION = re.compile(r"(?:最终|正式|现行|确认|约定|决定|敲定|定稿|确定|结论|执行).{0,8}(?:如下|为|是|[：:])?\s*$")
_TENTATIVE = re.compile(r"曾经|原计划|已取消|作废|未采纳|待定|备选|暂不采用|(?:仅供|只是)(?:参考|示例)|还没确定")
_TERMS = re.compile(r"[\u3400-\u9fff]{2,}|[a-zA-Z0-9]+")
_NAME = re.compile(r"[「《“]([^」》”\n]{2,24})[」》”]")


def _terms(text):
    out = set()
    for word in _TERMS.findall(text.casefold()):
        if word.isascii():
            out.add(word)
        else:
            out.update(word[i:i+2] for i in range(len(word)-1))
    return out


def _sentences(chunks, message):
    prior, end = "", None
    for similarity, row in chunks:
        if row["message"] != message:
            continue
        for match in _SENTENCE.finditer(row["part"]):
            start = row["start"] + match.start()
            stop = row["start"] + match.end()
            text = match.group()
            if not text.strip():
                continue
            yield similarity, row, start, stop, text, prior if start == end else ""
            prior, end = text.strip().rstrip("。；！!?？"), stop


def select_statement(hit, chunks, query, ceiling):
    """Keep the original rank and revision, and cite the chosen speaker. Never widen a redacted span."""
    if not chunks or chunks[0][1]["level"] != 1:
        return
    ref = hit["evidence"]
    message = int(ref["message_id"].rsplit("/", 1)[1])
    # A declarative request can resemble the query more closely than the advice.
    advice = message == 0 and re.search(r"你(?:上次|之前|当时|曾经)?(?:建议|推荐|提议)", query)
    if advice:
        message = 1
    sentences = list(_sentences(chunks, message))
    if not advice and len(sentences) < 2:
        return
    focus = query
    for _, _, _, _, part, _ in sentences:
        for name in _NAME.findall(part):
            focus = focus.replace(name, "")
    terms = _terms(focus)
    best, picked = float("-inf"), None
    for cosine, row, start, stop, part, prior in sentences:
        if question(part) or acknowledgement(part):
            continue
        # A lead-in announces the next sentence, but supplies no decision itself.
        if re.search(r"(?:如下|如下所示)[。；：:\s]*$", part):
            continue
        clean = disclose(part, level=row["level"], ceiling=ceiling)
        if not clean:
            continue
        # The heading can name the topic even if its answer uses different words.
        context = prior if prior.endswith(("如下", "如下所示")) else ""
        overlap = terms & (_terms(part) | _terms(context))
        score = cosine + .075 * min(4, len(overlap))
        if _INTRO.search(part):
            score -= .45
        if _DECISION.search(prior):
            score += .27
        if _TENTATIVE.search(part) and not _TENTATIVE.search(query):
            score -= .32
        if score > best:
            best, picked = score, (row, start, stop, clean)
    if picked is not None:
        row, start, stop, summary = picked
        hit.update(summary=summary, evidence=reference(row, message, start, stop).model_dump(mode="json"))
