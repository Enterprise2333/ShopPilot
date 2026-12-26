import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from uuid import uuid4
from copy import deepcopy

from .catalog import TOOLS
from .metrics import Metrics, Recorder, failure_kind, measure, write_event
from .offline import Offline, render_result
from .guard import ProductGuard, TARGET
from .shopping import Clarify, Decision, ShoppingState, decide
from .retrieval import Retrieval


@dataclass(frozen=True)
class Settings:
    mode: str = "mock"
    model: str = "deepseek-v4-pro"
    url: str = "https://api.deepseek.com"
    key: str = field(default="", repr=False)
    timeout: int = 60
    rag: str = "agentic"
    log_events: bool = False
    temperature: float | None = None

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
                   log_events=env.get("SHOPPILOT_LOG_EVENTS") == "1",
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
    intents: tuple = ()
    state: ShoppingState = ShoppingState()
    products: tuple = ()
    metrics: Metrics | None = None


class Session:
    def __init__(self, settings, *, http_client=None):
        self.settings = settings
        self.http_client = http_client
        self.turns = []
        self.busy = False
        self.reset()

    def _trace(self, tool):
        # A cancelled SDK task must never append to a replacement session.
        guard, calls = self.guard, self.calls

        @wraps(tool)
        def traced(*args, **kwargs):
            with measure("catalog"):
                result = guard.execute(tool, args, kwargs)
            ids = [p["product_id"] for p in result.get("items", [])]
            ids.extend(result[k] for k in ("product_id", "camera_id", "lens_id") if k in result)
            status = result.get("error") or result.get("status") or (
                "EMPTY" if result.get("total") == 0 else "OK")
            calls.append((tool.__name__, ",".join(ids) or "-", status))
            return result
        return traced

    def rate(self, request_id, vote):
        if not any(turn.metrics.request_id == request_id for turn in self.turns):
            raise ValueError("反馈不属于当前会话。")
        if vote is not None and (type(vote) is not int or vote not in (0, 1)):
            raise ValueError("反馈应为赞或踩。")
        if self.feedback.get(request_id) == vote:
            return
        self.feedback[request_id] = vote
        if self.settings.log_events:
            self.log_failed |= not write_event({"event": "feedback", "session": self.session_id,
                                                "request_id": request_id, "vote": vote})

    def reset(self):
        self.session_id = uuid4().hex
        self.feedback = {}
        self.last_failure = None
        self.log_failed = False
        self.turns.clear()
        self.calls = []
        self.retrieval = Retrieval(self.settings.rag, self.calls)
        self.state = ShoppingState()
        self.focus = None
        self.guard = ProductGuard()
        self.tools = {tool.__name__: self._trace(tool) for tool in TOOLS}
        if self.settings.mode == "mock":
            self.backend = Offline(self.tools, self.retrieval, self.guard)
        else:
            from .sdk import LiveAgent
            self.backend = LiveAgent(self.settings, dict(self.tools), self.retrieval,
                                     http_client=self.http_client)

    async def _reply(self, text):
        self.retrieval.begin(text)
        self.display_result = None
        try:
            plan = decide(text, self.state)
        except Clarify as exc:
            plan = Decision(self.state, message=str(exc))
        self.guard.begin(plan)
        if self.settings.rag == "static":
            await self.retrieval.search_knowledge(text[:300])
        if plan.message:
            self.focus = None
            if isinstance(self.backend, Offline):
                self.backend.last = None
            return plan.message
        if self.settings.mode == "mock":
            scene = plan.state.filters.get("query")
            if (plan.action == "search" and "recommend" in plan.intents
                    and scene and self.settings.rag == "agentic"
                    and (not self.state.results or scene != self.state.filters.get("query"))):
                await self.retrieval.search_knowledge(scene + "摄影选购镜头")
            return await self.backend.reply(text)
        context = {"filters": plan.state.filters, "ids": plan.ids,
                   "required_tool": TARGET.get(plan.action), "version": plan.state.version}
        answer = await self.backend.reply(text + "\n已确认的选购条件 " +
                                          json.dumps(context, ensure_ascii=False))
        if plan.action == "consult":
            self.focus = None
            return await self.retrieval.consult(text, answer)
        # Model output cannot override the displayed order, prices, or fit.
        result = self.guard.result
        if result is None and plan.action in TARGET:
            result = self.guard.run_planned(self.tools)
        if result is not None:
            items = result.get("items", [result])
            self.focus = items[0] if len(items) == 1 and "product_id" in items[0] else None
            return render_result(result, plan)
        if self.focus and re.search("它|价格|重量|多重|多少钱", text):
            self.display_result = self.focus
            return render_result(self.focus, plan)
        self.focus = None
        if re.search(r"[CLcl][0-9]{3}|[0-9]\s*(?:元|块)|[¥￥]|可直装|不兼容", answer):
            return "没有可核实的商品查询结果，请提供具体商品编号。"
        return answer

    def _outcome(self):
        if self.guard.plan.message:
            return "out_of_scope" if "out_of_scope" in self.guard.plan.intents else "clarify"
        if self.guard.plan.action == "consult" and not self.retrieval.sources:
            return "no_evidence"
        result = self.guard.result or {}
        if result.get("total") == 0:
            return "empty"
        if "error" in result:
            return "tool_error"
        if not result and self.guard.plan.action in TARGET:
            return "clarify"
        # An optional static lookup with no matches does not invalidate catalog facts.
        if self.retrieval.last_error == "KB_UNAVAILABLE" and not self.retrieval.sources:
            return "partial" if result else "no_evidence"
        return "ok"

    def _save(self, metrics):
        if self.settings.log_events:
            self.log_failed |= not Recorder.save(metrics, self.session_id, self.settings.rag,
                                                  self.calls, self.retrieval.sources)

    async def ask(self, text):
        text = text.strip()
        if not text or len(text) > 2000:
            raise ValueError("请输入 1–2000 个字符。")
        if self.busy:
            raise RuntimeError("上轮请求尚未完成。")
        self.busy = True
        self.calls.clear()
        self.last_failure = None
        recorder = Recorder(self.settings.model if self.settings.mode == "deepseek" else "mock")
        try:
            with recorder.active():
                answer = await asyncio.wait_for(self._reply(text), self.settings.timeout)
            self.state = self.guard.finish(self.state)
            result = self.guard.result or self.display_result or {}
            products = result.get("items", [result] if "product_id" in result else [])
            metrics = recorder.finish(self._outcome())
            turn = Turn(text, answer, tuple(self.calls), round(metrics.elapsed_ms),
                        tuple(self.retrieval.sources.values()), self.guard.plan.intents, self.state,
                        tuple(deepcopy(products)), metrics)
            self.turns.append(turn)
            self._save(metrics)
            return turn
        except (Exception, asyncio.CancelledError) as exc:
            metrics = recorder.finish("failed", failure_kind(exc))
            self._save(metrics)
            failed = self.log_failed
            # Only retain safe diagnostics across a backend reset.
            self.reset()
            self.last_failure = metrics
            self.log_failed = failed
            raise
        finally:
            self.busy = False


def describe_error(exc):
    if isinstance(exc, ImportError):
        return "缺少依赖，请执行 python -m pip install -r requirements.txt"
    reason = failure_kind(exc)
    if reason == "timeout":
        return "请求超时，会话已重置。"
    if reason == "provider_error":
        return "模型服务暂时不可用，请稍后重试。"
    if reason == "auth":
        return "模型服务认证失败，请检查本地 API 密钥。"
    if reason == "rate_limit":
        return "模型服务请求过于频繁，请稍后重试。"
    return f"请求失败（{type(exc).__name__}），请检查网络、模型名及本地配置。"
