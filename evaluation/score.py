"""Independent checks on visible facts, observed actions and committed state."""
from collections import Counter
import inspect
import math
import re

from shoppilot.catalog import TOOLS

SIGNATURES = {fn.__name__: inspect.signature(fn) for fn in TOOLS}
LABELS = ("detail", "compare", "search", "recommend", "compatibility",
          "consult", "update", "feedback", "out_of_scope")
GUIDE = "search_knowledge"


def arguments_match(step, executed):
    if not step.tool:
        return not executed
    if len(executed) != 1 or executed[0][0] != step.tool:
        return False
    signature = SIGNATURES[step.tool]

    def normalize(args):
        bound = signature.bind(**args)
        bound.apply_defaults()
        return bound.arguments

    return normalize(step.args) == normalize(executed[0][1])


def product_checks(step, turn, items):
    actual = tuple(p["product_id"] for p in turn.products)
    ids = actual == step.items
    prices = True
    constraints = True
    for p in turn.products:
        key = p["product_id"]
        ref = items.get(key)
        if not ref:
            return False, False, False
        prices &= p["price_cny"] == ref["price_cny"]
        constraints &= all(p.get(k) == v for k, v in ref.items())
        if step.tool == "search_products":
            args = step.args
            constraints &= (ref["stock"] > 0 and ref["category"] == args["category"]
                            and args.get("min_price", 0) <= ref["price_cny"] <= args.get("max_price", math.inf)
                            and ref["weight_g"] <= args.get("max_weight_g", math.inf))
            for arg, column in (("brand", "brand"), ("sensor", "format"), ("condition", "condition"),
                                ("mount", "mount")):
                if args.get(arg):
                    constraints &= ref[column] == args[arg]
            if "camera_id" in args:
                body = items[args["camera_id"]]
                constraints &= bool(ref["mount"] and ref["mount"] == body["mount"]
                                    and (body["format"] != "FF" or ref["format"] == "FF"))
    # CLI text and UI cards must agree, including signed comparison deltas.
    if step.items:
        ids &= tuple(re.findall(r"[CL]\d{3}", turn.answer)) == step.items
        base = items[step.items[0]]
        quotes = []
        for key in step.items:
            ref = items[key]
            quotes.append(str(ref["price_cny"]))
            if step.tool == "compare_products":
                quotes.append(f'{ref["price_cny"] - base["price_cny"]:+d}')
        if step.tool == "compare_products":
            weights = [f'{items[k]["weight_g"] - base["weight_g"]:+d}' for k in step.items]
            constraints &= re.findall(r"([+-]\d+)\s*克", turn.answer) == weights
        prices &= re.findall(r"([+-]?\d+)\s*元", turn.answer) == quotes and not re.search("[￥¥]", turn.answer)
        if step.tool == "compare_products":
            for p in turn.products:
                prices &= p.get("price_delta_cny") == p["price_cny"] - base["price_cny"]
                constraints &= p.get("weight_delta_g") == p["weight_g"] - base["weight_g"]
    elif step.tool == "check_compatibility":
        ids &= tuple(re.findall(r"\b[CL]\d{3}\b", turn.answer)) == tuple(step.args.values())
        constraints &= (step.tool, ",".join(step.args.values()), step.fact) in turn.tools
    elif step.outcome == "empty":
        ids &= all(code == step.slots.get("camera_id") for code in re.findall(r"[CL]\d{3}", turn.answer))
        bounds = [str(step.slots[k]) for k in ("min_price", "max_price") if k in step.slots]
        prices &= re.findall(r"(\d+)\s*元", turn.answer) == bounds
    elif "consult" in step.labels:
        ids &= not re.search(r"[CL]\d{3}", turn.answer)
        prices &= not re.search(r"\d\s*元|[¥￥]", turn.answer)
    return ids, prices, constraints


