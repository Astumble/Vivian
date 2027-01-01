"""Bounded second pass for explicit, single-subject questions about a recorded fact."""
from dataclasses import dataclass
import json
import re
from .privacy import disclose
from .segments import reference, question, _SENTENCE

_PAST = re.compile(r"最初|最早|起初|原先|变更前|改变前|修改前|当初|一开始")
_NOW = re.compile(r"当前|现在|最新|现行|目前|最终|最后|生效|执行|更正后|改成了")
_REJECT = re.compile(r"不采纳|未采纳|没有采纳|没通过|没有通过|未通过|被否决|未获批准|不予采用|未采用")
_DRAFT = re.compile(r"待定|备选|仅供参考|候选|考虑中|建议|提议|打算|还在讨论|尚未确定|暂未确定")
_EXPIRE = re.compile(r"撤销|取消|作废|不再有效|已(?:经)?过期|已(?:经)?失效|停止执行|不再采用")
_UPDATE = re.compile(r"改为|改成|改用|调整为|变更为|更新为|更正|纠正|改至|取代|替换为|最终|正式采用|确定为|现为|应为|应该是|现行|最新确认")
_ORIGINAL = re.compile(r"起初|最初|原来|曾经|最早|原先|原定|最开始|只在.+有效")
_STOP = re.compile(r"尚未|仍未|暂未|待定|另行通知|没有确定|还没定")
_GENERIC = re.compile(r"安排|情况|计划|事情|内容|信息|进展|要求|意见|方案|规则|记录|建议|结果|资料|做法|细节|注意事项|变化|区别|相关|怎么|哪些|什么|哪里|谁|如何")
_NAME = r"[\w·\-]{2,35}"
_END = re.compile(r"(?:现在|当前|目前|最后|最终|原来)?(?:定的|定下的|定|用的|采用的|改成|改为|改到|选的|选了|选|按|为|叫|在|是|有)?(?:什么|哪|多少|几|谁|吗|呢|[?？])")
def parse(query):
    """Only recognize a literal subject plus a concrete field. Free-form queries stay on BGE."""
    q=query.strip(" \n。！")
    if len(q)>115 or re.search(r"与|以及|分别|对比|还有|为什么|推荐|你.*建议|还记得我|和.+的",q):
        return None
    history=bool(_PAST.search(q))
    current=bool(_NOW.search(q))
    q=re.sub(r"^(?:麻烦|请|帮我|你能|能否|回忆一下|回忆|查一下|告诉我|还记得|有关|关于|之前说的|上次说的|第一阶段的|之前的|最初的|原来的|[，, ])+","",q)
    m=re.match(f"({_NAME}?)(?:还没[\\w]{{1,10}}时|变更前|调整前|修改前|改变前)?[，, ]+(.+)",q)
    if m:
        who,field=m.groups()
        field=re.sub(r"^(?:还记得|目前|当前|最早|最初|原先|现在|当初|定的|定下的|的)+","",field)
    else:
        m=re.match(f"({_NAME}?)的(.+)",q)
        if not m:return None
        who,field=m.groups()
    who=re.sub(r"(?:最后用|最终选|最终选择|正式采用|最初|原来|起初|现在|目前|现行|最早定下|最终决定|当初|现在用|最新|当前)$","",who)
    field=re.sub(r"^(?:现行|目前|当前|最初|最早|最新|原来|最后|现在|最终)(?:的)?","",field)
    tail=_END.search(field)
    if not tail:return None
    field=field[:tail.start()].strip(" ，,？?")
    field=re.sub(r"(?:现在|当前|目前|最终|最后|原来|到底|究竟|应该|定的|定下的|按|改为|改成|执行|是|为|的)+$","",field)
    if not (2<=len(who)<=28 and 2<=len(field)<=22 and re.fullmatch(_NAME,field)):return None
    if who in {'我们','上次','之前','自己','这个','这里','今天'} or _GENERIC.fullmatch(field):return None
    return who,field,history,current

