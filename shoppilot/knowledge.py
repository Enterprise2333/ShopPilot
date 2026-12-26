"""Local Markdown knowledge base. Product facts remain in the catalog."""
import argparse
import hashlib
import json
import math
import os
import re
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import embedding
from .ranking import tokens

ROOT = Path(__file__).resolve().parents[1] / "knowledge_base"
LOCK = threading.Lock()
COMMON = {"怎么", "什么", "如何", "选择", "适合", "镜头", "机身", "相机", "推荐", "需要", "可以", "哪些", "么选", "么是", "么用", "选镜", "怎样", "一种", "的是"}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sections(text):
    """Split at Markdown headings and paragraph boundaries, cap long passages."""
    title, parts = "", []
    for line in [*text.splitlines(), "# END"]:
        heading = re.match(r"^#{1,6}\s+(.+)", line)
        if not heading:
            if line.strip():
                parts.append(line.strip())
            continue
        body = "\n".join(parts)
        while body:
            cut = len(body)
            if cut > 420:
                boundary = max(body.rfind(c, 250, 420) for c in ("。", "\n", "！", "？", " "))
                cut = boundary + 1 if boundary >= 0 else 420
            yield title, body[:cut].strip()
            body = body[cut:].lstrip()
        title, parts = heading[1][:70], []


def chunks(folder):
    if not folder.is_dir():
        raise FileNotFoundError(folder)
    for path in sorted(folder.glob("*.md")):
        if path.is_symlink() or not re.fullmatch("[a-z0-9_-]+", path.stem):
            continue
        text = path.read_text(encoding="utf-8")
        version = digest(text)[:12]
        for number, (heading, body) in enumerate(sections(text), 1):
            yield {"doc_id": path.stem, "chunk_id": f"{path.stem}-{number}",
                   "version": version, "source": f"guides/{path.name}",
                   "title": heading or path.stem, "text": body,
                   "hash": digest(heading + "\n" + body)}


def valid_vector(vector, backend):
    if not isinstance(vector, list):
        return False
    if backend == "lexical":
        return all(isinstance(word, str) for word in vector)
    return (len(vector) == 512
            and all(type(v) in (float, int) and -1 <= v <= 1 for v in vector)
            and math.isclose(sum(v * v for v in vector), 1, abs_tol=1e-4))


def keywords(text):
    # Do not score accidental bigrams spanning connectors, e.g. 幅和 in 全画幅和 APS-C.
    return set(tokens(re.sub("[和与的]", " ", text))) - COMMON


class KnowledgeBase:
    def __init__(self, root=ROOT, backend="auto"):
        if backend not in ("auto", "bge", "lexical"):
            raise ValueError("检索后端应为 auto、bge 或 lexical")
        self.folder = root / "guides"
        if backend == "auto":
            backend = "bge" if embedding.installed() else "lexical"
        self.backend = backend
        self.cache = root / "index" / f"{backend}.json"
        self.model = embedding.REVISION if backend == "bge" else "lexical-v3"

    def sync(self):
        # Source files are authoritative. Reuse vectors only, never stale text.
        with LOCK:
            docs = list(chunks(self.folder))
            try:
                data = json.loads(self.cache.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                data = {}
            old = {}
            if isinstance(data, dict) and data.get("model") == self.model:
                if isinstance(data.get("vectors"), dict):
                    old = data["vectors"]
            vectors = {}
            for doc in docs:
                key = doc["hash"]
                if key in vectors:
                    continue
                if valid_vector(old.get(key), self.backend):
                    vectors[key] = old[key]
                else:
                    text = doc["title"] + "\n" + doc["text"]
                    vectors[key] = (embedding.embed(text) if self.backend == "bge"
                                    else sorted(keywords(text)))
            current = {"model": self.model, "vectors": vectors}
            if data != current:
                self.cache.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache.parent,
                                        delete=False) as handle:
                    json.dump(current, handle, ensure_ascii=False)
                os.replace(handle.name, self.cache)
        return docs, vectors

    def search(self, query, *, limit=4):
        if not 1 <= limit <= 5:
            raise ValueError("检索条数应为 1–5")
        docs, vectors = self.sync()
        if not docs:
            return []
        terms = keywords(query)
        q = embedding.embed(query, query=True) if self.backend == "bge" else None
        hits = []
        for doc in docs:
            vector = vectors[doc["hash"]]
            if q is None:
                overlap = terms.intersection(vector)
                if not overlap or len(overlap) / len(terms) < .18:
                    continue
                title_hits = terms.intersection(keywords(doc["title"]))
                score = (.7 * len(overlap) + .3 * len(title_hits)) / len(terms)
            else:
                score = sum(a * b for a, b in zip(q, vector, strict=True))
                if score < .45 or (score < .55 and not terms.intersection(
                        keywords(doc["title"] + " " + doc["text"]))):
                    continue
            hits.append(dict(doc, score=round(score, 4)))
        hits.sort(key=lambda d: (-d["score"], d["chunk_id"]))
        if not hits:
            return []
        return [h for h in hits[:limit] if h["score"] >= hits[0]["score"] - .12]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare-bge", action="store_true", help="下载并校验中文向量模型")
    parser.add_argument("--query", help="检索本地指南")
    args = parser.parse_args()
    if args.prepare_bge:
        embedding.prepare()
        embedding.encoder()
    kb = KnowledgeBase()
    print(kb.backend, len(kb.sync()[0]), "个片段")
    if args.query:
        for hit in kb.search(args.query):
            print(hit["chunk_id"], hit["score"], hit["title"])
