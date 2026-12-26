"""Render snapshots only. No catalog calls or model requests during reruns."""
from base64 import b64encode
from html import escape
from pathlib import Path

import streamlit as st


STYLE = """
<style>
.stMainBlockContainer{max-width:1060px;padding:3.2rem 3.5rem 6rem}
[data-testid="stHeader"]{background:transparent}
[data-testid="stSidebar"]{border-right:1px solid #e3ebe7}
[data-testid="stSidebarUserContent"]{padding-top:1.2rem}
[data-testid="stChatMessage"]{border-radius:18px;padding:1.1rem}
[data-testid="stChatInput"]{border:1px solid #cdded8;border-radius:18px;padding:6px}
.sp-brand{display:flex;align-items:center;gap:10px;font:750 25px/1.2 system-ui;letter-spacing:-1.1px;margin:0 0 12px}
.sp-brand b{background:#106755;color:white;border-radius:11px;width:36px;height:36px;display:grid;place-content:center}
.sp-hero{position:relative;overflow:hidden;border-radius:22px;background:#e7f2ea;margin:4px 0 12px}
.sp-hero img{display:block;width:100%}
.sp-hero div{position:absolute;top:50%;transform:translateY(-50%);left:5%;width:56%}
.sp-hero label{font:700 11px/1.6 system-ui;letter-spacing:2px;color:#28725e}
.sp-hero strong{display:block;font-size:clamp(22px,2.5vw,36px);letter-spacing:-.8px;line-height:1.45;color:#123e34;margin:8px 0}
.sp-hero small{font-size:14px;line-height:1.7;color:#375c50}
.sp-note{font-size:13px;color:#526e66;line-height:1.75}
.sp-title{font-weight:700;font-size:18px;letter-spacing:.2px}
.sp-dot{display:inline-block;width:8px;height:8px;margin-right:7px;border-radius:50%;background:#218568}
.sp-facts{display:grid;gap:11px;font-size:14px;margin:4px 0 12px}
.sp-facts div{display:flex;gap:14px;justify-content:space-between}
.sp-facts span{color:#577069;flex-shrink:0}
.sp-facts b{text-align:right;overflow-wrap:anywhere;font-weight:600}
.sp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,208px),1fr));gap:12px}
.sp-item{padding:17px;border:1px solid #d8e5df;border-radius:16px;background:#fff}
.sp-row{display:flex;align-items:center;gap:8px;justify-content:space-between}
.sp-id{font:600 12px ui-monospace,monospace;letter-spacing:.5px;color:#45645a}
.sp-pill{background:#e7f5ed;color:#15644d;padding:4px 9px;border-radius:8px;font-size:12px}
.sp-item strong{display:block;font-size:18px;margin:14px 0 1px;overflow-wrap:anywhere}
.sp-price{margin:14px 0 10px;font-size:23px;letter-spacing:-.6px;font-weight:700;color:#106755}
.sp-item footer{border-top:1px solid #e5ece8;margin-top:12px;padding-top:9px;font-size:13px;color:#426156}
.sp-scroll{overflow-x:auto;border:1px solid #d7e3de;border-radius:14px}
.sp-scroll table{margin:0;border-collapse:collapse;width:100%;white-space:nowrap;font-size:14px}
.sp-scroll td,.sp-scroll th{padding:11px 15px;border:0;border-bottom:1px solid #e3ebe7;text-align:left}
.sp-scroll th{color:#165a4a;background:#eef6f1}
.sp-scroll tr:last-child td{border:0}
.sp-scroll td:first-child{color:#58706a}
div[class*="st-key-sample_"] button{min-height:84px;justify-content:flex-start;text-align:left;padding:18px;border-color:#d9e5df;border-radius:16px;gap:14px}
div[class*="st-key-sample_"] button:hover{background:#f3f9f6;border-color:#67a48d}
div[class*="st-key-sample_"] [data-testid="stIconMaterial"]{color:#116756;font-size:25px}
@media(max-width:1050px){.stMainBlockContainer{padding:3.4rem 1.5rem 6rem}.sp-hero small{font-size:12px}.sp-hero strong{margin:4px 0}}
@media(max-width:720px){.sp-hero img{height:156px;object-fit:cover;object-position:68% 50%;opacity:.74}.sp-hero div{width:64%}.sp-hero small{display:none}.sp-hero strong{font-size:21px;max-width:7em}.sp-hero label{font-size:9px;letter-spacing:1px}.sp-hero{background:#e7f2ea}.stMainBlockContainer{padding:3.4rem 1rem 5rem}div[class*="st-key-sample_"] button{min-height:54px;padding:12px}}
</style>
"""

