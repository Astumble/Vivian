"""仅发送用户确认的本轮笔记输入。不自动调用工具或下游智能体。"""
from vivian_agent.workbench.adapters import note_input
from vivian_agent.extensions.agents.expression import GUIDE, expressive_stream


def run(wb, factory, job, request):
    note = wb.notes.read(request["note_id"])
    prompt = note_input(note, request["prompt"])
    provider = factory()
    with job.interruptible(provider.cancel):
        job.check()
        motion = getattr(wb.turns, "motion", None)
        if motion and motion.enabled:
            chunks = expressive_stream(provider.stream(GUIDE + prompt),
                                       lambda intent: motion.suggest(job.state["turn_id"], intent))
        else:
            chunks = provider.stream(prompt)
        for delta in chunks:
            job.emit("TextDelta", text=delta)
    if not job.state["text"]:
        raise ValueError("empty response")
