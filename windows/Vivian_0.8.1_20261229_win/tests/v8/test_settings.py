import pytest


def test_private_settings_are_not_plaintext(tmp_path):
    from vivian_settings import save, load
    path = tmp_path / "keys"
    assert load(path) == {}
    config = dict(chat="sk-" + "mock-secret-01-" * 3 + "end")
    save(config, path)
    assert load(path) == config
    assert b"secret" not in path.read_bytes()
    with pytest.raises(ValueError):
        save(dict(config, endpoint="https://other.invalid"), path)
    assert load(path) == config


@pytest.mark.parametrize("bad_key", [
    "sk-synthetic0000000\x00tainted0000000000000",
    "sk-incomplete", "sk-test...masked000000000000000000",
    "sk-masked**************0000000000000000",
    "sk-spaces within the value000000000000",
    "sk-newline\r\nnext-command00000000000000",
    "https://api.deepseek.com/anthropic", "sk-测试00000000000000000000000000000",
])
def test_bad_paste_never_overwrites_saved_chat_key(tmp_path, bad_key):
    from vivian_settings import save, load
    file = tmp_path / "test.dpapi"
    original = dict(chat="sk-" + "mock-secret-02-" * 3 + "end")
    save(original, file)
    before = file.read_bytes()
    with pytest.raises(ValueError) as failure:
        save({"chat": bad_key}, file)
    assert bad_key not in str(failure.value)
    assert file.read_bytes() == before and load(file) == original
    save({}, file)
    assert load(file) == {}


def test_reprompt_bad_console_paste_without_printing_or_replacing_key(tmp_path, capsys):
    from vivian_settings import configure, save, load
    path = tmp_path / "keyfile"
    saved = "sk-" + "mock-secret-03-" * 3 + "end"
    save({"chat": saved}, path)
    good = "sk-" + "mock-secret-04-" * 3 + "end"
    entries = iter(["broken\x00paste", good, ""])

    def enter(prompt):
        text = next(entries)
        if text:
            assert load(path) == {"chat": saved}
        return text

    configure(path, enter)
    assert load(path) == {"chat": good}
    logs = capsys.readouterr().out
    assert "重新粘贴" in logs and "已保存" in logs
    assert all(k not in logs for k in ("broken", saved, good))


def test_legacy_paste_reports_problem_even_if_user_skips(tmp_path, capsys):
    import json
    from vivian_settings import configure, _transform
    path = tmp_path / "keys"
    blob = _transform(json.dumps({"chat": "bad\x00paste"}).encode(), True)
    path.write_bytes(blob)
    configure(path, lambda _: "")
    assert path.read_bytes() == blob
    logs = capsys.readouterr().out
    assert "格式异常" in logs and "已设置" not in logs and "bad" not in logs


@pytest.mark.parametrize("status, description", [
    (200, "验证通过"), (401, "认证失败"), (402, "余额不足"),
    (429, "请求过于频繁"), (503, "服务暂时不可用"), (302, "未通过验证"),
])
def test_opt_in_probe_only_reads_model_list(status, description):
    import httpx
    from vivian_settings import check_access
    key = "sk-" + "mock-secret-05-" * 3 + "end"
    calls = []

    def provider(request):
        calls.append(request)
        assert request.url == "https://api.deepseek.com/models"
        assert request.headers["authorization"] == "Bearer " + key
        assert request.method == "GET" and not request.content
        return httpx.Response(status, headers={"location": "https://other.invalid"},
                              json={"data": [{"id": "deepseek-flash"}], "message": key})

    result = check_access(key, transport=httpx.MockTransport(provider))
    assert description in result and key not in result and len(calls) == 1
