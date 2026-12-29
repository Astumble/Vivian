"""Project-scoped encoder.v1 factories. Registration belongs to the host."""
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from hashlib import sha256
import math
from numbers import Real
from pathlib import Path
from typing import Literal, Protocol

from contracts.v1 import Embedding, Recall, Scope
from .. import Context
from ... import personal
from ...memory import features

type Encode = Callable[[str], Iterable[float]]


def _unit(vector: Iterable[float], dimension: int) -> tuple[float, ...]:
    values = tuple(vector)
    if len(values) != dimension or any(isinstance(x, bool) or not isinstance(x, Real)
                                       or not math.isfinite(x) for x in values):
        raise ValueError("INVALID_VECTOR")
    # Scale first to preserve direction even for very small or large floats.
    scale = max(map(abs, map(float, values)), default=0)
    if not scale:
        raise ValueError("INVALID_VECTOR")
    scaled = tuple(float(x) / scale for x in values)
    length = math.hypot(*scaled)
    return tuple(x / length for x in scaled)


@dataclass(frozen=True)
class LocalEncoder:
    scope: Scope
    encoder_id: str
    revision: str
    dimension: int
    encode_query: Encode
    encode_document: Encode
    fallback_reason: str | None = None

    def __post_init__(self):
        if type(self.dimension) is not int or self.dimension <= 0:
            raise ValueError("INVALID_DIMENSION")

    def query(self, request: Recall) -> Embedding:
        self.scope.require(request)
        source = "query:" + sha256(request.query.encode()).hexdigest()
        return self._embed(request.project_id, source, 0, "query", request.query)

    def document(self, source: str, version: int, text: str) -> Embedding:
        return self._embed(self.scope.project_id, source, version, "document", text)

    def _embed(self, project: str, source: str, version: int,
               role: Literal["query", "document"], text: str) -> Embedding:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("EMPTY_TEXT")
        encode = self.encode_query if role == "query" else self.encode_document
        values = _unit(encode(text), self.dimension)
        return Embedding(version="1", kind="embedding", project_id=project,
                         source_id=source, source_version=version, role=role,
                         encoder_id=self.encoder_id, revision=self.revision,
                         dimension=self.dimension, values=values)


def _hash(text: str):
    return personal.encode(features(text))


def hash_encoder(ctx: Context) -> LocalEncoder:
    return LocalEncoder(ctx.scope, "hash384-v1", "v1", personal.INPUT, _hash, _hash)



def mock_encoder(ctx: Context, *, dimension: int = 32) -> LocalEncoder:
    """Identical text maps to identical coordinates. No semantic similarity implied."""
    from hashlib import shake_256

    def simulate(text: str):
        return (byte - 127.5 for byte in shake_256(text.encode()).digest(dimension))

    return LocalEncoder(ctx.scope, "mock-shake256", "v1", dimension, simulate, simulate)


class ChineseModel(Protocol):
    """Minimal interface of a preloaded local sentence embedding model."""

    def get_sentence_embedding_dimension(self) -> int: ...
    def encode(self, text: str) -> Iterable[float]: ...


def bge_zh_encoder(ctx: Context, *, load_model: Callable[[], ChineseModel | None],
                   revision: str) -> LocalEncoder:
    """The trusted host supplies an offline loader for bge-small-zh-v1.5."""
    try:
        model = load_model()
    except FileNotFoundError:
        model = None
    except ImportError:
        return replace(hash_encoder(ctx), fallback_reason="RUNTIME_MISSING")
    if model is None:
        return replace(hash_encoder(ctx), fallback_reason="MODEL_MISSING")

    def query(text: str):
        return model.encode("为这个句子生成表示以用于检索相关文章：" + text)

    return LocalEncoder(ctx.scope, "bge-small-zh-v1.5", revision,
                        model.get_sentence_embedding_dimension(), query, model.encode)


def local_bge(ctx: Context, directory: Path, *, revision: str) -> LocalEncoder:
    """Trusted host only. No repository IDs, remote code or network fallback."""
    if not isinstance(directory, Path) or not directory.is_absolute() or directory.drive.startswith("\\\\"):
        raise ValueError("LOCAL_MODEL_REQUIRED")

    def load():
        if not directory.is_dir():
            return None
        from sentence_transformers import SentenceTransformer
        return SentenceTransformer(str(directory.resolve(strict=True)), device="cpu",
                                   local_files_only=True, trust_remote_code=False)

    return bge_zh_encoder(ctx, load_model=load, revision=revision)