def score(step, turn, guard, items, rag):
    names = [name for name, _, _ in turn.tools if name != GUIDE]
    searches = [status for name, _, status in turn.tools if name == GUIDE]
    wanted = bool(step.source)
    need_search = rag == "static" or (rag == "agentic" and wanted)
    policy_ok = (1 <= len(searches) <= (1 if rag == "static" else 3)) if need_search else not searches
    selected = names == ([step.tool] if step.tool else []) and policy_ok
    params = arguments_match(step, guard.executed) and all(s in ("OK", "NO_EVIDENCE") for s in searches)
    sources = {p["chunk_id"] for p in turn.sources}
    citations = set(re.findall(r"\[([^\[\]\n]+)\]", turn.answer))
    cited = citations <= sources and ("consult" not in step.labels or step.source in citations)
    ids, prices, hard = product_checks(step, turn, items)
    state = turn.state
    # A missing model call must not score as correct because the guard filled it in.
    raw_args = None
    if turn.metrics.model_calls and step.tool:
        raw_args = (not guard.used_plan and names == [step.tool]
                    and arguments_match(step, guard.proposed))
    expected_slots = set(step.slots.items())
    observed_slots = set(state.filters.items())
    checks = {
        "outcome": turn.metrics.outcome == step.outcome,
        "facts": not step.fact or bool(re.search(step.fact, turn.answer)),
        "source": not wanted or step.source in sources,
        "citation": cited,
        "tools": selected,
        "parameters": params,
        "ids": ids,
        "prices": prices,
        "hard": hard,
        "state": expected_slots == observed_slots and state.results == step.results
                 and state.feedback == step.feedback,
    }
    return dict(failures=[k for k, ok in checks.items() if not ok], outcome=turn.metrics.outcome,
                tools=selected, parameters=selected and params if step.tool or need_search or turn.tools else None,
                retrieval=bool(searches) == wanted, retrieval_calls=len(searches),
                citation=cited if "consult" in step.labels or citations else None,
                source=checks["source"] if wanted else None,
                ids=ids if step.tool or turn.products or not ids else None,
                prices=prices if step.items or turn.products or not prices else None,
                model_catalog_args=raw_args,
                hard=hard if step.tool in ("search_products", "check_compatibility") or turn.products else None,
                labels=turn.intents, slots=(len(expected_slots & observed_slots),
                                           len(expected_slots), len(observed_slots)),
                fallback=guard.used_plan and turn.metrics.model_calls > 0)


def percentile(values, q):
    if not values:
        return None
    return sorted(values)[math.ceil(len(values) * q) - 1]


def ratio(num, den):
    return round(num / den, 5) if den else None


def aggregate(tasks, rows, rates=None, local_rates=None):
    failed = {r["task"] for r in rows if r["failures"]}
    successes = len(tasks) - len(failed)
    groups = {}
    for task in tasks:
        g = groups.setdefault(task.group, {"passed": 0, "total": 0})
        g["total"] += 1
        g["passed"] += task.id not in failed
    f1 = {}
    for label in LABELS:
        gold = {i for i, r in enumerate(rows) if label in r["expected"]}
        pred = {i for i, r in enumerate(rows) if label in r["labels"]}
        f1[label] = ratio(2 * len(gold & pred), len(gold) + len(pred))
    active = [v for v in f1.values() if v is not None]
    tp, expected, observed = (sum(r["slots"][i] for r in rows) for i in range(3))
    scores = {}
    for name in ("tools", "parameters", "model_catalog_args", "retrieval", "citation", "source",
                 "ids", "prices", "hard"):
        values = [r[name] for r in rows if r.get(name) is not None]
        scores[name] = dict(correct=sum(values), total=len(values), rate=ratio(sum(values), len(values)))
    tokens = {}
    for field in ("input_tokens", "output_tokens"):
        counts = [r.get(field) for r in rows if r["attempted"]]
        tokens[field] = sum(counts) if None not in counts else None
    cost = None
    if rates and None not in tokens.values():
        cost = (tokens["input_tokens"] * rates[0] + tokens["output_tokens"] * rates[1]) / 1e6
    total = None
    if cost is not None and local_rates is not None:
        total = cost + sum(r.get("retrieval_calls", 0) * local_rates[0] +
                           r["attempted"] * local_rates[1] for r in rows)
    latencies = {}
    for field in ("elapsed_ms", "model_ms", "retrieval_ms", "catalog_ms"):
        values = [r[field] for r in rows if r.get(field) is not None]
        latencies[field] = {"p50": percentile(values, .50), "p95": percentile(values, .95)}
    return dict(tasks=len(tasks), passed=successes, success=ratio(successes, len(tasks)),
                meets_targets=(len(tasks) == 100 and successes >= 85 and
                               all("outcome" in r for r in rows) and
                               all(scores[k]["rate"] == 1 for k in ("hard", "ids", "prices"))),
                groups=groups, turns=len(rows), attempted=sum(r["attempted"] for r in rows),
                intent_macro_f1=ratio(sum(active), len(active)), per_intent=f1,
                slot_f1=ratio(2 * tp, expected + observed), checks=scores, latency=latencies,
                failures=dict(Counter(k for r in rows for k in r["failures"])),
                model_calls=sum(r.get("model_calls", 0) for r in rows),
                retrieval_calls=sum(r.get("retrieval_calls", 0) for r in rows),
                plan_fallbacks=sum(bool(r.get("fallback")) for r in rows), retries=0,
                **tokens, estimated_api_cny=cost,
                api_cny_per_success=cost / successes if cost is not None and successes else None,
                total_cny_per_success=total / successes if total is not None and successes else None)
