"""Phase 1 fixtures. Prices are simulated, in whole CNY."""
import re

_ITEMS = {
    "L001": ("Demo 100–400 mm", 6499, 1135),
    "L002": ("Demo 150–500 mm", 7499, 1725),
}


def get_product_detail(product_id: str) -> dict:
    """查询一件模拟商品的名称、人民币价格与重量。找不到时不要猜测。

    Args:
        product_id: 商品编号，例如 L001 或 L002。
    """
    if not isinstance(product_id, str) or not re.fullmatch(r"[Ll][0-9]{3}", product_id):
        return {"error": "INVALID_ID"}
    key = product_id.upper()
    if key not in _ITEMS:
        return {"error": "NOT_FOUND"}
    name, price, grams = _ITEMS[key]
    return dict(product_id=key, name=name, price_cny=price, weight_g=grams, demo=True)
