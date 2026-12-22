# ShopPilot · 电商导购 Agent

ShopPilot 帮你从一批商品中挑出符合需求的选项，再比较它们的价格、重量和适配情况。你可以用自然语言描述想买什么、预算多少、最看重什么，也可以直接输入商品编号查询。

项目以摄影器材为例，提供 20 款机身和 40 款镜头供体验。商品参数、价格、库存和兼容性均为模拟数据，仅供演示，不支持下单或支付。

## 一次选购体验

> 我用索尼 A7M3 拍飞机，想买一支 8000 元以内的镜头。经常背着走，越轻越好。

ShopPilot 会在有库存的商品里，筛选出预算内、能直接安装且覆盖完整画幅的镜头，再根据拍摄用途和便携偏好排序。

| 模拟商品 | 价格 | 重量 | 选购取舍 |
| --- | ---: | ---: | --- |
| L001 · 100–400 mm | 6,499 元 | 1,135 克 | 更轻，价格更低 |
| L002 · 150–500 mm | 7,499 元 | 1,725 克 | 最长焦距多 100 mm，但多背 590 克 |

如果你最在意便携，L001 能省下 1,000 元，也能减轻背包重量。如果你想拍得更远，可以再问“L002 和我的机身兼容吗？”或“还有更轻的选择吗？”

你也可以换个场景，试试“旅行用的全新机身，重量不超过 400 克，有哪些选择？”没有符合条件的商品时，ShopPilot 会提示你调整条件。

## 快速体验

准备 Python 3.11 或 3.12。默认离线模式无需 API 密钥，在全新目录中可以直接运行。

```shell
git clone https://github.com/Enterprise2333/ShopPilot.git
cd ShopPilot
python -m shoppilot --mode mock
```

离线模式使用固定命令。逐行输入以下内容，复现上面的选购过程。这里的 `C001` 代表模拟索尼 A7M3。

```text
搜索 镜头 拍飞机 预算=8000 机身=C001 轻便
对比 L001 L002
兼容 C001 L002
```

每次离线搜索都要写全筛选条件。输入 `/reset` 清空会话，输入 `/exit` 退出。

## 查选购指南

不确定参数意味着什么时，可以直接问 `什么是等效焦距？`，也可以输入 `知识 拍飞机怎么选镜头`。回答会附上本地指南的出处。网页中可展开“查看选购依据”阅读原文。

默认安装即可按关键词查找。如果希望用不同说法找到相关指南，激活下方的虚拟环境后，可选装中文语义搜索。首次准备模型需要联网，之后可以在本地检索。

```shell
python -m pip install -r requirements-bge.txt
python -m shoppilot.knowledge --prepare-bge
```

## 网页与自然语言对话

在项目目录中创建并激活虚拟环境。

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux**

```sh
python3 -m venv .venv
source .venv/bin/activate
```

安装依赖并启动网页。

```shell
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1
```

打开 [本地导购页面](http://127.0.0.1:8501)，默认可以使用上面的离线命令。

要用自然语言选购，请将 [环境变量示例](.env.example) 复制为本地 `.env`，将 `SHOPPILOT_MODE` 设为 `deepseek`，填入自己的 `DEEPSEEK_API_KEY`，再重启网页。在线模式会把对话发送给 DeepSeek，可能产生费用。请勿分享密钥或输入敏感信息。

## 许可证

[MIT](LICENSE)
