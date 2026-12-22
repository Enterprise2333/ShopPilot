"""AgentScope 2.0.5 integration. Import only for SDK or live runs."""
from agentscope.agent import Agent, ReActConfig
from agentscope.credential import DeepSeekCredential
from agentscope.message import UserMsg
from agentscope.model import DeepSeekChatModel
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool, Toolkit

from .catalog import TOOLS

READ_ONLY = frozenset(tool.__name__ for tool in TOOLS)


class CatalogTool(FunctionTool):
    async def check_permissions(self, *args, **kwargs):
        # No shell, filesystem, or arbitrary functions in this toolkit.
        if self.name in READ_ONLY and self.is_read_only:
            return PermissionDecision(PermissionBehavior.ALLOW, "Read demo product")
        return PermissionDecision(PermissionBehavior.DENY, "Unknown tool")


class LiveAgent:
    def __init__(self, settings, tools, *, http_client=None):
        options = {"max_retries": 0, "timeout": settings.timeout}
        if http_client is not None:
            options["http_client"] = http_client
        model = DeepSeekChatModel(
            credential=DeepSeekCredential(api_key=settings.key, base_url=settings.url),
            model=settings.model,
            parameters=DeepSeekChatModel.Parameters(thinking_enable=True),
            stream=False,
            max_retries=0,
            client_kwargs=options,
        )
        self.agent = Agent(
            name="ShopPilot",
            model=model,
            system_prompt=(
                "你是中文摄影器材导购。商品和报价均为模拟数据，需明确标注。"
                "单款用 get_product_detail，多款用 get_product_details，差值用 compare_products。"
                "推荐用 search_products，query 只含用途或关键词，条件用独立参数。"
                "若返回 USE_STRUCTURED_FILTERS，保留所有条件并改用独立参数，不明确时先追问。"
                "选镜头需确认机身和预算，缺信息先追问。演示索尼 A7M3 为 C001。"
                "以内用 max_price，左右用 target_price，轻便用 prefer_light。"
                "适配用 check_compatibility，只有 compatible 表示直装且完整覆盖，"
                "crop_required 需裁切，unknown 不可断言适配。"
                "只引用工具返回的商品编号、价格、库存和参数。无结果请澄清，不擅自放宽条件。"
                "根据上文解析指代，含糊时追问。只输出简明答复。"
            ),
            toolkit=Toolkit(tools=[CatalogTool(tool, is_read_only=True) for tool in tools.values()]),
            react_config=ReActConfig(max_iters=5),
        )

    async def reply(self, message):
        result = await self.agent.reply(UserMsg("shopper", message))
        text = result.get_text_content()
        if not text or not text.strip():
            raise RuntimeError("Empty model response")
        return text.strip()