_APERTURE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="26" height="26"
fill="none" stroke="white" stroke-width="2"><circle cx="16" cy="16" r="13"/>""" + "".join(
    f'<path transform="rotate({i*60} 16 16)" d="M16 3l7 13"/>' for i in range(6)) + "</svg>"
BRAND = ('<div class="sp-brand"><b><img alt="" width="26" height="26" src="data:image/svg+xml;base64,'
         + b64encode(_APERTURE.encode()).decode() + '"></b>ShopPilot</div>')


def hero():
    picture = b64encode(Path(__file__).with_name("landscape.svg").read_bytes()).decode()
    st.html(f"""<div class="sp-hero"><img alt="" src="data:image/svg+xml;base64,{picture}">
    <div><label>SHOPPILOT &nbsp; / &nbsp; 摄影器材导购</label><strong>这次，<span style="display:inline-block">想拍点什么？</span></strong>
    <small>告诉我拍摄场景、器材和预算，一起挑选合适的装备。</small></div></div>""")


def facts(state):
    opts = state.filters
    rows = []
    names = {"category": "品类", "camera_id": "搭配机身", "query": "用途", "brand": "品牌",
             "mount": "卡口", "sensor": "画幅", "condition": "成色", "max_price": "预算上限", "min_price": "最低价格",
             "target_price": "目标价格", "max_weight_g": "限重", "original": "原厂",
             "prefer_light": "轻便优先", "unlimited": "不限预算", "limit": "展示数量"}
    for key, label in names.items():
        if key not in opts or opts[key] == "":
            continue
        val = opts[key]
        if type(val) is bool:
            val = "是" if val else "否"
        elif key.endswith("_price"):
            val = f"¥{val:,}"
        elif key == "max_weight_g":
            val = f"{val:,} 克"
        else:
            val = {"lens": "镜头", "camera": "机身", "new": "全新", "used": "二手"}.get(val, val)
        if state.origins[key] == "inferred":
            val = f"{val}（推断）"
        rows.append(f"<div><span>{label}</span><b>{escape(str(val))}</b></div>")
    if rows:
        st.html('<div class="sp-facts">' + "".join(rows) + '</div>')
    else:
        st.caption("开始选购后，这里会显示你的预算、机身和偏好。")


def name(p):
    return p["name"].removeprefix("Demo ")


def cards(items):
    panels = []
    for i, p in enumerate(items, 1):
        state = "全新" if p["condition"] == "new" else "二手"
        stock = f"库存 {p['stock']}" if p["stock"] else "暂时缺货"
        panels.append(f"""<article class="sp-item">
        <div class="sp-row"><span class="sp-id">{i:02} &nbsp;·&nbsp; {escape(p['product_id'])}</span>
        <span class="sp-pill">{state} · {stock}</span></div>
        <strong>{escape(name(p))}</strong>
        <div class="sp-note">{escape(p['brand'])} · {escape(p['mount'] or '未知')} 卡口 · {escape(p['format'])}</div>
        <div class="sp-row"><div class="sp-price">¥{p['price_cny']:,}</div><b>{p['weight_g']} 克</b></div>
        <footer>{escape(p['tags'].replace(' ', ' · '))}</footer></article>""")
    st.html('<div class="sp-grid">' + "".join(panels) + '</div>')


def comparison(items):
    rows = [("型号", name), ("价格", lambda p: f"¥{p['price_cny']:,}"),
            ("差价", lambda p: f"{p['price_delta_cny']:+d} 元"),
            ("重量", lambda p: f"{p['weight_g']} 克"),
            ("重量差", lambda p: f"{p['weight_delta_g']:+d} 克"),
            ("品牌", lambda p: p["brand"]), ("卡口", lambda p: p["mount"] or "未知"),
            ("画幅", lambda p: p["format"]), ("成色", lambda p: "全新" if p["condition"] == "new" else "二手"),
            ("库存", lambda p: str(p["stock"]))]
    head = "".join(f"<th>{escape(p['product_id'])}</th>" for p in items)
    body = ""
    for label, fn in rows:
        cells = "".join(f"<td>{escape(fn(p))}</td>" for p in items)
        body += f"<tr><td>{label}</td>{cells}</tr>"
    st.html(f'<div class="sp-scroll"><table><thead><tr><th>参数</th>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def product_view(turn):
    items = turn.products
    if not items:
        st.text(turn.answer)
    elif "price_delta_cny" in items[0]:
        base, second = items[:2]
        st.text(f"以 {base['product_id']} 为基准，{second['product_id']} 差价 "
                f"{second['price_delta_cny']:+d} 元，重量差 {second['weight_delta_g']:+d} 克。")
        comparison(items)
    else:
        if "score" in items[0]:
            st.text(turn.answer.splitlines()[0])
        elif len(items) == 1:
            p = items[0]
            st.text(f"{p['product_id']} · {p['price_cny']} 元 · {p['weight_g']} 克")
        else:
            st.text(f"共 {len(items)} 款模拟商品")
        cards(items)


RESULTS = {
    "ok": "已完成", "empty": "没有匹配", "tool_error": "查询失败", "clarify": "需要补充信息",
    "partial": "部分完成", "no_evidence": "资料不足", "out_of_scope": "超出服务范围",
}
INTENTS = {
    "recommend": "推荐", "detail": "查看详情", "search": "搜索", "consult": "选购咨询",
    "compatibility": "检查适配", "compare": "对比", "update": "调整条件",
    "feedback": "偏好反馈", "out_of_scope": "超出服务范围",
}


def diagnostics(turn):
    m = turn.metrics
    with st.expander(f"本轮详情　·　{m.elapsed_ms:.1f} ms　·　{len(turn.tools)} 次工具调用"):
        st.caption(f"请求 {m.request_id} · {m.model} · {RESULTS.get(m.outcome, m.outcome)}")
        st.markdown(f"**模型** {m.model_ms:.1f} ms　 **检索** {m.retrieval_ms:.1f} ms　 "
                    f"**商品工具** {m.catalog_ms:.1f} ms")
        if m.model_calls:
            tokens = (f"输入 {m.input_tokens} · 输出 {m.output_tokens} tokens"
                      if m.input_tokens is not None else "未取得完整用量")
            st.caption(f"{m.model_calls} 次模型请求 · {tokens}")
        if turn.tools:
            st.code("\n".join(f"{name}   {ids}   {status}" for name, ids, status in turn.tools),
                    language=None)
        if turn.state.slots:
            st.caption(f"筛选条件 · 版本 {turn.state.version}")
            facts(turn.state)
        if turn.intents:
            st.caption("识别意图　" + " · ".join(INTENTS.get(i, i) for i in turn.intents))


def render(turn, chat):
    st.chat_message("user", avatar=":material/person:").text(turn.question)
    with st.chat_message("assistant", avatar=":material/camera:"):
        product_view(turn)
        diagnostics(turn)
        if turn.sources:
            with st.expander(f"查看选购依据　·　{len(turn.sources)} 条"):
                for hit in turn.sources:
                    st.text(f"[{hit['chunk_id']}] {hit['title']} · {hit['source']} · {hit['version']}")
                    st.text(hit["text"])
        rid = turn.metrics.request_id
        vote = chat.feedback.get(rid)
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            for value, icon, label in [(1, "thumb_up", "有帮助"), (0, "thumb_down", "没帮助")]:
                st.button(label, icon=f":material/{icon}:", key=f"vote_{rid}_{value}",
                          type="primary" if vote == value else "tertiary",
                          on_click=chat.rate, args=(rid, None if vote == value else value))
            if vote is not None:
                st.caption("已反馈 · 再次点击可撤销")
