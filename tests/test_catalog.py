import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from shoppilot.catalog import (check_compatibility, compare_products, get_product_detail,
                               get_product_details, search_products)
from shoppilot.chat import Session, Settings
from shoppilot.seed import initialize


def ids(result):
    return [p["product_id"] for p in result["items"]]


class Catalog(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "模拟 数据.db"
        self.enterContext(patch("shoppilot.catalog.DB", self.path))

    def test_first_use_and_repeat_import(self):
        self.assertFalse(self.path.exists())
        item = get_product_detail("L001")
        self.assertTrue(self.path.exists())
        for refresh in (False, True, True):
            initialize(self.path, refresh=refresh)
            with closing(sqlite3.connect(self.path)) as db:
                self.assertEqual(dict(db.execute("SELECT category,count(*) FROM catalog "
                                                 "GROUP BY category")), {"camera": 20, "lens": 40})
                self.assertEqual(db.execute("SELECT count(*) FROM compatibility").fetchone(), (800,))
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(get_product_detail("L001"), item)

    def test_refuse_unrelated_database(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE mine (id INTEGER)")
        with self.assertRaises(ValueError):
            initialize(self.path, refresh=True)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(), [("mine",)])

    def test_reject_foreign_catalog_on_read(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE catalog (product_id TEXT)")
        with self.assertRaises(ValueError):
            get_product_detail("L001")

    def test_structured_limits(self):
        for query in ("航空 8000以内", "拍飞机 C001", "航空 只要全新", "航空 8000", "航空 1kg"):
            self.assertEqual(search_products("lens", query), {"error": "USE_STRUCTURED_FILTERS"})
        self.assertEqual(search_products("lens", brand="  "), {"error": "INVALID_FILTER"})
        self.assertTrue(search_products("lens", "100-400 mm")["items"])

    def test_all_pairs_match_search(self):
        for n in range(1, 21):
            camera = f"C{n:03}"
            results = search_products("lens", camera_id=camera, limit=10)
            expected = []
            for m in range(1, 41):
                lens = f"L{m:03}"
                item = get_product_detail(lens)
                status = check_compatibility(camera, lens)["status"]
                if status == "compatible" and item["stock"]:
                    expected.append(lens)
            self.assertEqual(ids(results), expected)
            for p in results["items"]:
                self.assertEqual(p["price_cny"], get_product_detail(p["product_id"])["price_cny"])

    def test_coverage(self):
        for camera, lens, status in [("c001", "l001", "compatible"),
                                     ("C001", "L007", "crop_required"),
                                     ("C003", "L001", "compatible"),
                                     ("C003", "L007", "compatible"),
                                     ("C001", "L009", "mount_mismatch"),
                                     ("C019", "L040", "unknown")]:
            self.assertEqual(check_compatibility(camera, lens)["status"], status)
        self.assertEqual(check_compatibility("L001", "C001")["error"], "WRONG_CATEGORY")
        self.assertEqual(check_compatibility("C001", "L099")["error"], "NOT_FOUND")

    def test_inclusive_boundaries(self):
        options = dict(category="lens", mount="e", brand="sony", condition="new",
                       min_price=6499, max_price=6499, max_weight_g=1135)
        self.assertEqual(ids(search_products(**options)), ["L001"])
        for change in [dict(max_weight_g=1134), dict(condition="used"), dict(mount="RF"),
                       dict(min_price=0, max_price=0), dict(brand="Sony' OR 1=1 --")]:
            self.assertFalse(ids(search_products(**(options | change))))
        self.assertEqual(ids(search_products("lens", mount="E", condition="used")), ["L006"])

    def test_sold_out(self):
        for code in ("C020", "L016"):
            item = get_product_detail(code)
            self.assertEqual(item["stock"], 0)
            result = search_products(item["category"], brand=item["brand"], limit=10)
            self.assertNotIn(code, ids(result))

    def test_airshow(self):
        for query in ("航空", "拍飞机", "航展"):
            result = search_products("lens", query, 8000, "C001", prefer_light=True)
            self.assertEqual(ids(result), ["L001", "L002"])
            self.assertEqual(set(result["items"][0]["matches"]), {"text", "scene", "light"})
        for query in ("航空", "拍飞机", "无人机", "？", "猫"):
            self.assertEqual(search_products("lens", query, 2000, "C001")["total"], 0)

    def test_soft_preferences_and_ties(self):
        self.assertEqual(ids(search_products("camera")), ["C001", "C002", "C003"])
        self.assertEqual(ids(search_products("camera", prefer_light=True, limit=1)), ["C003"])
        result = search_products("lens", "航空", camera_id="C001", target_price=7499)
        self.assertEqual(result["items"][0]["product_id"], "L002")
        self.assertIn("L003", ids(result))
        self.assertEqual(result["items"][0]["matches"]["budget"], 1)
        result = search_products("lens", "航空", camera_id="C001", target_price=7499,
                                 prefer_light=True)
        for item in result["items"]:
            m = item["matches"]
            self.assertAlmostEqual(item["score"], .3*m["text"] + .2*m["budget"]
                                   + .3*m["scene"] + .2*m["light"], delta=.0006)

    def test_invalid_filters(self):
        for change in [dict(limit=11), dict(limit=True), dict(condition="old"), dict(brand=None),
                       dict(category="other"), dict(camera_id="L001"), dict(max_price=-1),
                       dict(max_price=2, min_price=3), dict(max_price=False), dict(target_price=0),
                       dict(prefer_light="yes"), dict(query="x"*121), dict(max_weight_g=2**64)]:
            with self.subTest(change=change):
                self.assertIn("error", search_products(**({"category": "lens"} | change)))

    def test_details_and_compare(self):
        self.assertEqual(ids(get_product_details(["L008", "c001"])), ["L008", "C001"])
        result = compare_products(["L002", "L001"])
        self.assertEqual(ids(result), ["L002", "L001"])
        self.assertEqual(result["items"][1]["price_delta_cny"], -1000)
        self.assertEqual(result["items"][1]["weight_delta_g"], -590)
        for codes, error in [(["L001", "l001"], "DUPLICATE_ID"), (["L001"], "INVALID_COUNT"),
                             (["L001", "C001"], "MIXED_CATEGORIES"), (["L001"]*6, "INVALID_COUNT"),
                             (["C001", "C999"], "NOT_FOUND"), (["L002", None], "INVALID_ID")]:
            self.assertEqual(compare_products(codes), {"error": error})


class Demo(unittest.IsolatedAsyncioTestCase):
    async def test_demo_tools(self):
        s = Session(Settings())
        for prompt, tool, snippet in [
            ("搜索 镜头 拍飞机 机身=C001 预算=8000 轻便", "search_products", "共 2 款"),
            ("详情 L001 L002", "get_product_details", "1725"),
            ("对比 L001 L002", "compare_products", "+590 克"),
            ("兼容 C001 L007", "check_compatibility", "裁切"),
            ("搜索 机身 旅行 限重=400 成色=全新 数量=1", "search_products", "C003"),
            ("它多少钱", "get_product_detail", "4199"),
        ]:
            turn = await s.ask(prompt)
            self.assertEqual(turn.tools[0][0], tool)
            self.assertIn(snippet, turn.answer)
        empty = await s.ask("搜索 镜头 拍飞机 机身=C001 预算=2000")
        self.assertEqual(empty.tools, (("search_products", "-", "EMPTY"),))
        self.assertFalse((await s.ask("它多少钱")).tools)

    async def test_reject_malformed_limits(self):
        s = Session(Settings())
        for text in ("预算=8000 预算=9000", "预算=一万", "预算8000", "限重＝1200", "未知=1",
                     "8000以内", "C001", "只要全新", "预算=1_0000"):
            self.assertFalse((await s.ask("搜索 镜头 航空 " + text)).tools)
