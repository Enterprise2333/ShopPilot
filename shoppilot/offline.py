"""Small command grammar to exercise real tools without an API key."""
import re

from .catalog import CONSTRAINT

FIELDS = {"预算": "max_price", "最低": "min_price", "目标": "target_price",
          "限重": "max_weight_g", "数量": "limit", "机身": "camera_id",
          "品牌": "brand", "卡口": "mount", "成色": "condition"}
STATES = {"全新": "new", "二手": "used"}
FIT = {"compatible": "可直装，覆盖完整画幅", "mount_mismatch": "卡口不匹配",
       "unknown": "缺少适配数据，无法确认", "crop_required": "同卡口，需要裁切"}
ERRORS = {"NOT_FOUND": "未找到模拟商品，请核对编号。", "INVALID_ID": "商品编号格式错误。",
          "DUPLICATE_ID": "商品编号重复。", "INVALID_COUNT": "详情需要 1–5 款，对比需要 2–5 款。",
          "MIXED_CATEGORIES": "只能对比同类商品。", "INVALID_CAMERA": "请为镜头指定有效机身编号。",
          "WRONG_CATEGORY": "请先给机身编号，再给镜头编号。",
          "INVALID_RANGE": "数值范围有误，请检查预算、重量和返回数量。"}
EXAMPLE = "搜索 镜头 拍飞机 预算=8000 机身=C001 轻便"


def filters(words):
    if not words or words[0] not in ("镜头", "机身"):
        raise ValueError
    opts = {"category": "lens" if words[0] == "镜头" else "camera"}
    query = []
    for word in words[1:]:
        if word == "轻便":
            opts["prefer_light"] = True
        elif "=" in word:
            key, value = word.split("=", 1)
            field = FIELDS.get(key)
            if not field or field in opts or not value or "=" in value:
                raise ValueError
            if field == "condition":
                value = STATES.get(value, value)
            elif field not in ("camera_id", "brand", "mount"):
                if not re.fullmatch(r"[0-9]+", value):
                    raise ValueError
                value = int(value)
            opts[field] = value
        elif word.startswith(tuple(FIELDS)) or CONSTRAINT.search(word):
            raise ValueError
        else:
            query.append(word)
    return dict(opts, query=" ".join(query))


def display(p):
    state = "全新" if p["condition"] == "new" else "二手"
    line = (f"{p['product_id']} · {p['name']} · {p['brand']} · {p['mount'] or '未知'} 卡口"
            f" · {p['format']} · {state} · {p['price_cny']} 元 · {p['weight_g']} 克"
            f" · 库存 {p['stock']}")
    if "score" in p:
        line += f" · {p['tags']} · 得分 {p['score']:.3f}"
    if "price_delta_cny" in p:
        line += f" · 较首款 {p['price_delta_cny']:+d} 元 / {p['weight_delta_g']:+d} 克"
    return line


class Offline:
    def __init__(self, tools):
        self.tools = tools
        self.last = None

    async def reply(self, message):
        previous, self.last = self.last, None
        cmd, *args = message.split()
        if cmd == "搜索":
            try:
                opts = filters(args)
            except ValueError:
                return f"请用空格分隔条件，每项只写一次。例如「{EXAMPLE}」。"
            result = self.tools["search_products"](**opts)
        elif cmd == "兼容":
            if len(args) != 2:
                return "请按「兼容 C001 L001」输入。"
            result = self.tools["check_compatibility"](*args)
            if "status" in result:
                return f"模拟检查 · {result['camera_id']} + {result['lens_id']} · {FIT[result['status']]}"
        elif cmd in ("详情", "对比"):
            tool = "compare_products" if cmd == "对比" else "get_product_details"
            result = self.tools[tool](args)
        else:
            codes = re.findall(r"(?<![a-zA-Z0-9])[CcLl][0-9]+(?![a-zA-Z0-9])", message)
            if len(codes) > 1:
                return "请选择操作，例如「对比 L001 L002」。"
            if codes:
                code = codes[0]
            elif re.search(r"[CcLl]\d", message):
                return ERRORS["INVALID_ID"]
            elif previous and any(x in message for x in ("它", "重量", "价格", "多重", "多少钱")):
                code = previous
            else:
                return f"请输入商品编号，或试试「{EXAMPLE}」。"
            result = self.tools["get_product_detail"](code)
        if "error" in result:
            return ERRORS.get(result["error"], "请检查筛选条件。")
        items = result.get("items", [result])
        if not items:
            return "模拟目录中没有符合全部条件的在售商品。要调整哪个条件？"
        if len(items) == 1:
            self.last = items[0]["product_id"]
        title = (f"模拟目录 · 共 {result['total']} 款，展示 {len(items)} 款"
                 if "total" in result else "模拟商品")
        return "\n".join([title, *map(display, items)])
