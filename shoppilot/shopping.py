"""Session-local shopping state. Only user-derived changes are committed."""
import re
from dataclasses import dataclass, replace
from decimal import Decimal

from .catalog import CONSTRAINT, get_product_detail
from .ranking import SCENES, tokens


class Clarify(ValueError):
    """A rejected change leaves the previous shopping state untouched."""


@dataclass(frozen=True)
class ShoppingState:
    version: int = 0
    # Each immutable slot holds (field, value, origin).
    slots: tuple = ()
    results: tuple = ()
    feedback: tuple = ()

    @property
    def filters(self):
        return {k: v for k, v, origin in self.slots}

    @property
    def origins(self):
        return {k: origin for k, v, origin in self.slots}


@dataclass(frozen=True)
class Decision:
    state: ShoppingState
    intents: tuple = ()
    action: str = ""
    ids: tuple = ()
    message: str = ""


TEXT_FIELDS = {"category", "camera_id", "query", "condition", "brand", "mount", "sensor"}
NUMBER_FIELDS = {"max_price", "min_price", "target_price", "max_weight_g", "limit"}
FIELDS = TEXT_FIELDS | NUMBER_FIELDS | {"prefer_light", "original", "unlimited"}


def update_shopping_state(state, *, version, changes, remove=(), inferred=(), fresh=False):
    """Validate a complete delta first, then return a new immutable snapshot."""
    if type(version) is not int or version != state.version:
        raise Clarify("条件已经变化，请按最新结果重试。")
    if (not changes.keys() <= FIELDS or not set(remove) <= FIELDS
            or set(remove).intersection(changes) or not set(inferred) <= changes.keys()):
        raise Clarify("筛选条件有冲突，请确认需要修改的项目。")
    switching = "category" in changes and state.filters.get("category") != changes["category"]
    slots = {} if fresh or switching else {k: (v, src) for k, v, src in state.slots}
    for key in remove:
        slots.pop(key, None)
    for key, value in changes.items():
        if key in TEXT_FIELDS:
            valid = isinstance(value, str) and len(value) <= 120 and (key == "query" or value.strip())
        elif key in NUMBER_FIELDS:
            valid = type(value) is int and 0 <= value <= 10**9
        else:
            valid = type(value) is bool
        if not valid:
            raise Clarify("请检查筛选条件的类型、数值和单位。")
        if key in inferred and slots.get(key, (None, None))[1] == "explicit":
            continue
        slots[key] = (value, "inferred" if key in inferred else "explicit")
    opts = {k: v for k, (v, src) in slots.items()}
    if (opts.get("category") not in ("camera", "lens")
            or opts.get("condition", "new") not in ("new", "used")
            or opts.get("sensor", "FF") not in ("FF", "APS-C")
            or not 1 <= opts.get("limit", 3) <= 10 or opts.get("target_price") == 0
            or opts.get("min_price", 0) > opts.get("max_price", 10**9)):
        raise Clarify("请核对品类、成色、金额范围和返回数量。")
    if opts.get("unlimited") and "max_price" in opts:
        raise Clarify("请确认是否需要预算上限。")
    if "camera_id" in opts:
        camera = get_product_detail(opts["camera_id"])
        if opts["category"] != "lens" or camera.get("category") != "camera":
            raise Clarify("未找到对应的机身，请提供正确的机身编号。")
        if opts.get("mount", camera["mount"]).upper() != camera["mount"]:
            raise Clarify("卡口与机身冲突，请确认机身或卡口。")
        if opts.get("original") and opts.get("brand", camera["brand"]).lower() != camera["brand"].lower():
            raise Clarify("指定品牌与原厂要求冲突，请确认品牌。")
    elif opts.get("original") and opts["category"] != "lens":
        raise Clarify("请先说明要搭配镜头的机身。")
    return ShoppingState(version + 1, tuple((k, *v) for k, v in sorted(slots.items())),
                         feedback=() if fresh or switching else state.feedback)


