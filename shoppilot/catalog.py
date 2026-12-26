"""Read-only product tools shared by the CLI and AgentScope."""
import re
import sqlite3
from contextlib import closing

from .ranking import rank
from .seed import APP_ID, DB, VERSION, initialize


# Query text is for relevance only. Never treat explicit limits as optional words.
CONSTRAINT = re.compile(
    r"预算|限重|以内|以下|以上|不超|不低|至多|至少|低于|高于|全新|二手|卡口|成色|画幅|APS-?C|\bFF\b|"
    r"[=＝<>≤≥元克¥￥]|(?<![a-z0-9])(?:c[0-9]{3}|[0-9]{4,}|[0-9]+(?:kg|g|块|万))"
    r"(?![a-z0-9])", re.I,
)



def _read(sql, args):
    if not DB.exists() or not DB.stat().st_size:
        initialize(DB)
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as conn:
        if (conn.execute("PRAGMA application_id").fetchone()[0] != APP_ID
                or conn.execute("PRAGMA user_version").fetchone()[0] != VERSION):
            raise ValueError("无法识别该商品库或版本。")
        conn.row_factory = sqlite3.Row
        return [dict(row, demo=True) for row in conn.execute(sql, args)]


def _sku(value):
    if isinstance(value, str) and re.fullmatch(r"[CcLl][0-9]{3}", value):
        return value.upper()
    return None


def get_product_detail(product_id: str) -> dict:
    """查询一个模拟商品，价格单位元，重量单位克。无记录时不要猜测。

    Args:
        product_id: 机身 C001–C020 或镜头 L001–L040。
    """
    key = _sku(product_id)
    if not key:
        return {"error": "INVALID_ID"}
    rows = _read("SELECT * FROM catalog WHERE product_id=?", (key,))
    return rows[0] if rows else {"error": "NOT_FOUND"}


def check_compatibility(camera_id: str, lens_id: str) -> dict:
    """模拟直装与完整画幅覆盖检查。不评估转接环、裁切模式以外的功能。

    Args:
        camera_id: 机身编号，例如 C001 代表演示 A7M3。
        lens_id: 镜头编号，例如 L001。
    """
    camera = get_product_detail(camera_id)
    lens = get_product_detail(lens_id)
    for item in (camera, lens):
        if "error" in item:
            return item
    if camera["category"] != "camera" or lens["category"] != "lens":
        return {"error": "WRONG_CATEGORY"}
    pair = (camera["product_id"], lens["product_id"])
    result = _read("SELECT * FROM compatibility WHERE camera_id=? AND lens_id=?", pair)
    return result[0] if result else {"camera_id": pair[0], "lens_id": pair[1],
                                     "status": "unknown", "demo": True}


def _batch(ids, minimum):
    if not isinstance(ids, list) or not minimum <= len(ids) <= 5:
        return {"error": "INVALID_COUNT"}
    keys = [_sku(x) for x in ids]
    if None in keys:
        return {"error": "INVALID_ID"}
    if len(set(keys)) != len(keys):
        return {"error": "DUPLICATE_ID"}
    params = ",".join("?" for _ in keys)
    by_id = {p["product_id"]: p for p in
             _read(f"SELECT * FROM catalog WHERE product_id IN ({params})", keys)}
    if len(by_id) != len(keys):
        return {"error": "NOT_FOUND"}
    return {"items": [by_id[k] for k in keys]}


def get_product_details(product_ids: list[str]) -> dict:
    """按输入顺序批量读取 1–5 个不同商品的模拟详情。"""
    return _batch(product_ids, 1)


def compare_products(product_ids: list[str]) -> dict:
    """按输入顺序对比 2–5 个同类商品，计算相对第一款的价格和重量差。

    Args:
        product_ids: 不重复的商品编号列表。
    """
    batch = _batch(product_ids, 2)
    if "error" in batch:
        return batch
    items = batch["items"]
    if len({item["category"] for item in items}) != 1:
        return {"error": "MIXED_CATEGORIES"}
    for p in items:
        p["price_delta_cny"] = p["price_cny"] - items[0]["price_cny"]
        p["weight_delta_g"] = p["weight_g"] - items[0]["weight_g"]
    return batch


def search_products(category: str, query: str = "", max_price: int | None = None,
                    camera_id: str = "", brand: str = "", condition: str = "",
                    max_weight_g: int | None = None, target_price: int | None = None,
                    prefer_light: bool = False, limit: int = 3, mount: str = "",
                    min_price: int = 0, sensor: str = "") -> dict:
    """搜索有库存的模拟摄影商品。只给出符合条件的结果，不自动放宽约束。

    Args:
        category: lens 或 camera。
        query: 主题关键词，如 航空 长焦。纯条件筛选留空。
        max_price: 硬预算上限，人民币整数元。
        camera_id: 选镜头时的机身编号，C001 代表演示 A7M3。
        brand: 商品品牌英文名，精确筛选，例如 Sony。
        condition: new 全新、used 二手，空字符串不限。
        max_weight_g: 重量上限，整数克。
        target_price: 软预算目标，整数元，不是上限。
        prefer_light: 是否偏好轻便。
        limit: 返回数量 1–10。
        mount: 卡口代码 E、RF、Z、L 或 X。
        min_price: 价格下限，人民币整数元。
        sensor: 商品标注的画幅，FF 或 APS-C，空字符串不限。
    """
    if not all(isinstance(x, str) and len(x) <= 120
               for x in (category, query, camera_id, brand, condition, mount)):
        return {"error": "INVALID_FILTER"}
    if CONSTRAINT.search(query):
        return {"error": "USE_STRUCTURED_FILTERS"}
    if any(x and not x.strip() for x in (brand, mount)):
        return {"error": "INVALID_FILTER"}
    if (category not in ("lens", "camera") or condition not in ("", "new", "used")
            or sensor not in ("", "FF", "APS-C")):
        return {"error": "INVALID_FILTER"}
    if (type(limit) is not int or not 1 <= limit <= 10 or type(prefer_light) is not bool
            or type(min_price) is not int or not 0 <= min_price <= 10**9
            or any(x is not None and (type(x) is not int or not 0 <= x <= 10**9)
                   for x in (max_price, max_weight_g, target_price))
            or (max_price is not None and min_price > max_price) or target_price == 0):
        return {"error": "INVALID_RANGE"}

    conditions = ["category=?", "stock>0", "price_cny>=?"]
    args = [category, min_price]
    for expr, value in [("price_cny<=?", max_price), ("weight_g<=?", max_weight_g),
                        ("brand=? COLLATE NOCASE", brand.strip()),
                        ("condition=?", condition), ("format=?", sensor),
                        ("mount=? COLLATE NOCASE", mount.strip())]:
        if value is not None and value != "":
            conditions.append(expr)
            args.append(value)
    if camera_id:
        camera = get_product_detail(camera_id)
        if category != "lens" or camera.get("category") != "camera":
            return {"error": "INVALID_CAMERA"}
        conditions.append("product_id IN (SELECT lens_id FROM compatibility "
                          "WHERE camera_id=? AND status='compatible')")
        args.append(camera["product_id"])
    items = _read("SELECT * FROM catalog WHERE " + " AND ".join(conditions), args)
    ranked = rank(items, query, target_price, prefer_light)
    return {"total": len(ranked), "items": ranked[:limit], "demo": True}


TOOLS = (get_product_detail, get_product_details, compare_products,
         check_compatibility, search_products)
