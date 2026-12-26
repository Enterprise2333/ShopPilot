import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shoppilot import embedding
from shoppilot.chat import Session, Settings
from shoppilot.knowledge import KnowledgeBase, sections
from shoppilot.retrieval import NO_EVIDENCE, Retrieval


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.guides = self.root / "guides"
        self.guides.mkdir()
        self.first = self.guides / "photo.md"
        self.first.write_text("# 等效焦距\n视角换算", encoding="utf-8")
        self.kb = KnowledgeBase(self.root, "lexical")

    def test_add_update_delete(self):
        record = self.kb.search("等效焦距")[0]
        self.assertEqual(record["source"], "guides/photo.md")
        self.assertEqual(record["chunk_id"], "photo-1")
        self.assertEqual(len(record["hash"]), 64)
        self.first.write_text("# 光圈\n控制景深", encoding="utf-8")
        self.assertFalse(self.kb.search("等效焦距"))
        self.assertNotEqual(record["version"], self.kb.search("光圈")[0]["version"])
        self.first.unlink()
        self.assertEqual(self.kb.search("光圈"), [])
        self.assertNotIn(record["hash"], self.kb.cache.read_text(encoding="utf-8"))

    def test_vector_cache_reuse_and_removal(self):
        db = KnowledgeBase(self.root, "bge")
        with patch("shoppilot.embedding.embed", return_value=[1.] + [0.] * 511) as encode:
            db.sync()
            KnowledgeBase(self.root, "bge").sync()
            self.assertEqual(encode.call_count, 1)
            self.first.write_text("# 光圈\n控制景深", encoding="utf-8")
            db.sync()
            self.assertEqual(encode.call_count, 2)
            self.first.unlink()
            self.assertFalse(db.search("光圈"))
            self.assertEqual(json.loads(db.cache.read_text())["vectors"], {})

    def test_bad_cache_is_rebuilt(self):
        self.kb.sync()
        cache = self.kb.cache
        snapshot = json.loads(cache.read_text(encoding="utf-8"))
        key = next(iter(snapshot["vectors"]))
        for bad in [None, {key: 42}, {key: [None]}]:
            cache.write_text(json.dumps(dict(snapshot, vectors=bad)), encoding="utf-8")
            self.assertEqual(self.kb.search("等效焦距")[0]["doc_id"], "photo")
            self.assertEqual(json.loads(cache.read_text(encoding="utf-8")), snapshot)

    def test_top_four_and_chunking(self):
        self.first.write_text("".join(f"## 光圈 {i}\n景深\n" for i in range(7)), encoding="utf-8")
        self.assertEqual(len(self.kb.search("光圈")), 4)
        passages = list(sections("# 指南\n" + "光圈。" * 500))
        self.assertTrue(all(len(body) <= 420 for title, body in passages))
        self.assertEqual("".join(p[1] for p in passages), "光圈。" * 500)

    def test_lexical_examples(self):
        kb = KnowledgeBase(backend="lexical")
        for q, name in [("等效焦距", "focal"), ("拍飞机", "aviation"), ("旅行轻便", "travel"),
                        ("全画幅和 APS-C 有什么区别", "format"), ("镜头的卡口", "format"),
                        ("卡口", "format"), ("最大光圈", "basics")]:
            self.assertEqual(kb.search(q)[0]["doc_id"], name)
        self.assertEqual(kb.search("怎么煮咖啡"), [])

    @unittest.skipUnless(embedding.installed(), "optional local BGE files")
    def test_bge_cpu_examples(self):
        kb = KnowledgeBase(backend="bge")
        for q, name in [("什么是等效焦距", "focal"), ("拍客机用多长的焦段", "aviation"),
                        ("旅行轻便镜头", "travel"), ("全画幅和APS-C有什么区别", "format"),
                        ("什么是光圈", "basics")]:
            self.assertEqual(kb.search(q)[0]["doc_id"], name)
        for q in ["怎么煮咖啡", "怎么选择无人机", "手机电池续航"]:
            self.assertFalse(kb.search(q))


class PolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_modes(self):
        with self.assertRaises(ValueError):
            Settings(rag="unexpected")
        for mode in ["disabled", "agentic", "static"]:
            s = Session(Settings(rag=mode))
            a = await s.ask("什么是等效焦距？")
            b = await s.ask("只把预算提高到12000元")
            c = await s.ask("查询 L001")
            self.assertIn("6499", c.answer)
            self.assertEqual(len(a.sources) > 0, mode != "disabled")
            self.assertEqual(len(b.tools), int(mode == "static"))
            self.assertEqual(len(c.tools), 1 + int(mode == "static"))
            self.assertFalse(b.sources)
            if mode != "disabled":
                self.assertIn("[focal-1]", a.answer)
            s.reset()
            self.assertFalse(s.retrieval.sources)

    async def test_budget_and_limits(self):
        kb = Retrieval("agentic", [], KnowledgeBase(backend="lexical"))
        kb.begin("只提高预算")
        self.assertEqual((await kb.search_knowledge("焦距"))["error"], "SKIP_BUDGET")
        kb.begin("怎么选")
        for bad in ("", "。", "x"*301, None):
            self.assertEqual((await kb.search_knowledge(bad))["error"], "INVALID_QUERY")
        await kb.search_knowledge("等效焦距？")
        self.assertEqual((await kb.search_knowledge(" 等效 焦距 "))["error"], "DUPLICATE_QUERY")
        await kb.search_knowledge("卡口")
        await kb.search_knowledge("旅行")
        self.assertEqual((await kb.search_knowledge("光圈"))["error"], "SEARCH_LIMIT")
        kb.begin("下一轮")
        self.assertIn("focal-1", str(await kb.search_knowledge("等效焦距")))

    async def test_only_current_evidence_is_valid(self):
        kb = Retrieval("agentic", [], KnowledgeBase(backend="lexical"))
        await kb.search_knowledge("等效焦距")
        self.assertEqual(kb.check_answer("参考 [focal-1]"), "参考 [focal-1]")
        self.assertNotIn("fake-1", kb.check_answer("参考 [fake-1]"))
        kb.begin("换个问题")
        self.assertNotIn("focal-1", kb.check_answer("参考 [focal-1]"))
        await kb.search_knowledge("如何煮咖啡")
        self.assertEqual(kb.check_answer("未证实的回答"), NO_EVIDENCE)

    async def test_unavailable_or_unknown(self):
        s = Session(Settings())
        self.assertEqual((await s.ask("知识 怎么煮咖啡")).answer, NO_EVIDENCE)
        with patch.object(s.retrieval.kb, "search", side_effect=OSError):
            failed = await s.ask("什么是等效焦距")
            self.assertEqual(failed.tools[0][-1], "KB_UNAVAILABLE")
            self.assertFalse(failed.sources)
            self.assertIn("6499", (await s.ask("查询 L001")).answer)
