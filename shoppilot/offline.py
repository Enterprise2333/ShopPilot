"""Small command grammar to exercise real tools without an API key."""
import re

from .guard import TARGET
from .shopping import EXAMPLE
from .retrieval import NO_EVIDENCE

FIT = {"compatible": "可直装，覆盖完整画幅", "mount_mismatch": "卡口不匹配",
       "unknown": "缺少适配数据，无法确认", "crop_required": "同卡口，需要裁切"}
ERRORS = {"NEED_PAIR": "请提供机身和镜头编号，例如「兼容 C001 L001」。",
          "NOT_FOUND": "未找到模拟商品，请核对编号。", "INVALID_ID": "商品编号格式错误。",
          "DUPLICATE_ID": "商品编号重复。", "INVALID_COUNT": "详情需要 1–5 款，对比需要 2–5 款。",
          "MIXED_CATEGORIES": "只能对比同类商品。", "INVALID_CAMERA": "请为镜头指定有效机身编号。",
          "WRONG_CATEGORY": "请先给机身编号，再给镜头编号。",
          "INVALID_RANGE": "数值范围有误，请检查预算、重量和返回数量。"}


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
    def __init__(self, tools, retrieval, guard):
        self.guard = guard
        self.retrieval = retrieval
        self.tools = tools
        self.last = None

    async def reply(self, message):
        previous, self.last = self.last, None
        cmd, *args = message.split()
        kb = self.retrieval
        plan = self.guard.plan
        if plan.action == "consult":
            if kb.mode == "disabled":
                return "选购指南已关闭，仍可查询商品。"
            if kb.mode == "agentic":
                await kb.search_knowledge(" ".join(args) if cmd == "知识" else message)
            if kb.last_error == "KB_UNAVAILABLE":
                return "选购指南暂时不可用，仍可查询商品。"
            if not kb.sources:
                return NO_EVIDENCE
            best = next(iter(kb.sources.values()))
            return f"《{best['title']}》[{best['chunk_id']}]\n{best['text']}"
        if plan.action in TARGET:
            result = self.guard.run_planned(self.tools)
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
        items = result.get("items", [result])
        if len(items) == 1 and "product_id" in items[0]:
            self.last = items[0]["product_id"]
        return render_result(result, plan)


def render_result(result, plan):
    if "status" in result:
        return (f"模拟检查 · {result['camera_id']} + {result['lens_id']} · "
                f"{FIT[result['status']]} ({result['status']})")
    if "error" in result:
        return ERRORS.get(result["error"], "请检查筛选条件。")
    items = result.get("items", [result])
    if not items:
        opts = plan.state.filters
        limits = [opts["camera_id"]] if opts.get("camera_id") else []
        if "max_price" in opts:
            limits.append(f"不超过 {opts['max_price']} 元")
        if opts.get("original"):
            limits.append("原厂")
        if opts.get("condition"):
            limits.append("全新" if opts["condition"] == "new" else "二手")
        context = "、".join(limits)
        return (f"按{context}筛选，" if context else "") + "没有符合全部条件的在售商品。要调整哪个条件？"
    title = (f"模拟目录 · 共 {result['total']} 款，展示 {len(items)} 款"
             if "total" in result else "模拟商品")
    return "\n".join([title, *map(display, items)])
