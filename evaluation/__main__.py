"""Run with python -m evaluation. Real requests always require --live."""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

from shoppilot.chat import Settings
from shoppilot.embedding import installed
from .cases import TASKS
from .run import run
from .snapshot import PINNED

MODES = ("disabled", "static", "agentic")


def main():
    parser = argparse.ArgumentParser(description="ShopPilot 100 项合成导购评测，默认不调用外部 API。")
    parser.add_argument("--live", action="store_true", help="向 DeepSeek 发送合成任务，可能产生费用")
    parser.add_argument("--rag", choices=(*MODES, "all"), default="all")
    parser.add_argument("--backend", choices=("auto", "lexical", "bge"), default="auto")
    parser.add_argument("--limit", type=int, default=len(TASKS), help="每种策略执行前 N 个任务")
    parser.add_argument("--rates", type=float, nargs=2, metavar=("INPUT", "OUTPUT"),
                        help="估计输入和输出单价，单位为人民币元/百万 Token")
    args = parser.parse_args()
    if not 1 <= args.limit <= len(TASKS):
        parser.error("--limit 应在 1–100 之间")
    if args.rates and (not args.live or any(not math.isfinite(x) or x < 0 for x in args.rates)):
        parser.error("--rates 仅用于在线评测，请填写两个非负有限单价")
    try:
        cfg = (replace(Settings.load("deepseek"), log_events=False, temperature=0.0)
               if args.live else Settings())
    except ValueError as e:
        parser.error(str(e))
    modes = MODES if args.rag == "all" else (args.rag,)
    backend = args.backend
    if backend == "auto":
        backend = "bge" if installed() else "lexical"
    if backend == "bge" and not installed():
        parser.error("未安装本地 BGE 文件或依赖。请先准备模型或使用 --backend lexical")
    tasks = TASKS[:args.limit]
    now = datetime.now(timezone.utc)
    print(cfg.mode, backend, modes, len(tasks), "tasks per mode", flush=True)
    groups, recall = asyncio.run(run(tasks, cfg, modes, backend, args.rates))
    report = dict(started=now.isoformat(), engine=cfg.mode, backend=backend, snapshots=PINNED,
                  model=cfg.model if args.live else None, temperature=cfg.temperature, thinking=args.live,
                  max_retries=0, rates_cny_per_million=args.rates, requested_modes=modes,
                  python=sys.version.split()[0], independent=recall, modes=groups)
    folder = Path(__file__).resolve().parents[1] / "logs" / "benchmarks"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{cfg.mode}-{backend}-{now:%Y%m%dT%H%M%S%f}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print("Recall@5", recall["recall_at_5"], "Top1", recall["top1"])
    for mode, data in groups.items():
        s = data["summary"]
        print(mode, f"{s['passed']}/{s['tasks']}", "P50/P95 (ms)", s["latency"]["elapsed_ms"],
              "retrieval calls", s["retrieval_calls"], "failures", s["failures"])
    print(path)
    if len(groups) != len(modes) or any("outcome" not in r for g in groups.values() for r in g["rows"]):
        raise SystemExit("服务中断，结果不完整。已停止发送，未重试。")


if __name__ == "__main__":
    main()
