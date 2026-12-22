"""AgentScope 2.0.5 integration. Import only for SDK or live runs."""
from agentscope.agent import Agent, ReActConfig
from agentscope.credential import DeepSeekCredential
from agentscope.message import UserMsg
from agentscope.model import DeepSeekChatModel
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool, Toolkit


class CatalogTool(FunctionTool):
    async def check_permissions(self, *args, **kwargs):
        # No shell, filesystem, or arbitrary functions in this toolkit.
        if self.name == "get_product_detail" and self.is_read_only:
            return PermissionDecision(PermissionBehavior.ALLOW, "Read demo product")
        return PermissionDecision(PermissionBehavior.DENY, "Unknown tool")


class LiveAgent:
    def __init__(self, settings, lookup, *, http_client=None):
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
            system_prompt=(
                "你是中文摄影器材导购。当前仅演示模拟商品 L001、L002 的详情查询。"
                "处理价格、重量或详情请求必须调用 get_product_detail，只能引用工具结果。"
                "根据上文解析‘它’，不确定编号时先追问。查无结果时明确说明，不得虚构。"
                "所有报价均为模拟数据。只输出简明答复，不展示内部推理。"
            ),
            toolkit=Toolkit(tools=[CatalogTool(lookup, is_read_only=True)]),
            react_config=ReActConfig(max_iters=5),
        )

    async def reply(self, message):
        result = await self.agent.reply(UserMsg("shopper", message))
        text = result.get_text_content()
        if not text or not text.strip():
            raise RuntimeError("Empty model response")
        return text.strip()