def search_args(state):
    args = state.filters
    args.pop("unlimited", None)
    if args.pop("original", False) and "camera_id" in args:
        args["brand"] = get_product_detail(args["camera_id"])["brand"]
    return args


ORDINAL = re.compile(r"第\s*([一二三四五六七八九十]|[0-9]+)\s*[款个支台件]?")
CODE = re.compile(r"(?<![A-Za-z0-9])[CL][0-9]{3}(?![A-Za-z0-9])", re.I)
MONEY = re.compile(
    r"(?P<prefix>不超过|不高于|最多|最高|上限|不低于|至少|最低|预算|限|低于|不到|高于|超过|大约|约)?"
    r"(?:提高到|降到|调整为|改为|改成|为|到|是|在|至|[:：=])?"
    r"(?<![A-Za-z0-9.])(?P<n>[0-9]+(?:\.[0-9]+)?)(?P<unit>万|千|[kK](?![gG]))?"
    r"(?P<currency>元|块)?(?P<suffix>以内|以下|以上|左右|上下)?(?![A-Za-z0-9.克斤])")
WEIGHT = re.compile(r"(?<![A-Za-z0-9.])([0-9]+(?:\.[0-9]+)?)(千克|公斤|kg|克|g)(?![A-Za-z])", re.I)
SENSOR = re.compile(r"全画幅|半画幅|APS-?C|(?<![a-z])FF(?![a-z])", re.I)


def normalize(text):
    compact = re.sub(r"\s+", "", text)
    # Match the whole negated operator before the positive suffix (超过/高于).
    compact = re.sub(r"(?:不能|不得|不要|不可|不允许|不应|别|不)(?:超过|超出|高于|超)", "不超过", compact)
    return re.sub(r"(?:不能|不得|不要|不可|不应|别)低于", "不低于", compact)


def resolve(text, state):
    ids = []
    for match in ORDINAL.finditer(text):
        if text[match.end():match.end()+1] in tuple("一二三四五六七八九十百"):
            raise Clarify("请用阿拉伯数字明确商品序号。")
        number = match[1]
        nth = int(number) if number.isascii() else "一二三四五六七八九十".index(number) + 1
        if not 1 <= nth <= len(state.results):
            raise Clarify(f"上次只展示了 {len(state.results)} 款，无法确定第{number}款。请指定商品编号。")
        ids.append(state.results[nth - 1])
    return tuple(ids)


def amount(number, scale):
    if len(number) > 16:
        raise Clarify("数值超出范围。")
    value = Decimal(number) * scale
    if value != int(value):
        raise Clarify("请使用整数元或整数克。")
    return int(value)


