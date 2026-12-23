"""Streamlit entry point. Each browser session owns one conversation."""
import asyncio

import streamlit as st

from shoppilot.chat import Session, Settings, describe_error


st.set_page_config(page_title="ShopPilot · 摄影器材导购", page_icon="📷")
st.title("ShopPilot")
st.caption("电商导购 Agent · 摄影器材 · 20 款机身与 40 款镜头 · 模拟数据")
try:
    settings = Settings.load()
except ValueError as exc:
    st.error(str(exc))
    st.stop()
except ImportError as exc:
    st.error(describe_error(exc))
    st.stop()

with st.sidebar:
    st.subheader("会话")
    if settings.mode == "mock":
        st.info("离线演示 · 不调用外部 API")
    else:
        st.warning(f"DeepSeek API · {settings.model} · 消息将发送到外部服务")
    if st.button("新建会话", use_container_width=True):
        st.session_state.pop("chat", None)
    st.markdown("**试一试**\n\n1. 搜索 镜头 拍飞机 预算=8000 机身=C001 轻便\n2. 第二款太重，预算提高到 12000\n3. 比较第一款和第三款\n4. 什么是等效焦距？")

try:
    if "chat" not in st.session_state or st.session_state.chat.settings != settings:
        st.session_state.chat = Session(settings)
except Exception as exc:
    st.error(describe_error(exc))
    st.stop()
chat = st.session_state.chat


def render(turn):
    with st.chat_message("assistant"):
        st.text(turn.answer)
        st.caption(f"{turn.elapsed_ms} ms · 工具执行 {len(turn.tools)} 次")
        if turn.sources:
            with st.expander("查看选购依据"):
                for hit in turn.sources:
                    st.text(f"[{hit['chunk_id']}] {hit['title']} · {hit['source']} · {hit['version']}")
                    st.text(hit["text"])
        if turn.tools:
            with st.expander("查看工具记录"):
                for name, sku, status in turn.tools:
                    st.code(f"{name}  {sku}  {status}", language=None)


if not chat.turns:
    st.write("试试侧栏示例，或输入 L001 查看镜头详情。")
for turn in chat.turns:
    st.chat_message("user").text(turn.question)
    render(turn)

if question := st.chat_input("例如，L001 多少钱？", max_chars=2000):
    st.chat_message("user").text(question)
    try:
        with st.spinner("正在查询…"):
            response = asyncio.run(chat.ask(question))
    except Exception as exc:
        st.error(describe_error(exc))
        st.caption("若请求中断，请重新指定商品编号。")
    else:
        render(response)
