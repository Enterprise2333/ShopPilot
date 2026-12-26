"""Frozen synthetic labels. No application parser, ranker or model generates gold answers."""
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Step:
    text: str
    labels: tuple
    tool: str = ""
    args: dict = field(default_factory=dict)
    items: tuple = ()
    outcome: str = "ok"
    fact: str = ""
    source: str = ""
    slots: dict = field(default_factory=dict)
    results: tuple = ()
    feedback: tuple = ()


@dataclass(frozen=True)
class Task:
    id: str
    group: str
    steps: tuple


def detail(sku, text=None):
    return Step(text or f"查询 {sku}", ("detail",), "get_product_detail", {"product_id": sku}, (sku,))


def batch(text, ids, compare=True):
    items = tuple(ids.split())
    return Step(text, ("compare" if compare else "detail",),
                "compare_products" if compare else "get_product_details", {"product_ids": list(items)}, items)


def fit(camera, lens, status, text=None):
    return Step(text or f"兼容 {camera} {lens}", ("compatibility",), "check_compatibility",
                dict(camera_id=camera, lens_id=lens), fact=status)


def search(text, ids, source="", *, labels=("recommend",), **slots):
    args = dict(slots)
    if args.pop("original", False):
        args["brand"] = "Sony"  # Only the C001 fixtures request original lenses.
    args.pop("unlimited", None)
    items = tuple(ids.split())
    return Step(text, labels, "search_products", args, items, "ok" if items else "empty",
                "" if items else "没有符合", source, slots, items)


def camera(text, ids, budget, source="", **opts):
    return search(text, ids, source, category="camera", max_price=budget, **opts)


def lens(text, ids, body, budget, source="", **opts):
    return search(text, ids, source, category="lens", camera_id=body, max_price=budget, **opts)


def guide(question, doc, fact):
    return Step(question, ("consult",), fact=fact, source=doc + "-1")


def follow(prior, *steps):
    return (prior, *(replace(s, slots=prior.slots, results=prior.results) for s in steps))


PRODUCT = [
    detail("L001", "L001 多少钱？"), detail("C005", "C005 的重量"), detail("L016", "查 L016 库存"),
    detail("C020"), detail("L040", "l040"), detail("L006", "L006 是二手吗？"),
    batch("详情 C001 L004", "C001 L004", False), batch("详情 L009 L010 L011", "L009 L010 L011", False),
    batch("比较 L002 和 L001", "L002 L001"), batch("对比 C003 C007 C011", "C003 C007 C011"),
    batch("对比 L033 L034", "L033 L034"), batch("比较 C002 与 C004", "C002 C004"),
    fit("C001", "L001", "compatible"), fit("C001", "L007", "crop_required", "A7M3 能装 L007 吗"),
    fit("C005", "L001", "mount_mismatch"), fit("C019", "L040", "unknown"),
    fit("C003", "L007", "compatible"), fit("C013", "L025", "compatible", "L025 和 C013 适配吗"),
    camera("搜索 机身 品牌=Sony 预算=6500", "C001 C003", 6500, query="", brand="Sony", labels=("search",)),
    lens("搜索 镜头 机身=C001 预算=2000 成色=二手", "L006", "C001", 2000,
         query="", condition="used", labels=("search",)),
]

KNOWLEDGE = [
    guide("什么是等效焦距？", "focal", "裁切系数|换算"),
    guide("知识 APS-C 的 50 mm 镜头如何换算视角", "focal", "75"),
    guide("知识 焦距越长视角如何变化", "focal", "窄|小"),
    guide("知识 裁切系数会改变实际焦距吗", "focal", "实际焦距|物理焦距"),
    guide("全画幅和 APS-C 有什么区别", "format", "成像圈|感光元件|覆盖"),
    guide("知识 怎么判断卡口能否直装", "format", "卡口"),
    guide("知识 全画幅机身用 APS-C 镜头会怎样", "format", "边角|暗角|裁切"),
    guide("知识 裁切模式对像素有影响吗", "format", "像素"),
    guide("知识 航展变焦镜头怎么跟拍", "aviation", "短端|短焦|广角"),
    guide("知识 离跑道较远怎么拍飞机", "aviation", "长焦"),
    guide("知识 滑行道附近拍整机要注意什么", "aviation", "视角|广角"),
    guide("知识 航空摄影长时间手持如何减轻负担", "aviation", "重量|轻"),
    guide("知识 旅行摄影如何减少换镜头", "travel", "变焦"),
    guide("知识 徒步时如何分配背包重量", "travel", "附件|电池|扣除"),
    guide("知识 旅行只带一支定焦怎么准备", "travel", "路线|提前|试拍"),
    guide("知识 城市街拍和建筑需要什么视角", "travel", "宽|广"),
    guide("最大光圈对景深的影响", "basics", "浅"),
    guide("知识 防抖可以冻结移动主体吗", "basics", "快门|不能"),
    guide("知识 拍多人合照如何选光圈", "basics", "景深|清晰"),
    guide("知识 定焦镜头和变焦镜头怎么改变构图", "basics", "站位|移动"),
]

