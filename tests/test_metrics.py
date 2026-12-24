import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shoppilot.chat import Session, Settings
from shoppilot.metrics import Recorder, measure


class MetricsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "logs" / "test.jsonl"
        self.enterContext(patch("shoppilot.metrics.LOG", self.path))

    def events(self):
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]

    async def test_independent_snapshots_and_timers(self):
        a, b = Session(Settings()), Session(Settings())
        first, second = await asyncio.gather(a.ask("查询 L001"), b.ask("什么是等效焦距？"))
        self.assertNotEqual(first.metrics.request_id, second.metrics.request_id)
        self.assertEqual(first.metrics.model_calls, 0)
        self.assertEqual(first.metrics.retrieval_ms, 0)
        self.assertGreater(first.metrics.catalog_ms, 0)
        self.assertGreater(second.metrics.retrieval_ms, 0)
        self.assertEqual(second.metrics.catalog_ms, 0)
        self.assertGreaterEqual(second.metrics.elapsed_ms, second.metrics.retrieval_ms)
        a.guard.result["price_cny"] = 1
        self.assertEqual(first.products[0]["price_cny"], 6499)
        empty = await a.ask("搜索 镜头 预算=1")
        self.assertFalse(empty.products)
        self.assertEqual(empty.metrics.outcome, "empty")
        self.assertFalse(self.path.exists())

    async def test_log_and_feedback_have_no_dialogue(self):
        s = Session(Settings(log_events=True, key="not-for-logs"))
        t = await s.ask("私密内容 123456789 查询 L001")
        rid = t.metrics.request_id
        for vote in [1, 1, 0, None]:
            s.rate(rid, vote)
        events = self.events()
        self.assertEqual([e["event"] for e in events], ["turn", "feedback", "feedback", "feedback"])
        self.assertEqual([e["vote"] for e in events[1:]], [1, 0, None])
        self.assertTrue(all(event["request_id"] == rid for event in events))
        for secret in ("L001", "6499", "私密内容", "123456789", "not-for-logs"):
            self.assertNotIn(secret, str(events))
        s.reset()
        self.assertFalse(s.feedback)
        with self.assertRaises(ValueError):
            s.rate(rid, 1)

    async def test_error_metrics_and_no_implicit_retry(self):
        s = Session(Settings(log_events=True))
        previous = s.session_id
        with patch.object(s.backend, "reply", side_effect=TimeoutError("secret text")) as reply:
            with self.assertRaises(TimeoutError):
                await s.ask("L001")
            reply.assert_awaited_once()
        self.assertNotEqual(previous, s.session_id)
        self.assertFalse(s.turns)
        self.assertEqual(s.last_failure.failure, "timeout")
        self.assertEqual(self.events()[0]["session"], previous)
        self.assertNotIn("secret text", str(self.events()))
        resumed = await s.ask("L002")
        self.assertIsNone(s.last_failure)
        self.assertEqual(resumed.metrics.outcome, "ok")

    async def test_missing_usage_and_logging_failure(self):
        r = Recorder("deepseek-v4-pro")
        with r.active(), measure("model"):
            pass
        self.assertIsNone(r.finish("failed").input_tokens)
        with patch("shoppilot.metrics.LOG", self.path.parent.parent):
            s = Session(Settings(log_events=True))
            t = await s.ask("查询 L002")
            self.assertIn("7499", t.answer)
            self.assertTrue(s.log_failed)
