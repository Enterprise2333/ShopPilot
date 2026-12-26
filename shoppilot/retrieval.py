"""Per-session retrieval policy shared by the demo and AgentScope."""
import asyncio
import re
import unicodedata

from .knowledge import KnowledgeBase
from .metrics import measure

BUDGET = re.compile(r"(?:我|只|把|将|的|预算|价格|上限|提高|增加|降低|调整|改|升|降|加|减|到|为|至|了|再|一点|[0-9.,元块万千￥¥=，。！？\s])+")
NO_EVIDENCE = "没有找到足够的选购资料。请补充拍摄场景或你想了解的具体参数。"


class Retrieval:
    def __init__(self, mode, events, kb=None):
        self.mode = mode
        self.events = events
        self.kb = kb if kb is not None else KnowledgeBase()
        self.begin("")

    def begin(self, question):
        self.seen = set()
        self.sources = {}
        self.last_error = None
        self.budget_only = bool("预算" in question and BUDGET.fullmatch(question))

    async def consult(self, question, answer=""):
        """Ground explicit guide questions even when the model skipped its tool."""
        if self.mode == "disabled":
            return "选购指南已关闭，仍可查询商品。"
        if self.mode == "agentic" and not self.seen:
            parts = question.split(maxsplit=1)
            query = parts[1] if len(parts) == 2 and parts[0] == "知识" else question
            await self.search_knowledge(query[:300])
            # The model did not see these passages, even if it guessed a valid ID.
            answer = ""
        if not self.sources:
            if self.last_error == "KB_UNAVAILABLE":
                return "选购指南暂时不可用，仍可查询商品。"
            return NO_EVIDENCE
        citations = set(re.findall(r"\[([^\[\]\n]+)\]", answer))
        if citations and citations.issubset(self.sources):
            return answer
        best = next(iter(self.sources.values()))
        return f"《{best['title']}》[{best['chunk_id']}]\n{best['text']}"

    def check_answer(self, answer):
        # Model text is not a source of truth for provenance.
        cited = set(re.findall(r"\[([a-zA-Z0-9_-]+-[0-9]+)\]", answer))
        if not cited.issubset(self.sources):
            return "这次回答的引用无法核实。请重新提问，或查阅本轮检索到的指南。"
        if self.mode == "agentic" and self.seen and not self.sources:
            if not any(name != "search_knowledge" for name, _, _ in self.events):
                return NO_EVIDENCE
        return answer

    async def search_knowledge(self, query: str) -> dict:
        """按需查摄影选购指南。无证据时先追问，勿重复检索或据此推断商品事实。

        Args:
            query: 一个具体的知识问题，最多 300 字。
        """
        def fail(code):
            self.events.append(("search_knowledge", "-", code))
            self.last_error = code
            return {"error": code, "passages": []}

        if self.mode == "disabled":
            return fail("DISABLED")
        if self.mode == "agentic" and self.budget_only:
            return fail("SKIP_BUDGET")
        if not isinstance(query, str) or not query.strip() or len(query) > 300:
            return fail("INVALID_QUERY")
        key = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", query).casefold())
        if not key:
            return fail("INVALID_QUERY")
        if key in self.seen:
            return fail("DUPLICATE_QUERY")
        if len(self.seen) >= (1 if self.mode == "static" else 3):
            return fail("SEARCH_LIMIT")
        self.seen.add(key)
        try:
            with measure("retrieval"):
                hits = await asyncio.to_thread(self.kb.search, query.strip())
        except (OSError, ImportError, ValueError, RuntimeError):
            return fail("KB_UNAVAILABLE")
        if not hits:
            return fail("NO_EVIDENCE")
        ids = [hit["chunk_id"] for hit in hits]
        self.sources.update(zip(ids, hits))
        self.events.append(("search_knowledge", ",".join(ids), "OK"))
        return {"passages": hits, "backend": self.kb.backend}
