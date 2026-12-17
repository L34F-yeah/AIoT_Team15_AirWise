"""Streamlit 介面：輸入問題與使用者族群，顯示回答與 Evidence。

    streamlit run app/main.py
"""
import streamlit as st

from airwise.agent import Agent
from airwise.rag import Retriever

st.set_page_config(page_title="AirWise 空氣品質健康顧問", page_icon="🌫️", layout="centered")
st.title("🌫️ AirWise 空氣品質健康顧問")
st.caption("以環境部即時 AQI 與預測，依官方活動建議回答「現在或接下來能不能戶外活動」。目前支援臺中市（西屯、忠明、大里測站）。")

GROUPS = {"一般民眾": "general", "敏感族群（氣喘、心肺疾病、孩童、老人）": "sensitive", "學生": "student"}
EXAMPLES = ["我家小孩有氣喘，明天早上 7 點想在西屯的公園跑步 30 分鐘，可以嗎？",
            "今天下午學校的體育課要不要改到室內？我們在大里。",
            "現在適合出去散步嗎？"]


@st.cache_resource
def get_agent() -> Agent:
    return Agent(retriever=Retriever())


with st.sidebar:
    st.header("使用者設定")
    group_label = st.selectbox("族群", list(GROUPS))
    home = st.text_input("常駐行政區（選填）", placeholder="例如 西屯區")
    use_llm = st.toggle("使用 LLM 產生說明（關閉則用模板）", value=True)
    st.markdown("**範例問題**")
    for ex in EXAMPLES:
        if st.button(ex, use_container_width=True):
            st.session_state["q"] = ex

query = st.text_area("你想問什麼？", key="q", height=90)
if st.button("詢問", type="primary", disabled=not (query or "").strip()):
    agent = get_agent()
    agent.use_llm = use_llm
    with st.spinner("取得即時資料並預測中…"):
        res = agent.run(query, {"group": GROUPS[group_label], "home_town": home or None})
    kind = res["type"]
    if kind == "answer":
        ev = res["evidence"]
        head = f"{ev['level_name']}　預測 AQI {ev['forecast_aqi']}（{ev['lo']}–{ev['hi']}）"
        if ev["action"] == "ok":
            st.success(head)
        else:
            st.warning(head)
        st.write(res["text"].split("\n\n【依據】")[0])
        with st.expander("Evidence（依據）", expanded=True):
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
    elif kind == "clarify":
        st.info(res["text"])
    else:
        st.error(res["text"])
    st.caption("本回答依環境部 AQI 活動建議與模型預測產生，不能取代醫療專業意見。")
