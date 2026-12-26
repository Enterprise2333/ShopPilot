"""Serial runner for a fixed synthetic cohort. No prompts or model text in the report."""
from dataclasses import replace
from time import perf_counter

from shoppilot.chat import Session, Settings
from shoppilot import embedding
from .cases import KNOWLEDGE, RECOMMEND
from .score import aggregate, ratio, score
from .snapshot import sandbox


def timings(metrics):
    return {k: getattr(metrics, k) for k in (
        "elapsed_ms", "catalog_ms", "retrieval_ms", "model_ms",
        "model_calls", "input_tokens", "output_tokens")}


def independent_recall(kb):
    ranks = {}
    for i, step in enumerate(KNOWLEDGE, 1):
        hits = kb.search(step.text.removeprefix("知识 "), limit=5)
        ranks[f"knowledge-{i:02}"] = next((n for n, h in enumerate(hits, 1)
                                           if h["chunk_id"] == step.source), None)
    return {"ranks": ranks, "recall_at_5": ratio(sum(bool(r) for r in ranks.values()), len(ranks)),
            "top1": ratio(sum(r == 1 for r in ranks.values()), len(ranks))}


async def probe(kb, rag):
    # Keep these two local timings outside all task scores and API accounting.
    if kb.backend == "bge":
        embedding.encoder.cache_clear()
    result = {}
    for phase in ("cold_ms", "warm_ms"):
        start = perf_counter()
        session = Session(Settings(rag=rag))
        session.retrieval.kb = kb
        await session.ask(RECOMMEND[0].text)
        result[phase] = round((perf_counter() - start) * 1000, 3)
    return result


async def evaluate(tasks, settings, kb, items, rates=None, *, http_client=None):
    rows = []
    stop = False
    for task in tasks:
        session = Session(settings, http_client=http_client)
        session.retrieval.kb = kb
        interrupted = False
        for i, step in enumerate(task.steps, 1):
            row = dict(task=task.id, step=i, expected=step.labels, labels=(),
                       slots=(0, len(step.slots), 0), attempted=False, failures=["skipped"],
                       tools=False, retrieval=False)
            rows.append(row)
            if interrupted or stop:
                continue
            row["attempted"] = True
            try:
                turn = await session.ask(step.text)
            except Exception:
                m = session.last_failure
                if m is None or settings.mode == "mock" or m.failure in ("request_failed", "dependency"):
                    raise
                row.update(timings(m), failures=[m.failure])
                interrupted = True
                stop = m.failure in ("auth", "rate_limit", "provider_error", "connection", "timeout")
                continue
            row.update(timings(turn.metrics))
            row.update(score(step, turn, session.guard, items, settings.rag))
    return dict(summary=aggregate(tasks, rows, rates), rows=rows)


async def run(tasks, settings, modes, backend, rates):
    report = {}
    for mode in modes:
        with sandbox(backend) as (kb, items):
            local = await probe(kb, mode)
            group = await evaluate(tasks, replace(settings, rag=mode), kb, items, rates)
            group["local_probe"] = local
            if not report:
                recall = independent_recall(kb)
            report[mode] = group
            if group["summary"]["attempted"] != group["summary"]["turns"] or any(
                    r.get("outcome") is None for r in group["rows"]):
                break
    return report, recall
