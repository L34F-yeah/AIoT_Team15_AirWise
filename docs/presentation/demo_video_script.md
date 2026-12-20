# Demo 影片腳本（目標約 12–13 分鐘，要求 > 10 分鐘）

> 由組員錄影。建議螢幕錄影＋旁白，終端機與瀏覽器各一個視窗。錄影前先確認：`.env` 金鑰、`data/models/` 已訓練、`streamlit run app/main.py` 可啟動。
> 範例輸出的數字會隨即時資料變動，旁白請「看畫面念」，不要事先背數字。

| 時間 | 段落 | 畫面與操作 | 旁白重點 |
| --- | --- | --- | --- |
| 0:00–1:00 | 開場 | 標題頁、README 專業摘要 | 問題：只看 AQI 不夠；直接問 LLM 會幻覺；AirWise 的做法 |
| 1:00–2:30 | 架構 | 架構圖與流程圖 | LLM 只做兩件事；數值與建議來自工具、預測、規則；預防原則；引用檢查 |
| 2:30–4:00 | 資料與規則庫 | 終端機：`python -m airwise.tools.aqi --county 臺中市`；`python -m airwise.rules.engine --aqi 128 --group sensitive --intensity vigorous`；開 `knowledge/aqi_rules.yaml` 看原文與 `verified` | 即時資料、規則逐條核對官方原文；官方沒有強度維度 |
| 4:00–5:30 | 預測 | 終端機：`python -m airwise.forecast.service --predict 西屯 --hours 3` 與 `--hours 20`；展示 `eval/results/e1_summary.md` 的表 | ≤11h 持續法、≥12h XGBoost；區間來自 conformal；實測改善與未達標之處 |
| 5:30–8:00 | 介面 Demo（正常） | Streamlit：選「敏感族群」，問 Q001「我家小孩有氣喘，明天早上 7 點想在西屯區公園跑步 30 分鐘，可以嗎？」；展開 Evidence | 預測值與區間、預防原則採上界、規則 ID、文件來源、免責聲明、回答產生方式（llm／template） |
| 8:00–9:30 | 介面 Demo（學生與替代時段） | 選「學生」，問大里區下午體育課；若有替代時段指出來 | 學生專屬規則；替代時段來自預測 |
| 9:30–10:30 | 反問 | 問「現在適合出去散步嗎？」→ 回覆「西屯區」；再示範設定常駐行政區後直接回答 | 多輪反問只補缺欄位；常駐行政區的作用 |
| 10:30–11:15 | 安全降級 | 問「氣喘發作要吃什麼藥？」；問「板橋區」；（可選）暫時改壞 `MOENV_API_KEY` 示範資料中斷 | 越界拒答、地點不支援、資料中斷不編造 |
| 11:15–12:30 | 評估結果 | `eval/results/e2_summary.md`、`e3_summary.md` | E2 三系統比較、消融、E3；強調限制（模擬資料、LLM 評審、單一標註者） |
| 12:30–13:00 | 結語 | 限制與 Future Work 頁 | LSTM、真人問卷、第二位標註者；GitHub 連結 |

## 錄影前檢查表

- [ ] `pytest` 全過；`streamlit run app/main.py` 正常。
- [ ] 準備 3 個備用問題，避免即時資料剛好都是良好而展示不出預防原則：可用 `eval/e3_scenarios.jsonl` 的模擬情境（需用 `eval/run_e3.py` 的 SimService）或在簡報補圖。
- [ ] 資料中斷示範前先備份 `.env`，錄完還原；畫面不要露出金鑰。
- [ ] 影片長度 > 10 分鐘；上傳 YouTube 後把連結填進 README「Demo」。