def numeric_changes(text, previous=None):
    updates, remove = {}, set()

    def put(key, value):
        if key in updates and updates[key] != value:
            raise Clarify("同一条件有多个数值，请确认以哪个为准。")
        updates[key] = value

    if re.search(r"预算不限|不限预算|取消预算|去掉预算|不限制价格", text):
        remove.update(("max_price", "min_price", "target_price"))
        put("unlimited", True)
    if re.search(r"不限重|取消限重|重量不限", text):
        remove.add("max_weight_g")
    if re.search(r"[负\-－]\d|\d(?:美元|港币|港元|斤|磅)|[美港]元|[$€]|(?<![A-Za-z0-9])\d{1,3},\d{3}(?!\d)", text):
        raise Clarify("请用人民币元和克或千克填写金额与限重，数字间不要加分隔符。")
    if re.search(r"(?:不要|不是|不想要)(?:预算)?[0-9]", text):
        raise Clarify("请直接告诉我新的预算或限重。")
    if "限重" in text and "max_weight_g" not in remove and not WEIGHT.search(text):
        raise Clarify("请使用数字和重量单位，例如“限重 1200 克”。")
    for m in WEIGHT.finditer(text):
        grams = amount(m[1], 1000 if m[2].lower() in ("kg", "公斤", "千克") else 1)
        if (re.search(r"(?:至少|最低|不低于|(?<!不)(?:高于|超过))$", text[:m.start()])
                or text[m.end():].startswith(("以上", "左右"))):
            raise Clarify("重量只支持上限，请指定最多多少克。")
        put("max_weight_g", grams - int(text[:m.start()].endswith(("低于", "不到"))))
    rest = WEIGHT.sub("，", text)
    for m in MONEY.finditer(rest):
        if not any(m[k] for k in ("prefix", "unit", "currency", "suffix")) and not (
                m[0] == rest or ("预算" in rest and len(m["n"]) >= 3)):
            continue
        value = amount(m["n"], {"万": 10000, "千": 1000, "K": 1000, "k": 1000}.get(m["unit"], 1))
        relative = re.search(r"(提高|增加|加|降低|减少|减)$", rest[:m.start("n")])
        if relative:
            if previous is None:
                raise Clarify("请先指定原来的预算上限。")
            sign = -1 if relative[1] in ("减少", "降低", "减") else 1
            put("max_price", previous + sign * value)
        elif m["suffix"] in ("左右", "上下") or m["prefix"] in ("约", "大约"):
            put("target_price", value)
        elif m["suffix"] == "以上" or m["prefix"] in ("不低于", "至少", "最低", "高于", "超过"):
            put("min_price", value + int(m["prefix"] in ("高于", "超过")))
        else:
            put("max_price", value - int(m["prefix"] in ("低于", "不到")))
    if "预算" in rest and not ({"max_price", "min_price", "target_price"} & (remove | updates.keys())):
        raise Clarify("请明确新的预算金额，例如“预算提高到 12000 元”。")
    if {"max_price", "target_price"} & updates.keys():
        remove.add("unlimited")
    return updates, remove


COMMAND_FIELDS = {"预算": "max_price", "最低": "min_price", "目标": "target_price",
          "限重": "max_weight_g", "数量": "limit", "机身": "camera_id",
          "品牌": "brand", "卡口": "mount", "成色": "condition", "画幅": "sensor"}
STATES = {"全新": "new", "二手": "used"}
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
            field = COMMAND_FIELDS.get(key)
            if not field or field in opts or not value or "=" in value:
                raise ValueError
            if field == "condition":
                value = STATES.get(value, value)
            elif field == "sensor":
                value = {"全画幅": "FF", "半画幅": "APS-C", "APSC": "APS-C"}.get(value.upper(), value.upper())
            elif field not in ("camera_id", "brand", "mount"):
                if not re.fullmatch(r"[0-9]+", value):
                    raise ValueError
                value = int(value)
            opts[field] = value
        elif word.startswith(tuple(COMMAND_FIELDS)) or CONSTRAINT.search(word):
            raise ValueError
        else:
            query.append(word)
    return dict(opts, query=" ".join(query))


