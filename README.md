# ShopPilot · 摄影器材导购

[完整开发计划](docs/ShopPilot_Plan.md) · Phase 1 基础应用

当前可查询两个虚构镜头 L001 和 L002，支持多轮指代、重置、只读工具记录和超时控制。离线模式是确定性的规则示例。在线模式通过 AgentScope 2.0.5 的 Agent、DeepSeekChatModel 和 FunctionTool 调用 DeepSeek API。商品服务、独立 RAG、购物状态及千问微调均在后续阶段。

## 立即运行离线版

解压后进入含本文件的 ShopPilot 目录，使用 Python 3.11 或 3.12。未创建 .env 时，离线 CLI 只用标准库。

```powershell
python -m shoppilot --mode mock --ask "查询 L001" --ask "它多重" --ask "换成 L002"
python -m shoppilot --mode mock
```

预期 L001 价格 6499 元、重量 1135 克，L002 重量 1725 克。输入 /reset 后再问“它有多重？”应先要求指定商品。输入 /exit 结束。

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

## 测试边界

- python -m unittest discover -s tests -v 会运行离线测试。缺少框架时集成测试显示 skipped。
- 安装全部依赖后，同一命令还会运行真实 AgentScope + httpx.MockTransport 的工具往返测试，以及 Streamlit AppTest 的重跑与重置测试。均不需要密钥。
- GitHub Actions 在 push、PR 或手工触发时安装依赖并检查 SDK 导入。请检查运行结果后再认定框架集成通过。真实 API 不在 CI 中调用。
- 参考 [AgentScope v2.0.5](https://github.com/agentscope-ai/agentscope/tree/v2.0.5) 和 [DeepSeek API](https://api-docs.deepseek.com/)。

## 从交付压缩包恢复 Git 历史

压缩包包含源码快照和同级的 ShopPilot.bundle。若已有 Git 仓库，无需此步骤。若需发布，从解压根目录执行以下命令，避免在源码快照内重新 git init。

```powershell
git clone -b main ./ShopPilot.bundle ShopPilot-git
cd ShopPilot-git
git remote remove origin
git log --oneline
```

在已安装 GitHub CLI 且登录 Enterprise2333 的环境中，如远端尚不存在，可执行以下命令新建私有库并推送。若远端已有提交，先核对和合并历史，不要强制推送。

```powershell
gh auth status
gh repo create Enterprise2333/ShopPilot --private --source=. --remote=origin --push
```
