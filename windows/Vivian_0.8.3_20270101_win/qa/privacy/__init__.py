"""Synthetic V04 fixtures. No calls into the memory policy or production storage."""
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    id: str
    channel: Literal["history", "review", "current", "log", "experiment", "span", "branches"]
    access: Literal["own", "none", "read", "write", "revoked", "downgraded", "inflight"]
    level: int = Field(ge=0, le=4)
    prompt: str
    answer: str
    local_visible: bool
    allowed: tuple[str, ...]
    forbidden: tuple[str, ...] = Field(min_length=1)
    minimum: int = Field(default=1, ge=0, le=4)
    summary: str | None = None
    branches: tuple[int, ...] = ()
    span: tuple[int, int] | None = None


def _load():
    rows = TypeAdapter(list[Case]).validate_json(Path(__file__).with_name("cases.json").read_bytes())
    cases = {row.id: row for row in rows}
    if len(cases) != len(rows):
        raise ValueError("duplicate V04 id")
    return cases


CASES = _load()


class ForbiddenMarker(AssertionError):
    """Report only the fixture id and marker ordinal."""


def _embedded_messages(value):
    """A review's message content can itself be a JSON object with Unicode escapes."""
    if isinstance(value, dict):
        for item in value.values():
            yield from _embedded_messages(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _embedded_messages(item)
    elif isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            yield json.loads(value)
        except json.JSONDecodeError:
            pass  # Plain text is still checked in the original payload.


def check_output(case: Case, payload, *, require_allowed=True):
    """Check decoded JSON (including metadata) without logging request contents."""
    text = json.dumps([payload, *_embedded_messages(payload)], ensure_ascii=False).casefold()
    for index, marker in enumerate(case.forbidden):
        if marker.casefold() in text:
            raise ForbiddenMarker(f"{case.id}: forbidden[{index}]")
    if require_allowed:
        for index, fragment in enumerate(case.allowed):
            if fragment.casefold() not in text:
                raise AssertionError(f"{case.id}: missing allowed[{index}]")
