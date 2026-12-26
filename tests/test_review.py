"""Regression cases for shopping constraints and model/tool boundaries."""
import importlib.util
import unittest
from unittest.mock import patch

from shoppilot.catalog import search_products
from shoppilot.chat import Session, Settings
from shoppilot.retrieval import NO_EVIDENCE

QUERY = "搜索 镜头 航空 机身=C001 预算=8000"


class Constraints(unittest.IsolatedAsyncioTestCase):
    async def test_negated_bounds_never_reverse_the_budget(self):
        for phrase in ("不能超过", "不能高于", "不得超过", "不要高于", "不超"):
            with self.subTest(phrase=phrase):
                chat = Session(Settings())
                await chat.ask(QUERY)
                t = await chat.ask(f"预算{phrase}6000元")
                self.assertEqual(t.state.filters["max_price"], 6000)
                self.assertNotIn("min_price", t.state.filters)
                self.assertFalse(t.products)
                self.assertEqual(t.metrics.outcome, "empty")
        t = await chat.ask("预算不能低于5000元，最高7500元")
        self.assertEqual(t.state.filters["min_price"], 5000)
        self.assertEqual(t.state.filters["max_price"], 7500)

    async def test_weight_and_price_are_independent(self):
        chat = Session(Settings())
        await chat.ask(QUERY)
        t = await chat.ask("限重不高于1135克，预算不超过6499元")
        self.assertEqual(t.state.results, ("L001",))
        self.assertEqual(t.state.filters["max_weight_g"], 1135)
        for phrase in ("限重不低于1200克", "限重至少1公斤", "限重超过1公斤", "限重一公斤"):
            with self.subTest(phrase=phrase):
                invalid = await chat.ask(phrase)
                self.assertEqual(invalid.state, t.state)
                self.assertFalse(invalid.tools)

    async def test_camera_answer_keeps_the_lens_request(self):
        chat = Session(Settings())
        await chat.ask("我想买支拍飞机的镜头")
        t = await chat.ask("机身 C005，预算 8000")
        self.assertEqual(t.state.results, ("L009", "L010"))
        self.assertEqual(t.state.filters["camera_id"], "C005")
        self.assertEqual(t.state.filters["query"], "航空")
        changed = await chat.ask("改为机身 C001")
        self.assertEqual(changed.state.results, ("L001", "L002"))
        self.assertEqual((await chat.ask("换成机身，预算5000元")).state.filters["category"], "camera")

    async def test_explicit_camera_beats_context_in_fit_check(self):
        chat = Session(Settings())
        await chat.ask(QUERY.replace("C001", "C005"))
        t = await chat.ask("A7M3 和 L009 兼容吗")
        self.assertEqual(t.tools, (("check_compatibility", "C001,L009", "mount_mismatch"),))
        self.assertEqual(t.state.filters["camera_id"], "C005")
        self.assertFalse((await chat.ask("A7M3 和 C005 都能装 L009 吗")).tools)
        self.assertFalse((await chat.ask("详情")).tools)

    async def test_references_take_priority_over_guide_terms(self):
        chat = Session(Settings())
        await chat.ask(QUERY)
        t = await chat.ask("第一款和第二款的焦距有什么区别")
        self.assertEqual(t.tools, (("compare_products", "L001,L002", "OK"),))
        self.assertEqual((await chat.ask("第一款是全画幅吗")).products[0]["product_id"], "L001")

    async def test_sensor_and_brand_are_hard_filters(self):
        chat = Session(Settings())
        t = await chat.ask("只要5000元以内的全画幅机身")
        self.assertFalse(t.products)
        self.assertIn("全画幅", t.answer)
        self.assertEqual(t.metrics.outcome, "empty")
        t = await chat.ask("预算提高到8000元，品牌为佳能")
        self.assertEqual(t.state.results, ("C005",))
        t = await chat.ask("只要APS-C")
        self.assertEqual(t.state.results, ("C007",))
        bad = await chat.ask("只要全画幅或APS-C")
        self.assertFalse(bad.tools)
        self.assertEqual(bad.state, t.state)
        self.assertTrue(search_products("camera", sensor="other").get("error"))
        self.assertIn("error", search_products("camera", query="全画幅"))
        self.assertEqual((await chat.ask("搜索 机身 画幅=FF 预算=5000")).metrics.outcome, "empty")

    async def test_recommendation_and_consult_use_different_tools(self):
        chat = Session(Settings())
        t = await chat.ask("推荐适配 A7M3 的镜头，预算8000元")
        self.assertEqual(t.state.filters["camera_id"], "C001")
        self.assertEqual(t.tools[-1][0], "search_products")
        self.assertTrue(t.products)
        t = await chat.ask("全画幅机身，5000元以下")
        self.assertEqual(t.metrics.outcome, "empty")
        guide = await chat.ask("全画幅和 APS-C 有什么区别")
        self.assertEqual(guide.tools[0][0], "search_knowledge")
        self.assertEqual(guide.state, t.state)

    async def test_cancel_original_brand(self):
        chat = Session(Settings())
        await chat.ask(QUERY)
        self.assertEqual((await chat.ask("只要原厂")).state.results, ("L001",))
        t = await chat.ask("不需要原厂")
        self.assertEqual(t.state.results, ("L001", "L002"))


@unittest.skipUnless(importlib.util.find_spec("agentscope"), "install agentscope")
class Evidence(unittest.IsolatedAsyncioTestCase):
    async def test_knowledge_requires_current_evidence(self):
        for rag in ("agentic", "static", "disabled"):
            with self.subTest(rag=rag):
                chat = Session(Settings(mode="deepseek", key="test", rag=rag))
                with patch.object(chat.backend, "reply", return_value="错误答案，等效焦距固定为 999 mm"):
                    turn = await chat.ask("什么是等效焦距")
                    self.assertNotIn("999", turn.answer)
                    if rag != "disabled":
                        self.assertIn("[focal-1]", turn.answer)
                        self.assertTrue(turn.sources)
                    else:
                        self.assertIn("关闭", turn.answer)
                    other = await chat.ask("知识 怎么煮咖啡")
                    self.assertFalse(other.sources)
                    if rag != "disabled":
                        self.assertEqual(other.answer, NO_EVIDENCE)
                        self.assertEqual(other.metrics.outcome, "no_evidence")

    async def test_consult_cannot_replace_results_with_model_search(self):
        chat = Session(Settings(mode="deepseek", key="test"))
        with patch.object(chat.backend, "reply", return_value=""):
            before = await chat.ask(QUERY)

        async def unexpected_search(text):
            chat.tools["search_products"](category="camera")
            return "随意推荐"

        with patch.object(chat.backend, "reply", side_effect=unexpected_search):
            turn = await chat.ask("什么是等效焦距")
        self.assertEqual(turn.state, before.state)
        self.assertFalse(turn.products)
        self.assertIn("[focal-1]", turn.answer)
