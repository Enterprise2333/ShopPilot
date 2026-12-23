import asyncio
import importlib.util
import json
import unittest

from shoppilot.catalog import get_product_detail, search_products
from shoppilot.chat import Session, Settings
from shoppilot.guard import ProductGuard
from shoppilot.shopping import Clarify, ShoppingState, decide, update_shopping_state

START = "我想买支拍飞机的镜头"
BUDGET = "索尼 A7M3，8000 元以内，最好轻一点。"
QUERY = "搜索 镜头 航空 机身=C001 预算=8000"


class Journey(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.chat = Session(Settings())

    async def test_full_purchase_decision(self):
        first = await self.chat.ask(START)
        self.assertFalse(first.tools)
        for word in ("机身", "预算"):
            self.assertIn(word, first.answer)
        second = await self.chat.ask(BUDGET)
        self.assertEqual(second.state.results, ("L001", "L002"))
        self.assertEqual(second.sources[0]["doc_id"], "aviation")
        third = await self.chat.ask("第二款太重，预算提高到 12000。")
        self.assertEqual(third.state.feedback, (("L002", "too_heavy"),))
        self.assertEqual(third.state.filters["query"], "航空")
        self.assertEqual(third.state.filters["camera_id"], "C001")
        self.assertEqual(third.state.origins["prefer_light"], "explicit")
        self.assertEqual(third.state.filters["max_price"], 12000)
        self.assertEqual(second.state.filters["max_price"], 8000)
        self.assertIn("feedback", third.intents)
        self.assertEqual([t[0] for t in third.tools], ["search_products"])
        ids = third.state.results
        fourth = await self.chat.ask("比较刚才的第一款和第三款。")
        self.assertEqual(fourth.tools[0][1], f"{ids[0]},{ids[2]}")
        self.assertEqual(fourth.state, third.state)
        fifth = await self.chat.ask("只要 2000 元以内的全新原厂镜头。")
        self.assertEqual(fifth.tools[-1][-1], "EMPTY")
        self.assertEqual(fifth.state.filters["condition"], "new")
        self.assertTrue(fifth.state.filters["original"])
        self.assertFalse(fifth.state.results)
        self.assertFalse((await self.chat.ask("第一款多少钱")).tools)

    async def test_unsupported_reference_does_not_change_budget(self):
        before = await self.chat.ask(QUERY)
        after = await self.chat.ask("第三款太重，预算提高到12000")
        self.assertFalse(after.tools)
        self.assertEqual(before.state, after.state)

    async def test_interleaved_sessions(self):
        other = Session(Settings())
        await asyncio.gather(self.chat.ask(QUERY), other.ask("搜索 镜头 航空 机身=C005 预算=7000"))
        a, b = await asyncio.gather(self.chat.ask("第二款太重"), other.ask("第一款兼容吗"))
        self.assertEqual(a.state.origins["prefer_light"], "inferred")
        self.assertEqual(b.tools[-1], ("check_compatibility", "C005,L009", "compatible"))
        self.assertEqual(b.state.filters["max_price"], 7000)
        self.chat.reset()
        self.assertEqual(self.chat.state, ShoppingState())
        self.assertEqual(other.state.results, ("L009",))

    async def test_units_negation_and_remove(self):
        await self.chat.ask(QUERY)
        a = await self.chat.ask("预算1.2万元，不要二手，限重1.2公斤")
        self.assertEqual(a.state.filters["max_price"], 12000)
        self.assertEqual(a.state.filters["condition"], "new")
        self.assertEqual(a.state.filters["max_weight_g"], 1200)
        self.assertEqual(a.state.results, ("L001",))
        b = await self.chat.ask("取消限重，成色不限")
        self.assertNotIn("max_weight_g", b.state.filters)
        self.assertNotIn("condition", b.state.filters)
        self.assertEqual(len(b.state.results), 3)
        c = await self.chat.ask("预算降低2000元")
        self.assertEqual(c.state.filters["max_price"], 10000)
        d = await self.chat.ask("预算提高到11000元")
        self.assertEqual(d.state.filters["max_price"], 11000)

    async def test_conflicts_are_atomic(self):
        before = await self.chat.ask(QUERY)
        for prompt in ("预算提高一点", "预算-1", "最低9000元", "预算6000或预算7000",
                       "全新或二手", "预算6000港元", "预算改为0.5元", "帮我下单"):
            with self.subTest(prompt=prompt):
                turn = await self.chat.ask(prompt)
                self.assertFalse(turn.tools)
                self.assertEqual(turn.state, before.state)

    async def test_mixed_reference_order_and_camera_change(self):
        await self.chat.ask(QUERY)
        mixed = await self.chat.ask("比较 L002 和第一款")
        self.assertEqual(mixed.tools[0][1], "L002,L001")
        self.assertIn("-1000 元", mixed.answer)
        changed = await self.chat.ask("机身换成 C005")
        self.assertEqual(changed.state.filters["camera_id"], "C005")
        self.assertEqual(changed.state.filters["max_price"], 8000)
        self.assertEqual(changed.state.results, ("L009", "L010"))
        self.assertEqual((await self.chat.ask("第二款兼容吗")).tools[0][1], "C005,L010")

    async def test_explicit_negation_takes_precedence(self):
        await self.chat.ask(QUERY)
        a = await self.chat.ask("不需要轻便")
        self.assertFalse(a.state.filters["prefer_light"])
        b = await self.chat.ask("第二款太重")
        self.assertFalse(b.state.filters["prefer_light"])
        self.assertEqual(b.state.origins["prefer_light"], "explicit")
        c = await self.chat.ask("不要超过6500元")
        self.assertEqual(c.state.results, ("L001",))

    async def test_switch_and_no_stale_references(self):
        await self.chat.ask(QUERY)
        turn = await self.chat.ask("换成机身，旅行用，预算5000元")
        self.assertEqual(turn.state.filters["category"], "camera")
        self.assertNotIn("camera_id", turn.state.filters)
        self.assertTrue(all(p.startswith("C") for p in turn.state.results))
        self.assertTrue(turn.state.results)
        self.assertEqual((await self.chat.ask("第一款多少钱")).tools[0][1], turn.state.results[0])


class Policy(unittest.TestCase):
    def test_version_and_field_validation(self):
        state = decide(QUERY, ShoppingState()).state
        for change in [{"version": 0, "changes": {"max_price": 100}},
                       {"version": 1, "changes": {"results": ("L001",)}},
                       {"version": 1, "changes": {"max_price": True}},
                       {"version": 1, "changes": {"brand": "Sony"}, "remove": ["brand"]}]:
            with self.assertRaises(Clarify):
                update_shopping_state(state, **change)

    def test_enforce_confirmed_tool_arguments_and_stop(self):
        guard = ProductGuard()
        guard.begin(decide(QUERY, ShoppingState()))
        model = {"category": "lens", "camera_id": "C005", "max_price": 50000, "query": "航空"}
        result = guard.execute(search_products, (), model)
        self.assertEqual([p["product_id"] for p in result["items"]], ["L001", "L002"])
        self.assertEqual(guard.execute(search_products, (), model)["error"], "DUPLICATE_CALL")
        self.assertEqual(guard.execute(search_products, (), dict(model, unsafe=1))["error"],
                         "BAD_ARGUMENTS")
        guard.begin(decide("L999", ShoppingState()))
        self.assertEqual(guard.execute(get_product_detail, ("L001",), {})["error"], "NOT_FOUND")
        self.assertEqual(guard.execute(get_product_detail, ("L002",), {})["error"], "STOP")
        guard.begin(decide(QUERY.replace("8000", "1000"), ShoppingState()))
        self.assertEqual(guard.execute(search_products, (), model)["total"], 0)
        self.assertEqual(guard.execute(search_products, (), model)["error"], "STOP")


@unittest.skipUnless(importlib.util.find_spec("agentscope"), "install agentscope")
class ModelGuard(unittest.IsolatedAsyncioTestCase):
    async def test_model_cannot_override_price_or_camera(self):
        import httpx
        calls = []

        def handle(req):
            data = json.loads(req.content)
            calls.append(data)
            msg = {"role": "assistant", "content": "L009 只需 1 元", "reasoning_content": "test"}
            finish = "stop"
            if len(calls) == 1:
                finish = "tool_calls"
                args = dict(category="lens", camera_id="C005", max_price=50000)
                msg.update(content=None, tool_calls=[{"id": "wrong", "type": "function",
                    "function": {"name": "search_products", "arguments": json.dumps(args)}}])
            return httpx.Response(200, json={"id": "test", "object": "chat.completion",
                "created": 1, "model": data["model"],
                "choices": [{"index": 0, "finish_reason": finish, "message": msg}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            chat = Session(Settings(mode="deepseek", key="test"), http_client=client)
            turn = await chat.ask("索尼 A7M3 拍飞机，推荐8000元以内的镜头")
            self.assertEqual(turn.state.results, ("L001", "L002"))
            self.assertIn("6499 元", turn.answer)
            self.assertNotIn("L009", turn.answer)
            again = await chat.ask("预算改到2000元")
            self.assertFalse(again.state.results)
            self.assertIn("没有符合", again.answer)
            no_tool = await chat.ask("还有什么选择呢")
            self.assertNotIn("L009", no_tool.answer)
            self.assertFalse(no_tool.tools)
            detail = await chat.ask("查询 L001")
            self.assertIn("6499 元", detail.answer)
            self.assertEqual(detail.tools[0][1], "L001")
