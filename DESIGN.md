# AirWise DESIGN.md

> 本文件從 Proposal 階段開始維護，每完成一個模組就更新對應章節。
> 目標：即使原開發者不在，下一位開發者也能透過 GitHub + README.md + DESIGN.md 理解、執行、驗證並繼續開發。

| 版本 | 日期 | 內容 |
| --- | --- | --- |
| v0.1 | 2026-10-28 | Proposal 階段初版：問題、需求、架構、演算法、資料與評估計畫 |
| v0.2 | 2026-12-17 | 資料層完成：歷史資料改用 aqx_p_488 / aqx_p_15（`year_month` 無效）、氣象署預報、規則庫對照官方原文核對 |

---

## 1. Problem

使用者能取得 AQI 數字，但真正需要的是「我（某族群）在某時段做某活動（某強度）安不安全、該怎麼調整」。
這需要三件事同時成立：未來時段的空品推估、個人敏感度判斷、官方指引的正確套用。
直接問 LLM 會得到沒有資料依據的回答（幻覺）。

## 2. Requirements

### 功能需求

| ID | 需求 | 優先 |
| --- | --- | --- |
| FR1 | 解析自然語言問題，抽出地點、時段、活動、強度 | Must |
| FR2 | 缺少必要資訊時反問使用者 | Must |
| FR3 | 取得最近測站即時 AQI 與鄉鎮天氣預報 | Must |
| FR4 | 預測 1–24 小時後 AQI 與信賴區間 | Must |
| FR5 | 依 AQI 等級 × 族群 × 活動強度查規則產生建議 | Must |
| FR6 | 建議附依據：測站、資料時間、規則 ID、文件來源 | Must |
| FR7 | 提供替代時段（未來 12 小時內較佳時段） | Should |
| FR8 | 引用檢查失敗時改用模板回答 | Must |
| FR9 | 收集使用者回饋 | Could |

### 非功能需求

- 回應時間：一般問題 10 秒內
- 可追溯：每次回答記錄輸入、工具呼叫、規則 ID、輸出
- 安全：回答必附免責聲明；API 金鑰不得進版控

## 3. Architecture

```
① User Scenario → ② Query + Profile → ③ Planner Agent (LLM)
                                          │ Tool Calling
                    ┌─────────────────────┼─────────────────────┐
                    ▼                     ▼                     ▼
             ④ Data Acquisition → ⑤ Analytics Engine   ⑥ Domain Knowledge
               (MOENV, CWA API)    (forecast + CI)       (rules + RAG)
                                          │                     │
                                          └──────► ⑦ Decision ◄─┘
                                                       │
                                                ⑧ Output & Interaction → back to ①
```

完整架構圖與流程圖：見 Proposal 文件 4.1、4.2（期末匯出到 `docs/`）。

## 4. Components

| 模組 | 程式位置 | 職責 | 狀態 |
| --- | --- | --- | --- |
| ② Query + Profile | `src/airwise/profile.py` | 使用者 Profile 結構 | 骨架 |
| ③ Planner Agent | `src/airwise/agent.py` | LLM Tool Calling 解析 slots、反問、越界拒答、換站重試（≤2）、串接預測／決策／輸出 | 完成（`tests/test_agent.py`，Q001–Q003 實跑） |
| ④ Data Acquisition | `src/airwise/tools/aqi.py`、`tools/weather.py`、`tools/history.py`、`data/download.py` | 即時 AQI、氣象預報（30 分鐘快取）、歷史資料下載與轉換、品質檢查 | 完成（有測試；換測站重試尚在 agent 層） |
| ⑤ Analytics Engine | `src/airwise/forecast/` | Persistence / 前一日 / XGBoost 預測 + split conformal 區間（LSTM 未做） | E1 完成；線上推論 `forecast/service.py` 完成（h≤11 Persistence、h≥12 XGBoost，模型存 `data/models/`） |
| ⑥ Domain Knowledge | `knowledge/aqi_rules.yaml`、`src/airwise/rules/`、`src/airwise/rag/` | 規則查詢、文件檢索 | 規則庫完成並核對（13 條 `verified: true`）；RAG 最小版完成（`rag/`，Chroma + OpenAI embedding，失敗退回詞面檢索） |
| ⑦ Decision | `src/airwise/decision.py` | 預防原則、替代時段（`find_better_slots`，未來 12 小時、只列 06–21 時） | 完成 |
| ⑧ Output | `src/airwise/output.py`、`app/main.py` | Evidence、LLM 解釋＋引用檢查（失敗改模板）、免責聲明、介面 | 完成（`streamlit run app/main.py`，以 AppTest 驗證可互動；截圖待使用者操作） |

## 5. Data

