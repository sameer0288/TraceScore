"""Provider-neutral LLM interface used by the evaluation pipeline."""
from dataclasses import dataclass, field
from typing import Any, Protocol


class LLMError(Exception):
    """A failed model call. `retriable` decides whether the retry policy tries again."""

    def __init__(self, code: str, message: str, retriable: bool, retry_after: float | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retriable = retriable
        self.retry_after = retry_after


@dataclass
class EvidenceItem:
    ref: str  # D1, D2 ... the only ids the model may cite
    chunk_id: int
    document_id: int
    title: str
    doc_type: str
    section: str | None
    text: str
    similarity: float


@dataclass
class TranscriptLine:
    index: int
    role: str
    name: str | None
    text: str


@dataclass
class LLMRequest:
    model: str
    system: str
    messages: list[dict]  # anthropic-style [{"role": "user", "content": "..."}]
    schema: dict
    effort: str | None = None
    max_tokens: int = 16000
    # structured context for offline mock models (real models only see system/messages)
    criteria: list[dict] = field(default_factory=list)
    transcript: list[TranscriptLine] = field(default_factory=list)
    evidence: list[EvidenceItem] = field(default_factory=list)


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    raw: Any = None


class Provider(Protocol):
    name: str

    def complete(self, req: LLMRequest, timeout: float) -> LLMResult: ...
