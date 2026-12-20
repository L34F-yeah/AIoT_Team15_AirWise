"""Streamlit 介面：多輪對話，AirWise 反問時可直接回覆。

    streamlit run app/main.py
"""
import os

import streamlit as st

from airwise.agent import DISTRICT_COORD, Agent
from airwise.rag import Retriever

st.set_page_config(page_title="AirWise 空氣品質健康顧問", page_icon="🌫️", layout="centered")
st.title("🌫️ AirWise 空氣品質健康顧問")
st.caption("以環境部即時 AQI 與預測，依官方活動建議回答「現在或接下來能不能戶外活動」。"
           "**目前只支援臺中市**（預測使用西屯、忠明、大里測站，最遠可預測未來 24 小時）。")

GROUPS = {"一般民眾": "general", "敏感族群（氣喘、心肺疾病、孩童、老人）": "sensitive", "學生": "student"}
DISTRICTS = ["不設定"] + sorted(DISTRICT_COORD)
EXAMPLES = ["我家小孩有氣喘，明天早上 7 點想在西屯的公園跑步 30 分鐘，可以嗎？",
            "今天下午學校的體育課要不要改到室內？我們在大里。",
            "現在適合出去散步嗎？"]
INTENSITY = {"輕度（散步）": "輕度，像散步", "中度（快走、騎車）": "中度，像快走", "劇烈（跑步、球類）": "劇烈，像跑步"}


DEMO = os.getenv("AIRWISE_DEMO_SIM") == "1"  # Demo 影片用：模擬資料與固定時間


@st.cache_resource
def get_agent() -> Agent:
    if DEMO:
        from airwise.sim import DEMO_NOW, DemoService
        return Agent(service=DemoService(), now=lambda: DEMO_NOW, weather=lambda t, d: None, retriever=Retriever())
    return Agent(retriever=Retriever())


if DEMO:
    st.warning("示範模式：以下使用模擬測站資料（固定時間 2026-12-17 09:00），不是即時空氣品質。")


ss = st.session_state
ss.setdefault("history", [])   # [{"role": "user"|"assistant", "text": str, "result": dict|None}]
ss.setdefault("pending", None)
ss.setdefault("inject", None)

with st.sidebar:
    st.header("使用者設定")
    group_label = st.selectbox("族群", list(GROUPS))
    home = st.selectbox("常駐行政區（臺中市）", DISTRICTS,
                        help="問題沒有提到地點時，會用這個行政區；問題裡有講地點則以問題為準。")
    use_llm = st.toggle("使用 LLM 產生說明（關閉則用模板）", value=True)
    st.markdown("**範例問題**")
    for ex in EXAMPLES:
        if st.button(ex, use_container_width=True):
            ss["inject"], ss["pending"] = ex, None
    if st.button("清除對話", use_container_width=True):
        ss["history"], ss["pending"] = [], None
        st.rerun()


def render_answer(res: dict) -> None:
    ev = res["evidence"]
    head = f"{ev['level_name']}　預測 AQI {ev['forecast_aqi']}（{ev['lo']}–{ev['hi']}）"
    if ev["action"] == "ok":
        st.success(head)
    else:
        st.warning(head)
    st.write(res["text"].split("\n\n【依據】")[0])
    with st.expander("Evidence（依據）"):
        st.write(f"- 測站：**{ev['station']}**，資料時間：{ev['data_time']}，目前 AQI {ev['current_aqi']}")
        st.write(f"- 預測：{ev['target_time']} AQI {ev['forecast_aqi']}，{int((1 - ev['alpha']) * 100)}% 區間 "
                 f"{ev['lo']}–{ev['hi']}（{ev['model']}）")
        if ev["used_upper_bound"]:
            st.write(f"- 預防原則：敏感族群且上界跨級，以上界 AQI {ev['used_aqi']} 判斷")
        st.write(f"- 規則 ID：`{ev['rule_id']}`；來源：{ev['rule_source']}")
        for r in ev.get("references", []):
            tag = "本次判定依據" if r.get("primary") else "相近段落（對照用，非本次判定）"
            st.write(f"- 檢索・{tag}：`{r['id']}` {r['text']}")
        if ev.get("weather"):
            st.write(f"- 氣象署預報：氣溫 {ev['weather'].get('temp')}°C，降雨機率 {ev['weather'].get('rain_prob')}%")
        if ev.get("station_distance_note"):
            st.write(f"- {ev['station_distance_note']}")
    st.caption(f"回答產生方式：{res['mode']}")


for m in ss["history"]:
    with st.chat_message(m["role"]):
        res = m.get("result")
        if res and res["type"] == "answer":
            render_answer(res)
        elif res and res["type"] == "clarify":
            st.info(m["text"])
        elif res:
            st.error(m["text"])
        else:
            st.write(m["text"])

# 反問中：提供快選（等同使用者回答）
quick = None
pend = ss["pending"]
if pend:
    miss = pend["missing"][0]
    st.caption("↓ 請在下方輸入框回覆 AirWise 的提問，或使用快選")
    if miss == "location":
        c1, c2 = st.columns([3, 1])
        d = c1.selectbox("行政區（臺中市）", sorted(DISTRICT_COORD), label_visibility="collapsed")
        if c2.button("送出", use_container_width=True):
            quick = d
    elif miss == "intensity":
        cols = st.columns(3)
        for col, (label, text) in zip(cols, INTENSITY.items()):
            if col.button(label, use_container_width=True):
                quick = f"強度{text}"

placeholder = "回覆 AirWise 的提問…" if pend else "你想問什麼？例如：明天早上 7 點在西屯區慢跑可以嗎？"
typed = st.chat_input(placeholder)
text = quick or typed or ss.pop("inject", None)
ss["inject"] = None
if text:
    agent = get_agent()
    agent.use_llm = use_llm
    profile = {"group": GROUPS[group_label], "home_town": None if home == "不設定" else home}
    ss["history"].append({"role": "user", "text": text, "result": None})
    with st.spinner("取得即時資料並預測中…"):
        res = agent.run(text, profile, pending=ss["pending"])
    ss["pending"] = res.get("pending") if res["type"] == "clarify" else None
    ss["history"].append({"role": "assistant", "text": res["text"], "result": res})
    st.rerun()

st.caption("本回答依環境部 AQI 活動建議與模型預測產生，不能取代醫療專業意見。")
