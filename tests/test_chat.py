import asyncio
import os
import unittest
from unittest.mock import patch

from shoppilot.catalog import get_product_detail
from shoppilot.chat import Session, Settings, describe_error


class Configuration(unittest.TestCase):
    def test_validation(self):
        for kwargs in [dict(mode="x"), dict(mode="deepseek"), dict(timeout=0),
                       dict(url="http://example.org"), dict(model=" "), dict(url=None), dict(model=None)]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Settings(**kwargs)

    def test_env(self):
        with patch.dict(os.environ, {"SHOPPILOT_MODE": "deepseek", "DEEPSEEK_API_KEY": "dummy"}):
            cfg = Settings.load()
            self.assertEqual(cfg.mode, "deepseek")
            self.assertEqual(Settings.load("mock").mode, "mock")
            self.assertNotIn("dummy", repr(cfg))
            self.assertNotIn("dummy", describe_error(RuntimeError("dummy")))

    def test_catalog(self):
        self.assertEqual(get_product_detail("l001")["weight_g"], 1135)
        for code in (None, "L1", "L0010", 1, "L001 ", "L００１"):
            self.assertEqual(get_product_detail(code)["error"], "INVALID_ID")


class Conversation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = Session(Settings())

    async def test_followup(self):
        a = await self.s.ask("查询 L001")
        self.assertIn("6499", a.answer)
        b = await self.s.ask("它有多重")
        self.assertIn("1135", b.answer)
        self.assertEqual(b.tools, (("get_product_detail", "L001", "OK"),))
        await self.s.ask("改为L002")
        self.assertIn("1725", (await self.s.ask("重量")).answer)
        self.assertEqual(len(self.s.turns), 4)

    async def test_reset_and_isolation(self):
        await self.s.ask("L001")
        other = Session(Settings())
        self.assertFalse((await other.ask("它多少钱")).tools)
        self.s.reset()
        self.assertFalse(self.s.turns)
        self.assertFalse((await self.s.ask("它多少钱")).tools)

    async def test_bad_id_clears_reference(self):
        await self.s.ask("L001")
        result = await self.s.ask("L999")
        self.assertIn("未找到", result.answer)
        self.assertEqual(result.tools[0][-1], "NOT_FOUND")
        self.assertFalse((await self.s.ask("它多重")).tools)

    async def test_malformed_sku_does_not_reuse_previous_id(self):
        await self.s.ask("L001")
        self.assertFalse((await self.s.ask("L002X 价格")).tools)
        self.assertFalse((await self.s.ask("它多重")).tools)

    async def test_multiple(self):
        self.assertFalse((await self.s.ask("L001 和 L002")).tools)

    async def test_input_limits(self):
        for msg in ("  ", "x"*2001):
            with self.assertRaises(ValueError):
                await self.s.ask(msg)

    async def test_interruption(self):
        await self.s.ask("L001")
        async def wait(msg):
            await asyncio.sleep(5)
        self.s.backend.reply = wait
        pending = asyncio.create_task(self.s.ask("它多重"))
        await asyncio.sleep(0)
        with self.assertRaises(RuntimeError):
            await self.s.ask("另一个请求")
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertFalse(self.s.turns)
        self.assertFalse((await self.s.ask("它多少钱")).tools)