def decide(text, state):
    """Resolve references against the previous displayed order before applying a delta."""
    cmd, *words = text.split()
    if cmd == "搜索":
        try:
            opts = filters(words)
        except ValueError:
            raise Clarify(f"请用空格分隔条件，每项只写一次。例如「{EXAMPLE}」。") from None
        new = update_shopping_state(state, version=state.version, changes=opts, fresh=True)
        return Decision(new, ("search",), "search")
    compact = normalize(text)
    if re.search("下单|付款|支付|购买链接|代购|查订单|退货退款", compact):
        return Decision(state, ("out_of_scope",), message="这里只提供选购建议和模拟商品查询，无法办理交易。")
    shopping = re.search(
        r"想买|推荐|找一|选一|预算|以内|以上|以下|左右|元|全新|二手|原厂|轻便|轻一|轻点|太重|太贵|"
        r"限重|公斤|千克|克|kg|换成|换机身|换个机身|不超过|低于|高于|最低|最多|至少|限[0-9]|"
        r"不限|品牌|只要|只看|仅限|最高|取消画幅|[0-9]+[gG]$", compact)
    if cmd == "知识" or (cmd not in ("详情", "兼容", "对比") and not CODE.search(text)
                       and not ORDINAL.search(text) and not shopping
                       and re.search("焦距|画幅|光圈|景深|裁切|如何选|怎么选", compact)):
        return Decision(state, ("consult",), "consult")
    refs = resolve(compact, state)
    codes = tuple(c.upper() for c in CODE.findall(text))
    ordered = tuple(code for _, code in sorted(
        [(m.start(), code) for m, code in zip(ORDINAL.finditer(text), refs)]
        + [(m.start(), code) for m, code in zip(CODE.finditer(text), codes)]))
    seeking_lens = (shopping and "镜头" in compact and not refs
                    and not any(code.startswith("L") for code in codes))
    if cmd == "兼容" or (not seeking_lens and re.search("兼容|能装|适配|能用吗", compact)):
        ids = codes + refs
        if "A7M3" in compact.upper() and "C001" not in ids:
            ids = ("C001", *ids)
        if len(ids) == 1 and ids[0].startswith("L") and state.filters.get("camera_id"):
            ids = (state.filters["camera_id"], *ids)
        if len(ids) == 2 and ids[0].startswith("L") and ids[1].startswith("C"):
            ids = ids[::-1]
        if len(ids) != 2:
            raise Clarify("请提供一台机身和一支镜头的编号，例如「兼容 C001 L001」。")
        return Decision(state, ("compatibility",), "compatibility", ids)
    if re.search("对比|比较|区别", compact):
        ids = ordered
        if not ids and state.results:
            ids = state.results
        if len(ids) < 2:
            raise Clarify("请指定要比较的两款或更多商品。")
        return Decision(state, ("compare",), "compare", ids)
    if cmd == "详情":
        if not words:
            raise Clarify("请指定要查看的商品编号或序号。")
        return Decision(state, ("detail",), "details", ordered if refs else tuple(words))
    pending_camera = state.filters.get("category") == "lens" and not state.filters.get("camera_id")
    if len(codes) == 1 and not refs and (codes[0].startswith("L")
            or (compact.upper() == codes[0] and not pending_camera)
            or re.search("查|价格|多少钱|多重|详情", compact) and "预算" not in compact):
        return Decision(state, ("detail",), "detail", codes)
    if any(code.startswith("L") for code in codes) and not refs:
        return Decision(state, ("detail",))
    if refs and not re.search("太重|太贵|预算|不要|轻点|换成", compact):
        return Decision(state, ("detail",), "details", refs)

    # When filling the camera slot, “机身 C005” names the body to pair with a lens.
    changing_camera = any(code.startswith("C") for code in codes) and (
        bool(re.search("换成|换为|改成|机身改|机身换", compact))
        or (state.filters.get("category") == "lens" and bool(re.search("机身|相机", compact))))
    if not changing_camera and re.search("机身换成|换机身为|机身改成", compact) and "A7M3" not in compact.upper():
        raise Clarify("请提供新机身的商品编号，例如 C005。")
    if not (shopping or changing_camera or (state.filters and (
            compact.isdigit() or "A7M3" in compact.upper() or (codes and not state.results)))):
        return Decision(state, ("detail",) if codes or "它" in compact else ())
    category = state.filters.get("category")
    if (changing_camera or "镜头" in compact or "A7M3" in compact.upper()
            or ("拍飞机" in compact and "机身" not in compact)):
        category = "lens"
    elif "机身" in compact or "相机" in compact:
        category = "camera"
    if not category:
        return Decision(state, ("update",), message="请先说明要选机身还是镜头。")
    raw = normalize(CODE.sub("", ORDINAL.sub("", text)))
    raw = re.sub("A7M3", "", raw, flags=re.I)
    previous = state.filters if category == state.filters.get("category") else {}
    delta, remove = numeric_changes(raw, previous.get("max_price"))
    delta["category"] = category
    inferred = set()
    if category == "lens":
        cameras = set(codes)
        if "A7M3" in compact.upper():
            cameras.add("C001")
        if len(cameras) > 1:
            raise Clarify("请只指定一台机身。")
        if cameras:
            delta["camera_id"] = cameras.pop()
        if "原厂" in compact:
            if re.search("不限原厂|不要求原厂|取消原厂|不需要原厂|不用原厂|原厂不限", compact):
                remove.add("original")
            elif "不要原厂" in compact:
                raise Clarify("请明确需要哪个副厂品牌。")
            else:
                delta["original"] = True
    if re.search("不要求轻便|不需要轻便|不用轻便|不在乎重量", compact):
        delta["prefer_light"] = False
    if re.search("不限品牌|品牌不限|取消品牌", compact):
        remove.update(("brand", "original"))
    for brand, names in (("Sony", "索尼|Sony"), ("Canon", "佳能|Canon"),
                         ("Nikon", "尼康|Nikon"), ("Fuji", "富士|Fuji"),
                         ("Lumix", "松下|Lumix"), ("Optix", "Optix")):
        if re.search(rf"(?:只要|品牌(?:是|为|=)?|只看|限定|仅限)(?:{names})(?!A7M3)", compact, re.I):
            if "brand" in delta:
                raise Clarify("请确认一个品牌。")
            delta["brand"] = brand
    if re.search("品牌(?:是|为|=)?[a-zA-Z]+", compact) and "brand" not in delta:
        raise Clarify("请确认目录中的品牌名称。")
    sensors = {"FF" if s.upper() in ("全画幅", "FF") else "APS-C" for s in SENSOR.findall(compact)}
    if re.search("不限画幅|画幅不限|取消画幅", compact):
        remove.add("sensor")
    elif sensors:
        if len(sensors) > 1 or re.search(rf"(?:不要|不买|排除|不考虑|不用|不需要)(?:{SENSOR.pattern})", compact, re.I):
            raise Clarify("请确认要选全画幅还是 APS-C。")
        delta["sensor"] = sensors.pop()
    scenes = sorted(set(tokens(compact)) & (SCENES | {"长焦", "微距", "广角", "定焦", "变焦"}))
    if scenes:
        delta["query"] = " ".join(scenes)
    if re.search("成色不限|不限成色", compact):
        remove.add("condition")
    else:
        wanted = set()
        for negated, label in re.findall(r"(不要|排除|不买|不考虑)?(二手|全新)", compact):
            wanted.add("new" if (label == "全新") != bool(negated) else "used")
        if len(wanted) > 1:
            raise Clarify("请确认想选全新还是二手。")
        if wanted:
            delta["condition"] = wanted.pop()
    if "取消轻便" in compact:
        remove.add("prefer_light")
    elif "prefer_light" not in delta and re.search("轻便|轻一点|轻点|轻一些", compact):
        delta["prefer_light"] = True
    elif "prefer_light" not in delta and "太重" in compact:
        delta["prefer_light"] = True
        inferred.add("prefer_light")
    if "太贵" in compact and "max_price" not in delta:
        raise Clarify("希望把预算降到多少元？")
    if "不要" in compact and not re.search("不要二手|不要全新", compact):
        raise Clarify("请明确要保留的条件或要排除的商品。")
    updated = update_shopping_state(state, version=state.version, changes=delta,
                                    remove=remove, inferred=inferred)
    intents = ["recommend"]
    if state.slots:
        intents.append("update")
    if refs and "太重" in compact:
        intents.append("feedback")
        updated = replace(updated, feedback=updated.feedback + ((refs[0], "too_heavy"),))
    opts = updated.filters
    missing = []
    if category == "lens" and not opts.get("camera_id"):
        missing.append("机身型号或编号")
    if not ({"max_price", "target_price", "unlimited"} & opts.keys()):
        missing.append("预算")
    if missing:
        return Decision(updated, tuple(intents), message="请补充" + "和".join(missing) + "。")
    return Decision(updated, tuple(intents), "search")