| 資料 | 來源 | 用途 | 更新頻率 |
| --- | --- | --- | --- |
| 即時 AQI（aqx_p_432） | 環境部資料開放平臺 API v2 | 現況、預測輸入 | 每小時 |
| 官方逐時 AQI 歷史（aqx_p_488 + `filters=sitename,EQ,<測站>`） | 環境部資料開放平臺 | 預測目標（直接使用官方 AQI，不自行計算） | 每小時 |
| 逐時污染物與氣象觀測歷史（aqx_p_15 + 同上篩選） | 環境部資料開放平臺 | 預測特徵（PM2.5、PM10、O3、NO2、SO2、CO、氣溫、濕度、風速風向、雨量） | 每日 |
| 鄉鎮天氣預報（臺中市 F-D0047-075，**12 小時一段、共 14 段**，非逐時） | 中央氣象署開放資料 | 回答證據、預測特徵（降雨機率、風、溫濕度） | 每 6 小時 |
| AQI 健康影響與活動建議 | 環境部空品監測網 | 規則庫、RAG 文件 | 制度修訂時 |

資料切分：台中市測站（西屯、忠明、大里）2023–2024 訓練（其中切出校準集）、2025 測試。
大型原始檔不進版控，以 `python data/download.py` 重現（約 2 分鐘）。

### 資料實測發現（2026-12-17）

- **`year_month` 參數無效**：aqx_p_432、aqx_p_488 都會忽略它，只回傳現在的資料。歷史資料改以
  `filters=sitename,EQ,<測站>` 加 `offset` 翻頁取得，各測站可回溯到 2016-11（AQI）與 1993（污染物）。
  這是與提案（「依年月下載」）不同之處。
- **時間對齊**：aqx_p_15 的 `monitorvalueHH` 對應 (HH+1):00。以 aqx_p_488 的逐時 PM2.5 比對，
  位移 +1 小時後三站 2023–2025 共 26,304 小時 100% 相等，位移 0 小時僅約 12%。`to_hourly()` 已處理。
- **缺值**：2023–2025 官方 AQI 缺值率約 0.5–0.7%；主要污染物缺值率約 1–2%；原始資料以 `x` 與空白表示缺值，
  AQI 以 `-1` 表示無效（已轉為缺值）。
- **等級分布高度不平衡**：2023–2025 三站的 L1 約 43–64%、L2 約 35–52%、L3 約 1–5%、L4 ≤ 0.3%、L5 以上為 0。
  E1 的等級 Macro-F1 因此只會有 L1–L4，且 L3、L4 樣本很少，解讀時需註明。
- **AQI 標準於 2025-01-01 調整**（PM2.5 良好上限由 15.4 降到 12.4 等；官方並回溯重算歷史），
  現行版與 113 年前版本的分段表都在官方頁面，但活動建議文字兩版相同。因為預測目標直接取官方公布的 AQI，
  專案不需要自行實作分段計算。

## 6. AI / Analytics

- **LLM（③⑧）**：使用 OpenAI API（function calling），金鑰為 `OPENAI_API_KEY`，模型名稱設定在 `.env` 的 `OPENAI_MODEL`。只做兩件事：把問題轉成結構化參數、把決策結果轉成自然語言。不得自行產生 AQI 數值或等級。
- **預測（⑤）**：
  - Baseline 1：Persistence（下一時段 = 現在值）
  - Baseline 2：前一日同時段
  - 主模型：XGBoost（特徵：過去 24 小時污染物、時間特徵、風速風向、濕度、降雨機率）
  - 加分：LSTM
  - 信賴區間：split conformal，q 為校準集絕對殘差的第 ⌈(n+1)(1−α)⌉ 小值，區間 [ŷ−q, ŷ+q]（截在 0–500）
  - 特徵只用 aqx_p_488 欄位＋時間特徵（可即時取得）。pm10/o3/o3_8hr/co/so2 在 aqx_p_488 於 2025-04 前整欄為空，
    以 aqx_p_15 回補（重疊期 PM10/SO2/CO 100% 一致，O3/NO2 差 ≤1）；o3_8hr 由 O3 滾動 8 小時重算（±1 內 99.9%）。
    氣象觀測（aqx_p_15）每日才更新，只用於離線對照 `xgb_met`

## 7. Domain Knowledge

- 規則庫：`knowledge/aqi_rules.yaml`，依台灣 AQI 六級 × 族群（general / sensitive / student）× 活動強度（light / moderate / vigorous）。
- 五個核心思維模式與對應設計（見 Proposal 第 3 節）：
  1. 劑量思維 → 輸入含活動強度與時長
  2. 族群差異 → Profile 標記族群
  3. 權衡思維 → 給替代方案而非一律取消
  4. 預防原則 → 預測上界跨級且為敏感族群時採較高等級
  5. 時空變異 → 用最近測站逐時資料，兼看臭氧
