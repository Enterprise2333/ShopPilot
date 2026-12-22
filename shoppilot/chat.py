import asyncio
import os
import re
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from time import perf_counter

from .catalog import get_product_detail


@dataclass(frozen=True)
class Settings:
    mode: str = "mock"
    model: str = "deepseek-v4-pro"
    url: str = "https://api.deepseek.com"
    key: str = field(default="", repr=False)
    timeout: int = 60

    def __post_init__(self):
        if self.mode not in ("mock", "deepseek"):
            raise ValueError("SHOPPILOT_MODE 仅支持 mock 或 deepseek")
        if self.mode == "deepseek" and not self.key.strip():
            raise ValueError("DeepSeek 模式需要 DEEPSEEK_API_KEY，请在本地 .env 设置。")
        if not self.model.strip() or not 1 <= self.timeout <= 180:
            raise ValueError("模型名不能为空，超时范围为 1–180 秒。")
        if self.url.rstrip("/") not in ("https://api.deepseek.com", "https://api.deepseek.com/v1"):
            raise ValueError("仅允许 DeepSeek 官方 HTTPS 地址。")

    @classmethod
    def load(cls, mode=None):
        path = Path(__file__).resolve().parents[1] / ".env"
        values = {}
        if path.exists():
            from dotenv import dotenv_values
            values = dotenv_values(path)
        env = {**values, **os.environ}
        try:
            timeout = int(env.get("SHOPPILOT_TIMEOUT", "60"))
        except (ValueError, TypeError):
            raise ValueError("SHOPPILOT_TIMEOUT 应为整数。") from None
        return cls(mode=mode or env.get("SHOPPILOT_MODE", "mock"),
                   model=env.get("DEEPSEEK_MODEL", cls.model),
                   url=env.get("DEEPSEEK_BASE_URL", cls.url),
                   key=env.get("DEEPSEEK_API_KEY") or "", timeout=timeout)


class Offline:
    """Small deterministic fixture for offline UI checks, never an LLM score."""
    def __init__(self, lookup):
        self.lookup = lookup
        self.last = None

    async def reply(self, message):
        codes = re.findall(r"[Ll][0-9]+", message)
        if len(codes) > 1:
            self.last = None
            return "请一次选择一个商品编号。"
        if codes:
            self.last = None
            code = codes[0].upper()
        elif self.last and any(x in message for x in ("它", "重量", "价格", "多重", "多少钱")):
            code = self.last
        else:
            return "请输入模拟商品编号 L001 或 L002，再试着问“它有多重？”"
        item = self.lookup(code)
        if "error" in item:
            return "未找到这个模拟商品，请核对编号。"
        self.last = code
        return (f"{code} · {item['name']}（模拟）｜"
                f"{item['price_cny']} 元 · {item['weight_g']} 克")


@dataclass(frozen=True)
class Turn:
    question: str
    answer: str
    tools: tuple
    elapsed_ms: int


class Session:
    def __init__(self, settings, *, http_client=None):
        self.settings = settings
        self.http_client = http_client
        self.turns = []
        self.calls = []
        self.busy = False
        self.reset()

    def reset(self):
        self.turns.clear()
        self.calls.clear()

        @wraps(get_product_detail)
        def lookup(product_id: str) -> dict:
            result = get_product_detail(product_id)
            self.calls.append(("get_product_detail", result.get("product_id", "-"),
                               result.get("error", "OK")))
            return result

        if self.settings.mode == "mock":
            self.backend = Offline(lookup)
        else:
            from .sdk import LiveAgent
            self.backend = LiveAgent(self.settings, lookup, http_client=self.http_client)

    async def ask(self, text):
        text = text.strip()
        if not text or len(text) > 2000:
            raise ValueError("请输入 1–2000 个字符。")
        if self.busy:
            raise RuntimeError("上轮请求尚未完成。")
        self.busy = True
        self.calls.clear()
        start = perf_counter()
        try:
            answer = await asyncio.wait_for(self.backend.reply(text), self.settings.timeout)
            turn = Turn(text, answer, tuple(self.calls), round((perf_counter() - start) * 1000))
            self.turns.append(turn)
            return turn
        except (Exception, asyncio.CancelledError):
            # The SDK may have appended partial tool messages. Drop them on failure.
            self.reset()
            raise
        finally:
            self.busy = False


def describe_error(exc):
    if isinstance(exc, ImportError):
        return "缺少依赖，请执行 python -m pip install -r requirements.txt"
    if isinstance(exc, TimeoutError):
        return "请求超时，会话已重置。"
    return f"请求失败（{type(exc).__name__}），请检查网络、模型名及本地配置。"
