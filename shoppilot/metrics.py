"""Per-request timings and optional allow-listed local event records."""
import asyncio
import hashlib
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from time import perf_counter
from uuid import uuid4

LOG = Path(__file__).resolve().parents[1] / "logs" / "events.jsonl"
_WRITE = Lock()
_current = ContextVar("shopping_metrics", default=None)


def failure_kind(error):
    if isinstance(error, asyncio.CancelledError):
        return "cancelled"
    if isinstance(error, TimeoutError) or "Timeout" in type(error).__name__:
        return "timeout"
    code = getattr(error, "status_code", None)
    if code in (401, 403):
        return "auth"
    if isinstance(code, int) and 500 <= code < 600:
        return "provider_error"
    if code == 429:
        return "rate_limit"
    if isinstance(error, ConnectionError) or type(error).__name__ in ("APIConnectionError", "ConnectError"):
        return "connection"
    if isinstance(error, ImportError):
        return "dependency"
    return "request_failed"


def write_event(event):
    """Diagnostics should never change the outcome of a shopping request."""
    try:
        record = {"time": datetime.now(timezone.utc).isoformat(), **event}
        with _WRITE:
            LOG.parent.mkdir(exist_ok=True, parents=True)
            with LOG.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        return True
    except (OSError, ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Metrics:
    request_id: str
    model: str
    outcome: str
    elapsed_ms: float
    model_ms: float
    retrieval_ms: float
    catalog_ms: float
    model_calls: int
    input_tokens: int | None
    output_tokens: int | None
    response_refs: tuple
    failure: str = ""


@dataclass
class Recorder:
    model: str
    request_id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=perf_counter)
    times: dict = field(default_factory=dict)
    responses: list = field(default_factory=list)
    inputs: int = 0
    outputs: int = 0
    usage_count: int = 0
    calls: int = 0

    @contextmanager
    def active(self):
        token = _current.set(self)
        try:
            yield
        finally:
            _current.reset(token)

    def response(self, result):
        # Keep a correlation hash, never the response body or raw vendor identifier.
        if result.id:
            self.responses.append(hashlib.sha256(str(result.id).encode()).hexdigest()[:16])
        usage = result.usage
        if usage and type(usage.input_tokens) is int and type(usage.output_tokens) is int:
            self.inputs += usage.input_tokens
            self.outputs += usage.output_tokens
            self.usage_count += 1

    def finish(self, outcome, failure=""):
        complete = self.calls == self.usage_count
        model = self.model if re.fullmatch(r"deepseek-[a-z0-9.-]{1,48}|mock", self.model) else "custom"
        return Metrics(self.request_id, model, outcome,
                       round((perf_counter() - self.started) * 1000, 3),
                       *(round(self.times.get(k, 0), 3) for k in ("model", "retrieval", "catalog")),
                       self.calls, self.inputs if complete else None, self.outputs if complete else None,
                       tuple(self.responses), failure)

    @staticmethod
    def save(metrics, session, rag, calls, sources):
        return write_event({"event": "turn", "session": session, "rag": rag, **asdict(metrics),
                            "tools": [(name, status) for name, _, status in calls],
                            "evidence": [hashlib.sha256(key.encode()).hexdigest()[:12] for key in sources]})


@contextmanager
def measure(part):
    recorder = _current.get()
    if recorder is None:
        yield None
        return
    if part == "model":
        recorder.calls += 1
    start = perf_counter()
    try:
        yield recorder
    finally:
        duration = (perf_counter() - start) * 1000
        recorder.times[part] = recorder.times.get(part, 0) + duration
