"""Versioned memory wire messages. Scope is assigned by the host, never the client."""
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

Key = Annotated[str, Field(min_length=1, max_length=256, pattern=r"\S")]
Revision = Annotated[int, Field(ge=0)]


class Message(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", allow_inf_nan=False)
    version: Literal["1"]
    project_id: Key


class Recall(Message):
    kind: Literal["recall"]
    query: Annotated[str, Field(min_length=1, pattern=r"\S")]
    note_id: Key | None = None


class TurnCommitted(Message):
    kind: Literal["turn"]
    event_id: Key
    turn_id: Key
    note_id: Key
    parent_id: Key | None = None
    previous_id: Key | None = None
    message_ids: Annotated[tuple[Key, ...], Field(min_length=1)]
    occurred_at: AwareDatetime

    @model_validator(mode="after")
    def validate_links(self) -> Self:
        if self.turn_id in (self.previous_id, self.parent_id):
            raise ValueError("SELF_LINK")
        if len(set(self.message_ids)) != len(self.message_ids):
            raise ValueError("DUPLICATE_MESSAGE")
        return self


class Feedback(Message):
    kind: Literal["feedback"]
    event_id: Key
    anchor: Key
    target: Key
    sign: Annotated[int, Field(ge=-1, le=1)]
    confidence: Annotated[float, Field(gt=0, le=1)]
    origin: Literal["user", "test", "model"]
    observed_version: Revision

    @model_validator(mode="after")
    def validate_link(self) -> Self:
        if not self.sign or self.anchor == self.target:
            raise ValueError("INVALID_LINK")
        return self


class Retract(Message):
    kind: Literal["retract"]
    event_id: Key
    retracts: Key

    @model_validator(mode="after")
    def validate_target(self) -> Self:
        if self.retracts == self.event_id:
            raise ValueError("SELF_RETRACT")
        return self


class Scope(Message):
    """Construct from trusted host settings only. Excluded from the wire union."""
    readable: tuple[Key, ...]
    writable: tuple[Key, ...]
    privacy: Annotated[int, Field(ge=0, le=4)]
    policy_version: Key
    purpose: Literal["recall", "learn", "research", "manage"]

    @model_validator(mode="after")
    def validate_projects(self) -> Self:
        if self.project_id not in self.readable or not set(self.writable).issubset(self.readable):
            raise ValueError("INVALID_SCOPE")
        return self

    def require(self, message: Message, *, write=False) -> None:
        if message.project_id not in (self.writable if write else self.readable):
            raise PermissionError("PROJECT_DENIED")
        if getattr(message, "level", 0) > self.privacy:
            raise PermissionError("PRIVACY_DENIED")


class Embedding(Message):
    kind: Literal["embedding"]
    source_id: Key
    source_version: Revision
    encoder_id: Key
    revision: Key
    dimension: Annotated[int, Field(gt=0)]
    role: Literal["query", "document"]
    values: tuple[float, ...]

    @model_validator(mode="after")
    def validate_vector(self) -> Self:
        if self.dimension != len(self.values) or not any(self.values):
            raise ValueError("INVALID_VECTOR")
        return self


class Evidence(Message):
    kind: Literal["evidence"]
    evidence_id: Key
    session_id: Key
    message_id: Key
    span: tuple[Revision, Revision]
    source_version: Revision
    level: Annotated[int, Field(ge=0, le=4)]
    valid_from: AwareDatetime | None = None
    valid_to: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.span[0] >= self.span[1]:
            raise ValueError("INVALID_SPAN")
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("INVALID_INTERVAL")
        return self


class SpaceSnapshot(Message):
    kind: Literal["snapshot"]
    snapshot_id: Key
    encoder_id: Key
    encoder_revision: Key
    algorithm_revision: Key
    dimension: Annotated[int, Field(gt=0)]
    watermark: Revision
    index_generation: Revision

    def check(self, embedding: Embedding) -> None:
        if (embedding.project_id, embedding.encoder_id, embedding.revision, embedding.dimension) != (
                self.project_id, self.encoder_id, self.encoder_revision, self.dimension):
            raise ValueError("INCOMPATIBLE_SPACE")


class Candidate(Message):
    kind: Literal["candidate"]
    session_id: Key
    evidence_ids: Annotated[tuple[Key, ...], Field(min_length=1)]
    routes: dict[Key, float]
    score: float
    conflict: bool
    snapshot_id: Key

    def check(self, scope: Scope, snapshot: SpaceSnapshot, evidence: list[Evidence]) -> None:
        scope.require(self)
        if (snapshot.project_id, snapshot.snapshot_id) != (self.project_id, self.snapshot_id):
            raise ValueError("STALE_SNAPSHOT")
        keys = {item.evidence_id for item in evidence}
        if keys != set(self.evidence_ids) or len(keys) != len(evidence) or len(keys) != len(self.evidence_ids):
            raise ValueError("INVALID_EVIDENCE")
        for item in evidence:
            scope.require(item)
            if (item.project_id, item.session_id) != (self.project_id, self.session_id):
                raise ValueError("SOURCE_MISMATCH")


class Reservation(Message):
    kind: Literal["reservation"]
    job_id: Key
    maximum: Revision
    currency_unit: Literal["micro-CNY"]
    period: Key
    actual: Revision | None = None
    state: Literal["reserved", "settled", "uncertain"]

    @model_validator(mode="after")
    def validate_settlement(self) -> Self:
        if (self.state == "settled") != (self.actual is not None):
            raise ValueError("INVALID_SETTLEMENT")
        if self.actual is not None and self.actual > self.maximum:
            raise ValueError("OVER_BUDGET")
        return self


class Evaluation(Message):
    kind: Literal["evaluation"]
    run_id: Key
    build: Key
    dataset: Key
    profile: Key
    metrics: dict[Key, float]
    violations: tuple[Key, ...]
    fallback_id: Key


Wire = Annotated[Recall | TurnCommitted | Feedback | Retract | Embedding | Evidence | SpaceSnapshot | Candidate | Reservation | Evaluation, Field(discriminator="kind")]
adapter = TypeAdapter(Wire)


def decode(raw: str | bytes) -> Wire:
    return adapter.validate_json(raw)
