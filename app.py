"""ShopPilot web demo. Only explicit submissions run tools."""
import asyncio

import streamlit as st

from shoppilot.chat import Session, Settings, describe_error
from shoppilot.ui import BRAND, STYLE, facts, hero, render


SAMPLES = (
    ("flight_takeoff", "拍飞机，预算 8000 元", "我用索尼 A7M3，推荐拍飞机的轻便镜头，预算8000元"),
    ("hiking", "旅行用的轻便机身", "推荐旅行用的全新机身，限重400克，预算5000元"),
    ("compare_arrows", "对比两支长焦镜头", "对比 L001 L002"),
    ("photo_camera", "什么是等效焦距？", "什么是等效焦距？"),
)
DEMO = ("我想买支拍飞机的镜头", "索尼 A7M3，8000 元以内，最好轻一点。",
        "第二款太重，预算提高到 12000。", "比较刚才的第一款和第三款。",
        "只要 2000 元以内的全新原厂镜头。")


def enqueue(*questions):
    st.session_state.pending = (st.session_state.chat.settings.mode, questions)


def new_session(*questions):
    enqueue(*questions)
    st.session_state.pop("chat", None)
    st.session_state.pop("failure", None)


async def submit(session, prompts):
    for prompt in prompts:
        await session.ask(prompt)


st.set_page_config(page_title="ShopPilot · 摄影器材导购", page_icon="📷", layout="wide")
st.html(STYLE)
try:
    settings = Settings.load()
    if "chat" not in st.session_state or st.session_state.chat.settings != settings:
        st.session_state.pop("failure", None)
        st.session_state.chat = Session(settings)
except ValueError as exc:
    st.error(str(exc))
    st.stop()
except Exception as exc:
    st.error(describe_error(exc))
    st.stop()

chat = st.session_state.chat
with st.sidebar:
    st.html(BRAND)
    st.button("新建会话", key="new", type="primary", icon=":material/add:", width="stretch", on_click=new_session)
    if settings.mode == "mock":
        st.button("回放选购示例", key="replay", icon=":material/play_circle:", width="stretch",
                  help="新建离线会话，重放五轮镜头选购，不调用外部 API。",
                  on_click=new_session, args=DEMO)
    else:
        st.warning(f"在线对话 · {settings.model} · 消息会发送给 DeepSeek，可能产生费用。")
    st.divider()
    st.html('<div class="sp-title">当前选购条件</div>')
    summary = st.empty()
    st.divider()
    if settings.mode == "mock":
        st.html('<div class="sp-note"><i class="sp-dot"></i>离线演示 · 无需密钥</div>')
    st.caption("20 款机身 · 40 款镜头  \n商品、价格与库存均为模拟数据。")
    if settings.log_events:
        st.caption("已开启本地指标日志，不保存对话正文。")

# A chat_input event originated on the previous render, before settings were reloaded.
displayed_mode = st.session_state.get("displayed_mode")
st.session_state.displayed_mode = settings.mode
question = st.chat_input("说说想拍什么、手上的器材和预算…", max_chars=2000)
# Consume events before any side effect. Feedback and display reruns have no pending prompts.
mode, prompts = st.session_state.pop("pending", (None, ()))
if question and question.strip():
    mode, prompts = displayed_mode, (question,)
if prompts and (mode != settings.mode or (len(prompts) > 1 and settings.mode != "mock")):
    prompts = ()
    st.warning("运行模式已更改，刚才的消息没有发送。请确认当前模式后重新提交。")
if prompts:
    st.session_state.pop("failure", None)
    try:
        with st.spinner("正在查询选购依据和商品…"):
            asyncio.run(submit(chat, prompts))
    except Exception as exc:
        st.session_state.failure = describe_error(exc)

with summary.container():
    facts(chat.state)
if chat.log_failed:
    st.warning("指标未能写入本地文件，请检查日志目录权限。")
if "failure" in st.session_state:
    st.error(st.session_state.failure)
    if chat.last_failure:
        m = chat.last_failure
        st.caption(f"请求 {m.request_id} · {m.failure} · {m.elapsed_ms:.1f} ms · 会话已重置，未自动重试。")

if not chat.turns:
    hero()
    st.html('<div class="sp-title">从一个问题开始</div>')
    for row in range(2):
        for column, panel in enumerate(st.columns(2)):
            i = row * 2 + column
            icon, label, prompt = SAMPLES[i]
            panel.button(label, icon=f":material/{icon}:", width="stretch",
                         key=f"sample_{i}", on_click=enqueue, args=(prompt,), help=prompt)
    st.caption("也可以直接输入商品编号，例如 L001，查看规格与报价。")
else:
    for turn in chat.turns:
        render(turn, chat)
    ids = chat.state.results
    if ids and chat.turns[-1].products and "score" in chat.turns[-1].products[0]:
        actions = st.columns(2)
        if len(ids) > 1:
            actions[0].button("对比前两款", icon=":material/compare_arrows:", width="stretch",
                              on_click=enqueue, args=("比较第一款和第二款",))
        else:
            actions[0].button("查看第一款详情", width="stretch", on_click=enqueue, args=("第一款详情",))
        if chat.state.filters.get("camera_id"):
            actions[1].button("检查第一款适配", icon=":material/lens:", width="stretch",
                              on_click=enqueue, args=("第一款兼容吗",))
        else:
            actions[1].button("优先轻便", width="stretch", on_click=enqueue, args=("轻一点",))
