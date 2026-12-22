"""Create the local demo database atomically. Nothing here is a real quote."""
from contextlib import closing
from pathlib import Path
import sqlite3

DB = Path(__file__).resolve().parent.parent / "shoppilot-demo.db"
VERSION = 1
APP_ID = 0x53504854

# Deliberately synthetic names, compatibility, prices and inventory.
SYSTEMS = [
    ("Sony", "E"), ("Canon", "RF"), ("Nikon", "Z"),
    ("Lumix", "L"), ("Fuji", "X"),
]
LENSES = [
    ("100–400", 6499, 1135, "长焦 变焦 航空 野生 体育"),
    ("150–500", 7499, 1725, "长焦 变焦 航空 野生 体育"),
    ("200–600", 10999, 2115, "长焦 变焦 航空 野生"),
    ("24–70", 4699, 685, "标准 变焦 旅行 人像"),
    ("16–35", 5399, 520, "广角 变焦 风光 旅行"),
    ("50", 1399, 215, "标准 定焦 人像 街拍"),
    ("70–300", 3699, 625, "长焦 变焦 旅行 体育"),
    ("90", 3999, 540, "微距 定焦 花卉"),
]


def rows():
    for index, (brand, mount) in enumerate(SYSTEMS):
        for j, (name, price, grams, tags) in enumerate([
            ("Classic", 6199, 650, "旅行 人像"),
            ("Sport", 13999, 760, "体育 航空 野生"),
            ("Pocket", 4199, 375, "旅行 街拍"),
            ("Studio", 10999, 810, "风光 人像"),
        ]):
            sku = f"C{index * 4 + j + 1:03}"
            sensor = "APS-C" if mount == "X" or j == 2 else "FF"
            label = "A7M3" if sku == "C001" else name
            yield (sku, "camera", f"Demo {brand} {label}", brand, mount, sensor,
                   price + index * 170, grams + index * 8, 0 if sku == "C020" else 4,
                   "used" if j == 3 else "new", tags)
        for j, (focal, price, grams, tags) in enumerate(LENSES):
            sku = f"L{index * 8 + j + 1:03}"
            coverage = "APS-C" if mount == "X" or j == 6 else "FF"
            yield (sku, "lens", f"Demo {focal} mm", brand if j != 1 else "Optix",
                   None if sku == "L040" else mount, coverage,
                   price + index * 125, grams + index * 7, 0 if sku == "L016" else 5,
                   "used" if j == 5 else "new", tags)


def compatibility(camera, lens):
    if not camera["mount"] or not lens["mount"]:
        return "unknown"
    if camera["mount"] != lens["mount"]:
        return "mount_mismatch"
    if camera["format"] == "FF" and lens["format"] == "APS-C":
        return "crop_required"
    return "compatible"


def initialize(path=DB, *, refresh=False):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        app = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if app == APP_ID and version == VERSION:
            if not refresh:
                return
            db.execute("DELETE FROM compatibility")
            db.execute("DELETE FROM attributes")
            db.execute("DELETE FROM products")
        elif app or version or db.execute("SELECT 1 FROM sqlite_master").fetchone():
            raise ValueError("拒绝修改未知数据库或版本")
        else:
            db.execute(f"PRAGMA application_id = {APP_ID}")
            db.execute(f"PRAGMA user_version = {VERSION}")
            db.execute("""CREATE TABLE products (
                product_id TEXT PRIMARY KEY, category TEXT NOT NULL, name TEXT NOT NULL,
                brand TEXT NOT NULL, price_cny INTEGER NOT NULL CHECK(price_cny>0),
                stock INTEGER NOT NULL CHECK(stock>=0), condition TEXT NOT NULL)""")
            db.execute("""CREATE TABLE attributes (
                product_id TEXT PRIMARY KEY REFERENCES products, mount TEXT,
                format TEXT NOT NULL, weight_g INTEGER NOT NULL CHECK(weight_g>0),
                tags TEXT NOT NULL)""")
            db.execute("""CREATE VIEW catalog AS SELECT * FROM products
                          JOIN attributes USING(product_id)""")
            db.execute("""CREATE TABLE compatibility (
                camera_id TEXT REFERENCES products, lens_id TEXT REFERENCES products,
                status TEXT NOT NULL, PRIMARY KEY(camera_id, lens_id))""")
        for sku, category, name, brand, mount, sensor, price, grams, stock, state, tags in rows():
            db.execute("INSERT INTO products VALUES(?,?,?,?,?,?,?)",
                       (sku, category, name, brand, price, stock, state))
            db.execute("INSERT INTO attributes VALUES(?,?,?,?,?)",
                       (sku, mount, sensor, grams, tags))
        db.row_factory = sqlite3.Row
        cameras = db.execute("SELECT * FROM catalog WHERE category='camera'").fetchall()
        lenses = db.execute("SELECT * FROM catalog WHERE category='lens'").fetchall()
        db.executemany("INSERT INTO compatibility VALUES(?,?,?)", (
            (c["product_id"], l["product_id"], compatibility(c, l))
            for c in cameras for l in lenses
        ))


if __name__ == "__main__":
    initialize(refresh=True)
    print(f"{DB.name} · 20 台模拟机身，40 支模拟镜头")
