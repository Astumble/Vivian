"""Only a single, local, explicit approval for an exact final reply can pay for fallback."""

import shutil

import pytest

from native_app.interaction.library import scope
from .test_inflight import prepare


class Twin:
    def __init__(self, speech, local, style="自然"):
        self.key = scope(speech.studio.snapshot(), style)
        self.local = local
        self.sent = []

    def synthesize(self, key, text, dest, consent):
        assert self.key == key and consent is True
        self.sent.append(text)
        shutil.copyfile(self.local.source, dest)


def fail_local(*args, **kwargs):
    raise RuntimeError("test unavailable")


def test_two_inconclusive_local_renders_still_try_the_consented_voice(tmp_path, monkeypatch):
    speech, models, ticket, sync = prepare(tmp_path)
    server = speech.cloud = Twin(speech, models)
    attempted = []
    render = speech._render

    def borderline(*a, **kw):
        if not kw.get("cloud"):
            attempted.append(a[0])
            return {"status": "review", "issues": ["无法确认音色"]}
        return render(*a, **kw)

    try:
        monkeypatch.setattr(speech, "_render", borderline)
        speech.say(ticket, models.line, cloud_consent=True)
        assert sync.wait(2), speech.route
        assert server.sent == [models.line] and attempted == [models.line] * 2
        assert speech.route == "cloud"
        assert not any(r["approved"] for r in speech.library.rows.values())
    finally:
        speech.close()


def test_exact_approved_reply_only_once_and_after_local_failure(tmp_path, monkeypatch):
    speech, models, ticket, sync = prepare(tmp_path)
    server = speech.cloud = Twin(speech, models)
    monkeypatch.setattr(models, "synthesize", fail_local)
    try:
        speech.reserve([models.line], confirm=True)
        speech.reply(ticket, "不是" + models.line)
        speech.job.result(2)
        assert server.sent == [] and not sync.is_set()
        assert speech.status()["reserved"] == [models.line]
        speech.reply(ticket, models.line)
        assert sync.wait(2), speech.route
        assert server.sent == [models.line]
        assert speech.status()["reserved"] == []
        speech.cancel(ticket)
        ticket = speech.timeline.begin("turn-2", "qa", "fish")
        speech.reply(ticket, models.line)
        speech.job.result(2)
        assert server.sent == [models.line]
    finally:
        speech.close()


def test_grants_cannot_follow_a_new_provider_or_bypass_consent(tmp_path, monkeypatch):
    speech, models, ticket, sync = prepare(tmp_path)
    try:
        with pytest.raises(PermissionError):
            speech.reserve([models.line], confirm=True)
        server = speech.cloud = Twin(speech, models, "低语")
        with pytest.raises(PermissionError):
            speech.reserve([models.line], confirm=True)
        server = speech.cloud = Twin(speech, models)
        with pytest.raises(PermissionError):
            speech.reserve([models.line])
        for invalid in ([""], ["本次仅限本地"], [models.line] * 25, ["字" * 73], [False], "text"):
            with pytest.raises(ValueError):
                speech.reserve(invalid, confirm=True)
        speech.reserve([models.line], confirm=True)
        other = speech.cloud = Twin(speech, models)
        assert speech.status()["reserved"] == []
        monkeypatch.setattr(models, "synthesize", fail_local)
        speech.reply(ticket, models.line)
        speech.job.result(2)
        assert not server.sent and not other.sent and not sync.is_set()
    finally:
        speech.close()


def test_not_yet_scheduled_manual_request_does_not_migrate(tmp_path, monkeypatch):
    speech, models, ticket, sync = prepare(tmp_path)
    try:
        queued = []
        monkeypatch.setattr(speech, "schedule", lambda fn, *a: queued.append((fn, a)))
        monkeypatch.setattr(models, "synthesize", fail_local)
        one = speech.cloud = Twin(speech, models)
        speech.say(ticket, models.line, cloud_consent=True)
        two = speech.cloud = Twin(speech, models)
        fn, args = queued.pop()
        fn(*args)
        assert not one.sent and not two.sent and not sync.is_set()
    finally:
        speech.close()
