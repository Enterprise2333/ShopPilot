"""No external calls. Test the real SDK against a scripted DeepSeek HTTP transport."""
import importlib.util
import json
import unittest
from unittest.mock import patch

from shoppilot.chat import Session, Settings


@unittest.skipUnless(importlib.util.find_spec("agentscope"), "install agentscope")
class SDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_static_and_disabled_schemas(self):
        import httpx
        requests = []

        def handle(req):
            data = json.loads(req.content)
            requests.append(data)
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 1,
                "model": data["model"], "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "参考 [fake-1]",
                                "reasoning_content": "test"}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 8, "total_tokens": 38},
            })

        for mode in ("static", "disabled"):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                cfg = Settings(mode="deepseek", key="test", rag=mode)
                turn = await Session(cfg, http_client=client).ask("等效焦距是什么")
                self.assertNotIn("fake-1", turn.answer)
                self.assertEqual(bool(turn.sources), mode == "static")
                self.assertEqual("focal-1" in str(requests[-1]["messages"]), mode == "static")
                names = {t["function"]["name"] for t in requests[-1]["tools"]}
                self.assertNotIn("search_knowledge", names)
                self.assertIn("search_products", names)

    async def test_interrupted_provider_is_not_retried(self):
        import httpx
        requests = []

        def unavailable(req):
            requests.append(req)
            return httpx.Response(503, json={"error": {"message": "secret", "type": "server_error"}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as client:
            chat = Session(Settings(mode="deepseek", key="test"), http_client=client)
            with self.assertRaises(Exception) as captured:
                await chat.ask("查询 L001")
            self.assertEqual(captured.exception.status_code, 503)
            self.assertEqual(len(requests), 1)
            self.assertEqual(chat.last_failure.failure, "provider_error")
            self.assertEqual(chat.last_failure.model_calls, 1)
            self.assertIsNone(chat.last_failure.input_tokens)
            self.assertFalse(chat.turns)
            self.assertNotIn("secret", repr(chat.last_failure))

    async def test_tool_roundtrip(self):
        import httpx
        requests = []
        steps = [
            ("什么是等效焦距", "search_knowledge", {"query": "等效焦距"}, "focal-1"),
            ("查询 L001", "get_product_detail", {"product_id": "L001"}, "1135"),
            ("它多重？", None, {}, "1135"),
            ("拍飞机，A7M3 限 8000", "search_products",
             {"category": "lens", "query": "航空", "max_price": 8000, "camera_id": "C001",
              "prefer_light": True}, "7499"),
            ("查两款详情", "get_product_details", {"product_ids": ["L001", "L002"]}, "1725"),
            ("比较重量", "compare_products", {"product_ids": ["L001", "L002"]}, "590"),
            ("C001 和 L007 呢", "check_compatibility",
             {"camera_id": "C001", "lens_id": "L007"}, "crop_required"),
        ]

        def handle(req):
            data = json.loads(req.content)
            requests.append(data)
            message = {"role": "assistant", "content": expected, "reasoning_content": "test"}
            finish = "stop"
            if name and len(requests) == start + 1:
                finish = "tool_calls"
                message.update(content=None, tool_calls=[{
                    "id": f"call_{start}", "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }])
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 1,
                "model": data["model"], "choices": [{"index": 0, "message": message,
                                                     "finish_reason": finish}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 8, "total_tokens": 38},
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            chat = Session(Settings(mode="deepseek", key="not-a-key"), http_client=client)
            for question, name, args, expected in steps:
                start = len(requests)
                turn = await chat.ask(question)
                self.assertEqual(len(requests) - start, 2 if name else 1)
                self.assertIn(expected, turn.answer)
                count = 2 if name else 1
                m = turn.metrics
                self.assertEqual(m.model_calls, count)
                self.assertGreater(m.model_ms, 0)
                self.assertEqual((m.input_tokens, m.output_tokens), (30 * count, 8 * count))
                self.assertEqual(len(m.response_refs), count)
                self.assertNotIn("test", m.response_refs)
                if name == "search_products":
                    self.assertGreater(m.catalog_ms, 0)
                if name == "search_knowledge":
                    self.assertGreater(m.retrieval_ms, 0)
                if name:
                    if name == "search_knowledge":
                        self.assertEqual(turn.sources[0]["doc_id"], "focal")
                    self.assertEqual([t[0] for t in turn.tools], [name])
                    messages = requests[-1]["messages"]
                    self.assertEqual(messages[-1]["role"], "tool")
                    self.assertIn(expected, str(messages[-1]["content"]))
        schemas = {t["function"]["name"]: t["function"]["parameters"]
                   for t in requests[0]["tools"]}
        for _, tool, args, _ in steps:
            if tool:
                self.assertTrue(args.keys() <= schemas[tool]["properties"].keys())
        self.assertIn("查询 L001", str(requests[-1]["messages"]))


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "install streamlit")
class BrowserTests(unittest.TestCase):
    @patch.dict("os.environ", SHOPPILOT_MODE="mock")
    def test_rerun(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file("app.py").run(timeout=15)
        self.assertFalse(at.exception)
        at.chat_input[0].set_value("L002").run()
        at.chat_input[0].set_value("它有多重").run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.chat_message), 4)
        self.assertIn("1725", at.text[-1].value)
        at.chat_input[0].set_value("搜索 镜头 航空 预算=8000 机身=C001").run()
        self.assertFalse(at.exception)
        self.assertIn("共 2 款", at.text[-1].value)
        at.chat_input[0].set_value("对比 L001 L002").run()
        self.assertIn("+590 克", at.text[-1].value)
        at.chat_input[0].set_value("第二款太重，预算提高到12000").run()
        self.assertIn("共 3 款", at.text[-1].value)
        at.chat_input[0].set_value("只要2000元以内的全新原厂镜头").run()
        self.assertIn("没有符合", at.text[-1].value)
        self.assertIn("2000 元", at.text[-1].value)
        at.chat_input[0].set_value("什么是等效焦距？").run()
        self.assertFalse(at.exception)
        self.assertTrue(any("guides/focal.md" in t.value for t in at.text))
        at.button(key="new").click().run()
        self.assertFalse(at.chat_message)

    @patch.dict("os.environ", SHOPPILOT_MODE="mock")
    def test_replay_feedback_and_reset(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file("app.py", default_timeout=15).run()
        at.button(key="replay").click().run()
        self.assertFalse(at.exception)
        chat = at.session_state.chat
        requests = [t.metrics.request_id for t in chat.turns]
        self.assertEqual(len(requests), 5)
        self.assertEqual(len(at.chat_message), 10)
        self.assertEqual(chat.turns[-1].metrics.outcome, "empty")
        self.assertTrue(any("sp-scroll" in h.proto.body and "<table>" in h.proto.body
                            for h in at.get("html")))
        with patch("shoppilot.guard.ProductGuard.execute", side_effect=AssertionError("reissued")):
            at.button(key=f"vote_{requests[1]}_1").click().run()
            at.run()
            self.assertFalse(at.exception)
            self.assertEqual(chat.feedback[requests[1]], 1)
            self.assertEqual([t.metrics.request_id for t in chat.turns], requests)
            at.button(key="new").click().run()
            self.assertFalse(at.chat_message)
            self.assertFalse(at.session_state.chat.feedback)

    @patch.dict("os.environ", SHOPPILOT_MODE="mock")
    def test_failure_survives_rerun_without_sending_again(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file("app.py", default_timeout=15).run()
        with patch("shoppilot.offline.Offline.reply", side_effect=TimeoutError("api-key")) as fail:
            at.chat_input[0].set_value("L001").run()
            at.run()
            self.assertFalse(at.exception)
            self.assertIn("超时", at.error[0].value)
            self.assertNotIn("api-key", at.error[0].value)
            fail.assert_awaited_once()
        at.button(key="new").click().run()
        self.assertFalse(at.error)
        self.assertFalse(at.chat_message)

    @unittest.skipUnless(importlib.util.find_spec("agentscope"), "install agentscope")
    def test_offline_replay_never_crosses_into_paid_mode(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file("app.py", default_timeout=15)
        with patch.dict("os.environ", SHOPPILOT_MODE="mock"):
            at.run()
        with patch.dict("os.environ", SHOPPILOT_MODE="deepseek", DEEPSEEK_API_KEY="dummy"), \
                patch("shoppilot.sdk.LiveAgent.reply") as reply:
            at.button(key="replay").click().run()
            self.assertFalse(at.exception)
            self.assertFalse(at.chat_message)
            reply.assert_not_awaited()

    @unittest.skipUnless(importlib.util.find_spec("agentscope"), "install agentscope")
    def test_manual_input_requires_the_displayed_mode(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file("app.py", default_timeout=15)
        with patch.dict("os.environ", SHOPPILOT_MODE="mock"):
            at.run()
        with patch.dict("os.environ", SHOPPILOT_MODE="deepseek", DEEPSEEK_API_KEY="dummy"), \
                patch("shoppilot.sdk.LiveAgent.reply", return_value="test") as reply:
            at.chat_input[0].set_value("离线消息 L001").run()
            self.assertFalse(at.exception)
            self.assertTrue(any("没有发送" in w.value for w in at.warning))
            self.assertFalse(at.chat_message)
            at.run()
            reply.assert_not_awaited()
            at.chat_input[0].set_value("查询 L002").run()
            reply.assert_awaited_once()
            self.assertNotIn("离线消息", reply.await_args.args[0])
            self.assertIn("L002", at.text[-1].value)
