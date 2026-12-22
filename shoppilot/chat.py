import asyncio
import os
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from time import perf_counter

from .catalog import TOOLS
from .offline import Offline
from .retrieval import Retrieval


@dataclass(frozen=True)
class Settings:
    mode: str = "mock"
    model: str = "deepseek-v4-pro"
    url: str = "https://api.deepseek.com"
    key: str = field(default="", repr=False)
    timeout: int = 60
    rag: str = "agentic"

    def __post_init__(self):
        if self.rag not in ("disabled", "static", "agentic"):
            raise ValueError("SHOPPILOT_RAG 仅支持 disabled、static 或 agentic")
        if self.mode not in ("mock", "deepseek"):
            raise ValueError("SHOPPILOT_MODE 仅支持 mock 或 deepseek")
        if self.mode == "deepseek" and (not self.key or not self.key.strip()):
            raise ValueError("DeepSeek 模式需要 DEEPSEEK_API_KEY，请在本地 .env 设置。")
        if not self.model or not self.model.strip() or not 1 <= self.timeout <= 180:
            raise ValueError("模型名不能为空，超时范围为 1–180 秒。")
        if not self.url or self.url.rstrip("/") not in ("https://api.deepseek.com", "https://api.deepseek.com/v1"):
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
                   rag=env.get("SHOPPILOT_RAG", "agentic"),
                   model=env.get("DEEPSEEK_MODEL", cls.model),
                   url=env.get("DEEPSEEK_BASE_URL", cls.url),
                   key=env.get("DEEPSEEK_API_KEY") or "", timeout=timeout)


@dataclass(frozen=True)
class Turn:
    question: str
    answer: str
    tools: tuple
    elapsed_ms: int
    sources: tuple = ()


class Session:
    def __init__(self, settings, *, http_client=None):
        self.settings = settings
        self.http_client = http_client
        self.turns = []
        self.calls = []
        self.busy = False
        self.reset()

    def _trace(self, tool):
        @wraps(tool)
        def traced(*args, **kwargs):
            result = tool(*args, **kwargs)
            ids = [p["product_id"] for p in result.get("items", [])]
            ids.extend(result[k] for k in ("product_id", "camera_id", "lens_id") if k in result)
            status = result.get("error") or result.get("status") or (
                "EMPTY" if result.get("total") == 0 else "OK")
            self.calls.append((tool.__name__, ",".join(ids) or "-", status))
            return result
        return traced

    def reset(self):
        self.turns.clear()
        self.calls.clear()
        self.retrieval = Retrieval(self.settings.rag, self.calls)
        tools = {tool.__name__: self._trace(tool) for tool in TOOLS}
        if self.settings.mode == "mock":
            self.backend = Offline(tools, self.retrieval)
        else:
            from .sdk import LiveAgent
            self.backend = LiveAgent(self.settings, tools, self.retrieval, http_client=self.http_client)

    async def _reply(self, text):
        self.retrieval.begin(text)
        if self.settings.rag == "static":
            await self.retrieval.search_knowledge(text[:300])
        return await self.backend.reply(text)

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
            answer = await asyncio.wait_for(self._reply(text), self.settings.timeout)
            turn = Turn(text, answer, tuple(self.calls), round((perf_counter() - start) * 1000),
                        tuple(self.retrieval.sources.values()))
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
