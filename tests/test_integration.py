"""No external calls. Test the real SDK against a scripted DeepSeek HTTP transport."""
import importlib.util
import json
import unittest
from unittest.mock import patch

from shoppilot.chat import Session, Settings


@unittest.skipUnless(importlib.util.find_spec("agentscope"), "install agentscope")
class SDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_roundtrip(self):
        import httpx
        requests = []

        def handle(req):
            data = json.loads(req.content)
            requests.append(data)
            message = {"role": "assistant", "content": "1135 克", "reasoning_content": "test"}
            finish = "stop"
            if len(requests) == 1:
                finish = "tool_calls"
                message.update(content=None, tool_calls=[{
                    "id": "call_1", "type": "function",
                    "function": {"name": "get_product_detail",
                                 "arguments": '{"product_id":"L001"}'},
                }])
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 1,
                "model": data["model"], "choices": [{"index": 0, "message": message,
                                                     "finish_reason": finish}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 8, "total_tokens": 38},
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            chat = Session(Settings(mode="deepseek", key="not-a-key"), http_client=client)
            turn = await chat.ask("查询 L001")
            self.assertEqual(turn.tools, (("get_product_detail", "L001", "OK"),))
            self.assertIn("1135", turn.answer)
            await chat.ask("它多重？")
        self.assertEqual(len(requests), 3)
        self.assertTrue(any(t["function"]["name"] == "get_product_detail"
                            for t in requests[0]["tools"]))
        self.assertTrue(any(m["role"] == "tool" and "1135" in str(m["content"])
                            for m in requests[1]["messages"]))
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
        at.button[0].click().run()
        self.assertFalse(at.chat_message)