- 規則條文需逐條對照環境部空品監測網原文，並在 YAML 中記錄 `source`。**2026-12-17 已核對**：13 條規則的 advice 與官方
  現行版頁面逐字一致，皆標 `verified: true`。核對方式是以網頁擷取工具讀取官方頁面後比對，建議組員抽查官方頁面。
- 官方建議只依「等級 × 族群」區分，**沒有依活動強度區分**；強度只出現在學生建議文字（「減少長時間劇烈運動」）。
  因此規則表的 `intensity` 一律為 `"*"`，「劑量思維」目前以提示文字與 Evidence 呈現，不改變規則查詢結果。
  這是論文與簡報需要如實說明的限制。
- 官方表格「一般民眾」欄的第 2 點是學生建議，已拆成獨立的 `student` 族群。

## 8. Algorithm

見 Proposal 文件 4.3 Algorithm 1（26 行）。關鍵行：
- 03–04：缺資訊反問（Human Interaction 迴圈）
- 07–09：資料例外處理
- 16–17：預防原則
- 23–24：LLM 只能使用 R 與 E；引用檢查失敗改用模板

## 9. Implementation Mapping

| Pseudocode 行 | 函式 |
| --- | --- |
| 02 | `agent.parse_query()`（OpenAI function calling）、`agent.missing_slots()` |
| 05–09 | `tools.aqi.nearest_station()`、`tools.aqi.fetch_latest()` |
| 10 | `tools.weather.fetch_forecast()` |
| 13 | `forecast.service.ForecastService.predict_many()` |
| 15–17 | `decision.decide()` |
| 18 | `rules.engine.lookup()` |
| 19 | `rag.Retriever.retrieve()` |
| 20–22 | `decision.find_better_slots()` |
| 23–24 | `output.explain()`、`output.citation_check()` |

## 10. How to Run

見 README.md。

## 11. Evaluation Plan → Results

| 實驗 | Metrics | 結果 |
| --- | --- | --- |
| E1 預測 | MAE、RMSE、等級 Macro-F1 | 已完成，見下方（`eval/results/e1_summary.md`，`python eval/run_e1.py` 可重現） |
| E2 建議品質（50 題） | 指引一致率、幻覺率、引用正確率、反問正確率 | 待實驗 |
| E3 LLM 盲評（取代線上問卷：AirWise 完整回答 vs App 風格模板，評審模型≠產生模型，A/B 位置互換） | 偏好比例、位置一致率、信心／清楚度 | 已完成（`python eval/run_e3.py`，結果 `eval/results/e3_summary.md`）：12 題×位置互換，LLM 評審 100% 偏好 AirWise，兩種順序一致 12/12；非真人偏好，見下方 |
| 消融 | 拿掉預測 / 規則 / RAG / 引用檢查 | 待實驗 |

### E1 實測摘要（3 測站平均，測試期 2025 全年；訓練 2023-01～2024-10、校準 2024-11～12）

| 時距 | Persistence MAE/RMSE | XGBoost MAE/RMSE | MAE 改善 | RMSE 改善 | ≥10% 目標 |
| --- | --- | --- | --- | --- | --- |
| 1h | 2.62 / 4.06 | 3.42 / 4.49 | −30.8% | −10.4% | 不適用 |
| 6h | 9.38 / 12.95 | 9.61 / 12.82 | −2.4% | +1.0% | 否 |
| 12h | 13.44 / 18.15 | 12.24 / 16.50 | +8.9% | +9.1% | 否 |
| 24h | 16.57 / 22.38 | 14.69 / 19.43 | +11.3% | +13.2% | 是 |

- XGBoost 只在 12–24h 明顯優於 Persistence；1h 反而較差，6h 持平。部署建議：h ≤ 6 用 Persistence，h ≥ 12 用 XGBoost（此選擇依 E1 結果決定，屬事後選擇，需如實說明）。
- Conformal 覆蓋率（α=0.1，目標 0.90）：Persistence 0.895/0.879/0.894/0.906（1/6/12/24h）；XGBoost 僅 0.548/0.801/0.880/0.891。XGBoost 短時距覆蓋不足，原因是校準期（2024-11～12）殘差小於測試年（分布移位，時間序列不滿足可交換性）；嘗試把校準期拉長到 8 個月並未改善（1h 0.558、6h 0.756），故維持原切分。
- 預防原則效果（α=0.1，敏感族群）：低估警示率由 9–20%（不預防）降到 1–4%，代價是過度警示率上升（12h 約 0.44–0.60、24h 約 0.53–0.68），區間愈寬愈保守。
- 前一日同時段（prev_day）與時距無關，MAE 16.57 固定，24h 時與 Persistence 相同。
- 發現資料問題：aqx_p_488 的 pm10/o3/o3_8hr/co/so2 於 2025-04-01 前整欄為空，第一次執行因此訓練／測試特徵分布不一致，回補後才重跑；上表為回補後的結果。
- 加入氣象的 `xgb_met` 僅小幅改善（1h MAE 3.01、24h 14.50），不進入 agent。

