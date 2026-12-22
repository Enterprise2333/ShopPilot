# ShopPilot · 摄影器材导购

[完整开发计划](docs/ShopPilot_Plan.md) · Phase 2 商品服务

ShopPilot 是摄影器材导购演示项目。在线模式用 AgentScope 2.0.5 编排 DeepSeek 和五个商品工具。离线模式通过固定命令调用同一组工具，便于无密钥演示。目录中的 20 款机身和 40 款镜头均为模拟数据，价格、库存、规格和适配结果仅供测试。

## 立即运行离线版

使用 Python 3.11 或 3.12。在没有本地 `.env` 的情况下，以下命令只用标准库。

```powershell
git clone https://github.com/Enterprise2333/ShopPilot.git
cd ShopPilot
python -m shoppilot --mode mock --ask "搜索 镜头 拍飞机 预算=8000 机身=C001 轻便" --ask "对比 L001 L002" --ask "兼容 C001 L007"
python -m shoppilot --mode mock
```

C001 代表模拟索尼 A7M3。第一轮返回 L001 与 L002，价格分别为 6499 元和 7499 元。第二轮以 L001 为基准，L002 贵 1000 元、重 590 克。第三轮显示 L007 需要裁切，因此按 C001 完整画幅筛选时会排除它。

### 离线命令

每次搜索都需写全条件，以空格分隔。输入 `/reset` 清空会话，`/exit` 退出。

| 输入 | 用途 |
| --- | --- |
| `搜索 镜头 航空 机身=C001 预算=2000` | 验证无匹配时不放宽预算 |
| `搜索 机身 旅行 限重=400 成色=全新 数量=2` | 搜索轻便机身 |
| `搜索 镜头 卡口=E 品牌=Sony 成色=二手` | 按明确属性筛选 |
| `搜索 镜头 航空 机身=C001 最低=6000 目标=7500` | 设价格下限和软目标，允许超过目标 |
| `查询 L001`，接着问 `它多重` | 单款详情与指代 |
| `详情 L001 L002` | 批量查询 1–5 个不同商品，保留输入顺序 |
| `对比 L001 L002` | 对比 2–5 个同类商品 |
| `兼容 C019 L040` | 缺少卡口数据时返回未知 |

离线搜索词用于文本匹配。预算、品牌、成色等硬条件请按表格格式填写。自然语言解析由在线模式负责。

### 商品服务

- 首次查询自动创建本地 `shoppilot-demo.db`。运行 `python -m shoppilot.seed` 可重置模拟目录。种子脚本在同一事务中写入商品、属性和 800 组兼容关系，应用使用只读连接查询。
- 库存必须大于零。最低价、预算和限重均包含边界，单位为人民币元和克。指定机身后，仅保留可直装并覆盖完整画幅的镜头。不评估转接环、固件或自动对焦功能。
- 在候选集上做 BM25 检索，中文按相邻双字切分，并归一化“航展”“拍飞机”等同义词。有关键词时要求至少命中一个检索词。
- 文本相关度、目标价接近度、用途标签覆盖率和轻便偏好分别占 30%、20%、30%、20%。缺项按其余权重归一化，同分按编号升序。未提供偏好或关键词时仅按编号排序。默认返回 3 款，最多 10 款。
- 独立知识库与 Agentic RAG 在 Phase 3 实现。结构化跨轮约束在 Phase 4 实现。千问微调留到 MVP 基线评测之后。

## Windows 安装与网页

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

macOS / Linux 用 python3.11 -m venv .venv 创建环境，以上解释器路径替换为 .venv/bin/python。直接依赖已固定版本，传递依赖由 pip 解析。浏览器默认打开 http://127.0.0.1:8501 。

## DeepSeek 手工验收

1. 将 .env.example 复制为 .env，保留已有配置。仅在本地设置 DEEPSEEK_API_KEY 和 SHOPPILOT_MODE=deepseek。模型默认为 deepseek-v4-pro。系统环境变量优先于 .env，CLI --mode 优先级最高。
2. 重启网页，确认侧栏为 DeepSeek API。请求将发送给 DeepSeek，可能产生费用。不要输入敏感数据。API 失败不会改用 mock，失败轮次会重置会话，防止残缺工具记录污染后续请求。
3. 以下命令在同一会话发起两轮真实请求。核对第一轮工具记录含 L001、OK，第二轮回答为 1135 克。用 L999 验证查无结果。这里只把用户可见回答和工具摘要放入 UI，不展示内部思维。

```powershell
.\.venv\Scripts\python.exe -m shoppilot --mode deepseek --ask "查询 L001 价格" --ask "它有多重？"
```

在线模式还可输入“我的索尼 A7M3 想配一支拍飞机的镜头，预算 8000 元以内，优先轻便”。核对工具记录是否包含 `search_products`，并用上面的离线结果校验价格与编号。真实模型的工具选择需单独评测。

## 测试边界

- python -m unittest discover -s tests -v 会运行离线测试。缺少框架时集成测试显示 skipped。
- 安装全部依赖后，同一命令还会运行真实 AgentScope + httpx.MockTransport 的工具往返测试，以及 Streamlit AppTest 的重跑与重置测试。均不需要密钥。
- GitHub Actions 在 push、PR 或手工触发时安装依赖并检查 SDK 导入。请检查运行结果后再认定框架集成通过。真实 API 不在 CI 中调用。
- 参考 [AgentScope v2.0.5](https://github.com/agentscope-ai/agentscope/tree/v2.0.5) 和 [DeepSeek API](https://api-docs.deepseek.com/)。