@dataclass
class Choice:
    facts: dict
    winner: str | None
    reason: str
    def apply(self,hits,chunks,ceiling,trace):
        trace['validity']=self.reason
        if not self.winner:return []
        selected=next((h for h in hits if h['id']==self.winner),None)
        if not selected:return []
        msg,begin,end,text,version=self.facts[self.winner]
        row=next((r for _,r in chunks.get(self.winner,[]) if r['message']==msg and r['level']==1
                  and r['version']==version and r['start']<=begin and end<=r['stop']),None)
        if row is None:return []
        clean=disclose(text,level=row['level'],ceiling=ceiling)
        if not clean:return []
        selected['summary']=clean
        selected['evidence']=reference(row,msg,begin,end).model_dump(mode="json")
        # Exclude contradictory or neighbouring objects from this single-field packet.
        return [selected]

def review(db,memory,query,keys):
    request=parse(query)
    if not request or not keys or memory.ceiling<1:return None
    who,field,past,current=request
    # Recover low-scored revisions from only the candidate threads. Validate the
    # project and privacy on both sides of the join before reading any text.
    notes=db.execute("""SELECT DISTINCT t.note FROM json_each(?) k
        CROSS JOIN sessions s ON s.id=k.value JOIN threads t ON t.id=s.id JOIN privacy p ON p.id=s.id
        WHERE s.project=? AND p.level=1 AND instr(s.prompt,?)>0 AND t.note IS NOT NULL LIMIT 9""",
        (json.dumps(list(keys)),memory.project,who)).fetchall()
    if not notes or len(notes)>8:return None
    ids=[r[0] for r in notes]
    rows=db.execute("""SELECT s.id,s.prompt,s.answer,n.version FROM json_each(?) k
        CROSS JOIN threads t INDEXED BY v15_previous ON t.note=k.value
        CROSS JOIN sessions s ON s.id=t.id JOIN privacy p ON p.id=s.id JOIN nodes n ON n.id=s.id
        WHERE s.project=? AND p.level=1 AND instr(s.prompt,?)>0
        ORDER BY s.created,s.rowid LIMIT 513""",(json.dumps(ids),memory.project,who)).fetchall()
    if len(rows)>512 or not rows:return None
    facts={}
    active=initial=None
    explicit=cancelled=partial=False
    tokens={field[i:i+2] for i in range(len(field)-1)}-{'的是','的那'}
    for key,prompt,answer,version in rows:
        if any(t in prompt or t in answer for t in tokens):partial=True
        for match in _SENTENCE.finditer(prompt):
            text=match.group()
            if who not in text or field not in text:continue
            partial=True
            if question(text):continue
            facts[key]=(0,match.start(),match.end(),text,version)
            if _REJECT.search(text):
                explicit=True
                continue
            updated=_UPDATE.search(text)
            if _EXPIRE.search(text) and (not updated or _STOP.search(text) or _EXPIRE.search(text).start()>updated.start()):
                explicit=cancelled=True
                active=None
                continue
            if _DRAFT.search(text) and not (updated and re.search(r"最终|正式采用|确定为",text)):
                explicit=True
                continue
            if updated or _ORIGINAL.search(text):explicit=True
            if not initial:initial=key
            if _ORIGINAL.search(text) and not updated and active:continue
            active=key
            cancelled=False
    if not facts:
        # With a known subject but no word overlap, refrain only on an explicit
        # lookup of a specific, unsupported attribute. Leave paraphrases alone.
        if not partial and len(field)>=4 and len(who)>=3 and not (current or past):
            return Choice({},None,'unsupported_attribute')
        return None
    if not (past or current or explicit):return None
    if past:return Choice(facts,initial,'historical')
    return Choice(facts,active,'withdrawn' if cancelled else 'current' if active else 'unconfirmed')