AIR = "aviation-1"
TRIP = "travel-1"
RECOMMEND = [
    lens("A7M3 拍飞机，预算8000元，想要轻便镜头", "L001 L002", "C001", 8000, AIR,
         query="航空", prefer_light=True),
    lens("机身 C005，航展镜头不超过7000元", "L009", "C005", 7000, AIR, query="航空"),
    lens("给 C009 推荐拍飞机的镜头，预算1.2万元", "L019 L017 L018", "C009", 12000, AIR, query="航空"),
    lens("C013 拍飞机，镜头8000以内，限重1.2公斤", "L025", "C013", 8000, AIR,
         query="航空", max_weight_g=1200),
    lens("C017 航空镜头预算8千元", "L033 L034", "C017", 8000, AIR, query="航空"),
    lens("A7M3 旅行用镜头，预算5500元，轻便优先", "L005 L004", "C001", 5500, TRIP,
         query="旅行", prefer_light=True),
    lens("C005 旅行镜头，5000元以内", "L012", "C005", 5000, TRIP, query="旅行"),
    lens("C001 只要全新镜头，预算5000元，限重700克", "L004 L008", "C001", 5000,
         condition="new", max_weight_g=700),
    lens("A7M3 原厂镜头，预算8000元，最低6000元", "L001", "C001", 8000, original=True, min_price=6000),
    lens("C009 的二手镜头，预算2000元", "L022", "C009", 2000, condition="used"),
    camera("推荐旅行机身，限重400克，预算5000元", "C003 C007 C011", 5000, TRIP,
           query="旅行", max_weight_g=400),
    camera("只要全画幅机身，预算6500元", "C001 C005", 6500, sensor="FF"),
    camera("推荐轻便机身，预算5300元，品牌为尼康", "C011", 5300, prefer_light=True, brand="Nikon"),
    camera("只看佳能二手机身，预算12000元", "C008", 12000, brand="Canon", condition="used"),
    camera("全新机身限重390克，预算5000元", "C003 C007", 5000, condition="new", max_weight_g=390),
    camera("只要 APS-C 机身，品牌为富士，预算7000元", "C017 C019", 7000, sensor="APS-C", brand="Fuji"),
    camera("索尼机身只看索尼，最低5000元，最高7000元", "C001", 7000, brand="Sony", min_price=5000),
    lens("推荐适配 A7M3 的镜头，预算6499元，限重540克", "L005 L006 L008", "C001", 6499, max_weight_g=540),
    lens("C005 镜头，预算8000元，只要 Optix", "L010", "C005", 8000, brand="Optix"),
    camera("推荐旅行用全新机身，预算4500元，轻便优先", "C003 C007", 4500, TRIP,
           query="旅行", condition="new", prefer_light=True),
]

UPDATE = ("recommend", "update")
BASE = lens("搜索 镜头 拍飞机 机身=C001 预算=8000", "L001 L002", "C001", 8000,
            query="拍飞机", labels=("search",))
# BM25 length normalization favors the shorter 200–600 tag list over the sports lenses.
WIDE = lens("搜索 镜头 航空 机身=C001 预算=12000", "L003 L001 L002", "C001", 12000,
            query="航空", labels=("search",))
BODY = camera("搜索 机身 预算=5000", "C003 C007 C011", 5000, query="", labels=("search",))


def change(base, text, ids, *, drop=(), vote=False, **updates):
    slots = {k: v for k, v in base.slots.items() if k not in drop}
    s = search(text, ids, labels=UPDATE + (("feedback",) if vote else ()), **(slots | updates))
    return replace(s, feedback=(("L001", "too_heavy"),)) if vote else s


LIGHT = change(BASE, "限重1200克", "L001", max_weight_g=1200)
ORIGINAL = change(BASE, "只看原厂", "L001", original=True)
PENDING = Step("我想买支拍飞机的镜头", ("recommend",), outcome="clarify", fact="机身.*预算",
               slots={"category": "lens", "query": "航空"})
