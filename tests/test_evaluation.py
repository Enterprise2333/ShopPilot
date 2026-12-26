import importlib.util
import json
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from evaluation.cases import TASKS, RECOMMEND, KNOWLEDGE, Task
from evaluation.run import evaluate, run
from evaluation.score import score, percentile
from evaluation.snapshot import sandbox
from shoppilot import catalog
from shoppilot.chat import Session, Settings


class Benchmark(unittest.IsolatedAsyncioTestCase):
    def test_cohort_and_manifest(self):
        from collections import Counter
        self.assertEqual(Counter(t.group for t in TASKS),
                         dict(product=20, knowledge=20, recommend=20, modify=15, hops=15, error=10))
        self.assertEqual(len({t.id for t in TASKS}), 100)
        self.assertEqual(len({tuple(s.text for s in t.steps) for t in TASKS}), 100)
        self.assertEqual(sum(len(t.steps) for t in TASKS), 143)
        with patch("evaluation.snapshot.PINNED", {}), self.assertRaises(ValueError):
            with sandbox("lexical"):
                self.fail("snapshot drift")
        self.assertEqual(percentile(list(range(20)), .95), 18)

    async def test_closed_loop(self):
        old = catalog.DB
        groups, recall = await run(TASKS, Settings(), ("disabled", "static", "agentic"), "lexical", None)
        self.assertEqual(catalog.DB, old)
        self.assertEqual(len(recall["ranks"]), 20)
        self.assertEqual(recall["recall_at_5"], 1)
        for mode, data in groups.items():
            summary = data["summary"]
            self.assertEqual(summary["attempted"], 143)
            self.assertEqual(summary["model_calls"], 0)
            self.assertIsNone(summary["api_cny_per_success"])
            self.assertIsNone(summary["checks"]["model_catalog_args"]["rate"])
            for key in ("hard", "prices", "ids"):
                self.assertEqual(summary["checks"][key]["rate"], 1)
            self.assertNotIn("查询 L001", json.dumps(data, ensure_ascii=False))
            self.assertEqual(summary["retrieval_calls"], {"static": 143, "disabled": 0, "agentic": 37}[mode])
        self.assertGreaterEqual(groups["agentic"]["summary"]["passed"], 85)
        self.assertEqual(groups["disabled"]["summary"]["groups"]["knowledge"]["passed"], 0)

    async def test_corrupted_facts_are_not_accepted(self):
        with sandbox("lexical") as (kb, items):
            session = Session(Settings())
            session.retrieval.kb = kb
            step = RECOMMEND[0]
            turn = await session.ask(step.text)

            def failures(t):
                return score(step, t, session.guard, items, "agentic")["failures"]

            self.assertFalse(failures(turn))
            self.assertIn("prices", failures(replace(turn, answer=turn.answer.replace("6499", "1"))))
            self.assertIn("ids", failures(replace(turn, answer=turn.answer + " L999")))
            self.assertIn("source", failures(replace(turn, sources=())))
            self.assertIn("tools", failures(replace(turn, tools=())))
            tampered = deepcopy(turn)
            tampered.products[0]["weight_g"] = 0
            self.assertIn("hard", failures(tampered))
            session.guard.executed[0][1]["max_price"] = 50000
            self.assertIn("parameters", failures(turn))
            step = KNOWLEDGE[0]
            t = await session.ask(step.text)
            for answer in ("裁切系数", "裁切系数 [fake-1]", "裁切系数 [focal-1] [fake-1]"):
                self.assertIn("citation", failures(replace(t, answer=answer)))

    async def test_one_wrong_turn_fails_the_whole_task(self):
        with sandbox("lexical") as (kb, items):
            task = next(t for t in TASKS if t.id == "modify-10")
            wrong = replace(task, steps=(replace(task.steps[0], fact="wrong"), task.steps[1]))
            result = await evaluate([wrong], Settings(), kb, items)
            self.assertEqual(result["summary"]["passed"], 0)
            self.assertEqual(result["rows"][0]["failures"], ["facts"])
            self.assertFalse(result["rows"][1]["failures"])

    async def test_exclusive_bound_and_static_miss(self):
        with sandbox("lexical") as (kb, _):
            s = Session(Settings(rag="static"))
            s.retrieval.kb = kb
            self.assertEqual((await s.ask("L001")).metrics.outcome, "ok")
            t = await s.ask("推荐机身，限重不到375克，预算5000")
            self.assertEqual(t.state.filters["max_weight_g"], 374)
            self.assertFalse(t.products)


@unittest.skipUnless(importlib.util.find_spec("agentscope"), "install agentscope")
class OnlineBenchmark(unittest.IsolatedAsyncioTestCase):
    cfg = Settings(mode="deepseek", key="dummy", temperature=0.0)

    async def test_fail_closed_and_stop_on_503(self):
        import httpx
        sent = []

        def fail(request):
            sent.append(request)
            return httpx.Response(503, json={"error": {"message": "not for report"}})

        with sandbox("lexical") as (kb, items):
            async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
                data = await evaluate(TASKS[:3], self.cfg, kb, items, [1, 1], http_client=client)
        self.assertEqual(len(sent), 1)
        self.assertEqual(data["summary"]["failures"], {"provider_error": 1, "skipped": 2})
        self.assertIsNone(data["summary"]["estimated_api_cny"])
        self.assertNotIn("not for report", str(data))

    async def test_model_errors_and_cost_are_visible_after_policy_correction(self):
        import httpx
        sent = []

        def reply(request):
            data = json.loads(request.content)
            sent.append(data)
            msg = {"role": "assistant", "content": "incorrect", "reasoning_content": "test"}
            if len(sent) == 1:
                args = {"camera_id": "C005", "category": "lens", "max_price": 50000}
                msg.update(content=None, tool_calls=[dict(id="wrong", type="function",
                           function=dict(name="search_products", arguments=json.dumps(args)))])
            return httpx.Response(200, json={"id": "demo", "object": "chat.completion", "created": 1,
                "model": data["model"], "choices": [{"index": 0, "message": msg,
                "finish_reason": "tool_calls" if len(sent) == 1 else "stop"}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 8, "total_tokens": 38}})

        task = Task("price", "recommend", (RECOMMEND[7],))
        with sandbox("lexical") as (kb, items):
            async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
                data = await evaluate([task, TASKS[0]], self.cfg, kb, items, [1, 2],
                                      local_rates=[0, .001], http_client=client)
        self.assertEqual(len(sent), 3)
        self.assertTrue(all(req["temperature"] == 0 for req in sent))
        summary = data["summary"]
        self.assertEqual(summary["checks"]["model_catalog_args"]["rate"], 0)
        self.assertEqual(summary["checks"]["parameters"]["rate"], 1)
        self.assertEqual(summary["plan_fallbacks"], 1)
        self.assertEqual(summary["passed"], 2)
        self.assertAlmostEqual(summary["api_cny_per_success"], 69e-6)
        self.assertAlmostEqual(summary["total_cny_per_success"], .001069)
        self.assertNotIn("dummy", str(data))
