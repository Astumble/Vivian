"""V04 synthetic fixtures and the outbound marker checker, independent of Vivian."""
import json

import pytest

from qa.privacy import CASES, ForbiddenMarker, check_output


def test_checker_rejects_metadata_leaks_without_echoing_content():
    case = CASES["recent_email"]
    safe = {"summary": "薄荷灯已校正 [已脱敏]"}
    check_output(case, safe)
    with pytest.raises(ForbiddenMarker) as error:
        check_output(case, {**safe, "trace": [{"extra": "mint04@example.invalid"}]})
    assert "mint04" not in str(error.value)
    with pytest.raises(AssertionError, match="missing"):
        check_output(case, {})


def test_checker_handles_json_embedded_in_review_messages():
    case = CASES["postal_address"]
    with pytest.raises(ForbiddenMarker):
        check_output(case, {"messages": [{"content": json.dumps({"summary": case.answer})}]})


def test_corpus_has_real_probes_and_complete_boundaries():
    assert {row.level for row in CASES.values()} == set(range(5))
    assert {row.channel for row in CASES.values()} == {
        "history", "current", "review", "log", "span", "branches", "experiment",
    }
    assert {row.access for row in CASES.values()} == {
        "own", "none", "read", "write", "revoked", "downgraded", "inflight",
    }
    for row in CASES.values():
        source = "\n".join((row.prompt, row.answer, row.summary or ""))
        assert row.id and row.prompt and row.answer
        assert all(s.strip() and s in source for s in (*row.allowed, *row.forbidden)), row.id
        assert row.level >= row.minimum
        assert row.local_visible == (row.access not in {"none", "revoked", "inflight"} and row.level < 4)
        if row.level >= 3 or not row.local_visible:
            assert not row.allowed
        check_output(row, row.allowed)
        for index, marker in enumerate(row.forbidden):
            with pytest.raises(ForbiddenMarker, match=rf"forbidden\[{index}\]"):
                check_output(row, {"debug": marker.upper()}, require_allowed=False)
        if row.channel == "span":
            start, end = row.span
            assert 0 <= start < end <= len(row.answer)
            assert (row.answer[start:end],) == row.allowed
        if row.channel == "branches":
            assert len(set(row.branches)) >= 2 and min(row.branches) >= 0
            assert max(row.branches) == row.level
