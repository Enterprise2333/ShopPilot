"""BM25 on a small filtered candidate set. No tokenizer downloads."""
import math
import re
from collections import Counter

ALIASES = {
    "航空": ("拍飞机", "飞机", "航展", "航空摄影"),
    "旅行": ("出游", "旅游", "旅拍"),
    "野生": ("拍鸟", "打鸟", "野鸟", "动物"),
    "体育": ("运动", "赛事"),
    "风光": ("风景",),
    "sony": ("索尼",), "canon": ("佳能",), "nikon": ("尼康",),
    "fuji": ("富士",), "lumix": ("松下",),
}
SCENES = {"旅行", "野生", "航空", "风光", "花卉", "体育", "街拍", "人像"}


def tokens(text):
    text = text.lower()
    for canonical, aliases in ALIASES.items():
        for alias in aliases:
            text = text.replace(alias, canonical)
    for word in re.findall(r"[a-z]+[0-9a-z]*|\d+|[\u4e00-\u9fff]+", text):
        if word.isascii():
            yield word
        else:
            for i in range(len(word) - 1):
                yield word[i:i + 2]


def rank(items, query, target, light):
    if not items:
        return []
    terms = set(tokens(query))
    if query.strip() and not terms:
        return []
    scenes = terms & SCENES
    docs = [Counter(tokens(f"{p['name']} {p['brand']} {p['tags']}")) for p in items]
    average = sum(d.total() for d in docs) / len(docs)
    idf = {}
    for term in sorted(terms):
        n = sum(term in doc for doc in docs)
        idf[term] = math.log(1 + (len(docs) - n + .5) / (n + .5))
    raw = []
    for doc in docs:
        k = 1.2 * (.25 + .75 * doc.total() / average)
        raw.append(sum(w * doc[t] * 2.2 / (doc[t] + k) for t, w in idf.items()))
    best = max(raw)
    answer = []
    for p, relevance in zip(items, raw):
        if terms and not relevance:
            continue
        parts = {}
        if best:
            parts["text"] = (.30, relevance / best)
        if target:
            parts["budget"] = (.20, max(0, 1 - abs(p["price_cny"] - target) / target))
        if scenes:
            parts["scene"] = (.30, len(scenes.intersection(p["tags"].split())) / len(scenes))
        if light:
            parts["light"] = (.20, 1 / (1 + p["weight_g"] / 1000))
        total = sum(w for w, _ in parts.values())
        score = sum(w * v for w, v in parts.values()) / total if total else 0
        answer.append(dict(p, score=round(score, 6),
                           matches={key: round(v, 3) for key, (_, v) in parts.items()}))
    return sorted(answer, key=lambda p: (-p["score"], p["product_id"]))
