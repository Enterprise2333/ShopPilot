import argparse
import asyncio

from .chat import Session, Settings, describe_error


async def run(args):
    try:
        session = Session(Settings.load(args.mode))
    except ValueError as exc:
        raise SystemExit(str(exc))
    except Exception as exc:
        raise SystemExit(describe_error(exc))
    print(f"ShopPilot [{session.settings.mode}] · 模拟目录 · 试试「搜索 镜头 拍飞机 预算=8000 机身=C001 轻便」 · /reset 清空 · /exit 退出")
    prompts = iter(args.ask) if args.ask else None
    while True:
        try:
            text = next(prompts) if prompts else input("你 > ")
        except (EOFError, StopIteration):
            return
        if text.strip() == "/exit":
            return
        if text.strip() == "/reset":
            session.reset()
            continue
        try:
            turn = await session.ask(text)
            print(turn.answer)
            for hit in turn.sources:
                print(f"  [{hit['chunk_id']}] {hit['source']} · {hit['version']}")
            print(f"  {turn.elapsed_ms} ms · 工具 {turn.tools}")
        except Exception as exc:
            if prompts:
                raise SystemExit(describe_error(exc))
            print(describe_error(exc))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["mock", "deepseek"])
    parser.add_argument("--ask", action="append", help="可重复传入，实现同一会话的多轮查询")
    try:
        asyncio.run(run(parser.parse_args()))
    except KeyboardInterrupt:
        pass