### Agent 實作說明與限制（Step 3）

- 引用檢查（`output.citation_check`）：LLM 文字中的數字必須出現在交給它的事實文字內（以數值比較）、只能引用本次規則 ID、必須提到規則 ID 與等級名稱、不得出現其他等級名稱；任一項失敗就改用 `template_answer`。實跑 Q001 時 LLM 曾用「良好」形容天氣而被擋下，改用模板。
- 多輪反問：缺欄位時 `Agent.run()` 回傳 `clarify` 並帶 `pending`（原問題、已知 slots、缺少欄位、反問次數）；使用者回覆時以 `run(reply, profile, pending=...)` 呼叫，回覆只補缺少的欄位（`merge_reply`），若回覆本身是完整的新問題則以新問題為準，最多反問 3 次，之後請使用者一次寫完整。介面（`app/main.py`）以 `st.session_state` 保存對話，缺地點／強度時提供快選。多輪反問不納入 E2 的單輪評測。
- 常駐行政區：問題沒有提到地點時才採用（Evidence 會註明），問題有講地點以問題為準；介面用臺中市行政區下拉選單，避免輸入無法辨識的名稱。
- 越界問題（用藥、診斷、治療）先以關鍵字攔截（不呼叫 LLM），其餘由 LLM 的 `intent=out_of_scope` 判斷。
- 地點只支援臺中市各行政區，依行政區概略中心（座標為概略值）選最近的已訓練測站（西屯、忠明、大里），距離遠的行政區誤差較大。
- 預測時距上限 24 小時；問「現在」直接用最新觀測。只說「下午」等時段時取代表時刻（早 8、午 12、下午 15、傍晚 18、晚 20）。
- 部署模型以「最近 180 天」當校準集、之前全部資料當訓練集，與 E1 的固定切分不同；E1 的數字不能直接當成部署模型的表現。
- RAG 為最小版：文件為規則庫內已核對的官方原文（15 段：6 個等級健康影響＋13 條建議，不含額外官方文件），檢索結果只顯示在 Evidence，不交給 LLM；向量檢索可能排出其他等級的段落，故介面標示「本次判定依據」與「相近段落（對照用）」。
- LLM 解釋偶爾會把採用的上界說成預測值，目前靠提示詞約束，檢查器只驗數字存在與否，不驗語意。

### E3 LLM 盲評（取代線上問卷）說明

- 設定：A=AirWise 完整回答、B=App 風格（目前 AQI＋等級＋官方健康影響一句話，模板產生，非真實截圖）。產生模型 gpt-4.1-mini，評審 gpt-4.1，temperature 0，每題 A/B 位置互換評兩次，共 24 次評分。
- 結果：偏好 A 100%、B 0%；兩種順序結論一致 12/12；選「回答 1」比例 50%（無明顯位置偏誤）；決策信心 A 5.00 / B 2.21，清楚度 A 5.00 / B 2.83；平均字數 374 / 48；12 題 AirWise 回答皆通過引用檢查（`llm` 模式）。
- **解讀限制**：(1) 這是 LLM 評審而非真人偏好，不能宣稱使用者偏好；(2) 情境 AQI 為模擬值（涵蓋 L1–L5），只比較回答形式與內容，不代表預測準確度；(3) B 是刻意簡單的基線，AirWise 回答長 8 倍，LLM 評審可能偏好較長較詳細的回答，100% 偏好應視為「天花板結果」，不代表優於真實 App；(4) 評審看到 AirWise 回答含「依據」，與 B 形式差異明顯，無法真正盲評到來源。真人問卷列為 Future Work。
- 過程中發現並修正：LLM 解析偶爾漏填「現在」的時間（S04 因此第一次被反問而略過），改為規則補上 `start_hour=-1`；情境題目原本有 5 題超出 24 小時或缺活動，已改寫為可回答的問題（情境集 `eval/e3_scenarios.jsonl` 於看過 agent 反應後調整，非事前凍結）。

## 12. Limitations（目前已知）

- 測站密度有限，距離測站遠的地點誤差較大
- 規則庫只涵蓋官方指引，無法取代個人醫囑
- 第一版不使用微型感測器資料（準確度與校正問題）

## 13. Future Work

- 加入校正後的微型感測器資料
- 個人化回饋學習（依使用者症狀回報調整建議）
- LINE Bot 推播