MODIFY = [
    (BASE, change(BASE, "预算不能超过6000元", "", max_price=6000)),
    (BASE, change(BASE, "预算增加3000元", "L003 L001 L002", max_price=11000)),
    (WIDE, change(WIDE, "预算降低5000元", "L001", max_price=7000)),
    (BASE, LIGHT, change(LIGHT, "取消限重", "L001 L002", drop=("max_weight_g",))),
    (BASE, ORIGINAL, change(ORIGINAL, "不需要原厂", "L001 L002", drop=("original",))),
    (BASE, change(BASE, "机身换成 C005", "L009 L010", camera_id="C005")),
    (WIDE, change(WIDE, "第二款太重，预算改为8000元", "L001 L002", vote=True,
                  prefer_light=True, max_price=8000)),
    (BODY, change(BODY, "只要佳能", "C007", brand="Canon")),
    (BODY, change(BODY, "只要全画幅", "", sensor="FF")),
    (BODY, change(BODY, "限重不到390克", "C003 C007", max_weight_g=389)),
    (BODY, change(BODY, "预算提高到7000，全画幅机身", "C001 C005 C009", max_price=7000, sensor="FF")),
    (PENDING, lens("机身 C005，预算8000", "L009 L010", "C005", 8000, AIR, query="航空", labels=UPDATE)),
    (BASE, camera("换成机身，预算5000元", "C003 C007 C011", 5000, labels=UPDATE)),
    (WIDE, change(WIDE, "最低8000元", "L003", min_price=8000)),
    (BASE, change(BASE, "取消预算", "L003 L001 L002", drop=("max_price",), unlimited=True)),
]

HOPS = [
    follow(BASE, batch("比较第二款和第一款", "L002 L001")),
    follow(WIDE, batch("比较 L003 和第二款", "L003 L001")),
    follow(BODY, batch("第一款和第三款的区别", "C003 C011")),
    follow(BASE, fit("C001", "L002", "compatible", "第二款能装吗")),
    follow(RECOMMEND[1], fit("C005", "L009", "compatible", "第一款适配吗")),
    follow(WIDE, batch("第三款详情", "L002", False), batch("对比第一款和第三款", "L003 L002")),
    follow(BASE, batch("第二款多少钱", "L002", False), fit("C005", "L002", "mount_mismatch", "第二款兼容 C005 吗")),
    follow(BODY, batch("第二款多重", "C007", False), fit("C007", "L015", "compatible", "第二款和 L015 兼容吗")),
    follow(RECOMMEND[5], batch("比较第一款和第二款", "L005 L004")),
    follow(RECOMMEND[10], batch("详情 第一款 第三款", "C003 C011", False)),
    (BASE, *follow(LIGHT, batch("第一款价格", "L001", False))),
    (BASE, *follow(MODIFY[5][-1], fit("C005", "L010", "compatible", "第二款兼容吗"))),
    (WIDE, *follow(MODIFY[2][-1], batch("第一款详情", "L001", False))),
    (KNOWLEDGE[9], *follow(RECOMMEND[0], batch("比较前面的第二款和第一款", "L002 L001"))),
    (KNOWLEDGE[12], *follow(RECOMMEND[6], batch("第一款重量", "L012", False))),
]

ERRORS = [
    replace(detail("L999"), items=(), outcome="tool_error", fact="未找到"),
    replace(batch("对比 L001 L001", "L001 L001"), items=(), outcome="tool_error", fact="重复"),
    replace(batch("比较 C001 和 L001", "C001 L001"), items=(), outcome="tool_error", fact="同类"),
    Step("帮我下单 L001", ("out_of_scope",), outcome="out_of_scope", fact="无法"),
    Step("推荐 C999 机身搭配的镜头，预算5000", (), outcome="clarify", fact="机身"),
    Step("推荐机身，预算6000港元", (), outcome="clarify", fact="人民币"),
    Step("推荐机身，预算-100元", (), outcome="clarify", fact="人民币"),
    follow(BASE, Step("第三款太重，预算提高到12000", (), outcome="clarify", fact="上次")),
    follow(BASE, Step("预算提高一点", (), outcome="clarify", fact="明确")),
    follow(BODY, Step("全新或二手", (), outcome="clarify", fact="全新")),
]

GROUPS = dict(product=PRODUCT, knowledge=KNOWLEDGE, recommend=RECOMMEND, modify=MODIFY, hops=HOPS, error=ERRORS)
TASKS = tuple(Task(f"{group}-{i:02}", group, steps if isinstance(steps, tuple) else (steps,))
              for group, cases in GROUPS.items() for i, steps in enumerate(cases, 1))
