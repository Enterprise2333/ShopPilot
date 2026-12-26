"""A fresh demo catalog and index per benchmark. Never modify the user's database."""
from contextlib import closing, contextmanager
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from shoppilot import catalog, seed
from shoppilot.knowledge import KnowledgeBase, ROOT
from .cases import TASKS


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        items = {r["product_id"]: dict(r) for r in db.execute("SELECT * FROM catalog")}
        pairs = list(map(tuple, db.execute("SELECT * FROM compatibility ORDER BY camera_id,lens_id")))
    guides = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / "guides").glob("*.md"))}
    return items, dict(tasks=digest([asdict(t) for t in TASKS]), catalog=digest([items, pairs]),
                       guides=digest(guides))


@contextmanager
def sandbox(backend):
    # Run in a dedicated CLI process. All catalog reads in a session use catalog.DB.
    original = catalog.DB
    with TemporaryDirectory() as folder:
        root = Path(folder)
        db = root / "benchmark.db"
        seed.initialize(db)
        items, hashes = snapshot(db)
        if hashes != PINNED:
            raise ValueError("评测任务、目录或指南已变化，请复核标注后再更新基线版本。")
        kb = KnowledgeBase(backend=backend)
        kb.cache = root / "index.json"
        try:
            catalog.DB = db
            yield kb, items
            if snapshot(db)[1] != hashes:
                raise ValueError("评测期间数据发生变化。")
        finally:
            catalog.DB = original


PINNED = {
    "tasks": "a3df9cf8ff24ee601c9f633ac5d96a6f7e9fb6f3fd4ab93cc993d21228dd998f",
    "catalog": "b6d020be2b54656e4be6261d84619cbef1d084b9189f27102aba7a133329abf5",
    "guides": "07e4cb69276b994700000151848ac170c7822f605f863641b1e38140f408a887",
}
