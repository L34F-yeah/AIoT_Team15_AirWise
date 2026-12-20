# AirWise：空氣品質健康顧問 AI Agent

AirWise 是一個 Domain AI Agent：使用者用自然語言問「明早 7 點帶氣喘的孩子去公園跑 30 分鐘安全嗎？」，
AirWise 會取得最近測站的即時空品與氣象預報、預測目標時段 AQI、依台灣環境部 AQI 活動建議做出決策，
最後由 LLM 解釋結果並附上依據（測站、資料時間、規則條目、文件來源）。

> 狀態：已實作並完成評測（資料層、預測、規則庫、Agent、RAG、Streamlit 介面、E1/E2/E3）。LSTM 未實作。實測數字見下方「評測結果」與 [DESIGN.md](DESIGN.md) §11。

## 專業摘要

臺灣規律運動人口於 2025 年達 35.6% 創新高，但 PM2.5 年均超過 25 μg/m³ 時，運動降低死亡風險的效益會由約 30% 降至 12–15%。現有空品系統只顯示即時數值，無法依個人敏感度與活動強度給建議；直接詢問 LLM 則有 50–82% 的幻覺率。本專題提出 AirWise，一個規則錨定、工具導向的空品健康 AI Agent：串接環境部與氣象署資料，以持續法與 XGBoost 預測 1–24 小時 AQI（LSTM 未實作）並以 conformal prediction 估計區間，再依官方「等級 × 族群」規則庫決策（官方建議沒有活動強度維度），對敏感族群採預測上界。LLM 只負責理解與解釋，回答必附測站、時間與規則來源，越界請求即安全降級。評估以臺中三個測站的 2025 年資料回測及 50 題問答集進行；實測顯示 XGBoost 僅在 24 小時時距明顯優於持續法，AirWise 在模擬問答集上的指引一致率為 83%（純 LLM 40%、LLM＋資料 67%），結果與限制詳見下方。

**關鍵詞**：AI Agent、空氣品質指標、時間序列預測、Conformal Prediction、幻覺防護、健康風險溝通

> 摘要中的數據來源與完整參考文獻見 [docs/research/](docs/research/AirWise_研究論述_證據預期貢獻與摘要.pdf)。

## 功能

- 自然語言問答（臺中市），缺資訊時主動反問，使用者可直接回覆；越界問題（用藥、診斷）拒答
- 即時 AQI（環境部 aqx_p_488／aqx_p_432）與鄉鎮天氣預報（中央氣象署 F-D0047-075）
- 1–24 小時 AQI 預測與 conformal 信賴區間（≤11 小時 Persistence、≥12 小時 XGBoost；西屯、忠明、大里三測站）
- 規則庫：官方 AQI 等級 × 族群（一般／敏感／學生）→ 建議，13 條皆核對官方原文；敏感族群採預測上界（預防原則）
- 替代時段建議（未來 12 小時）
- RAG 檢索官方指引原文放入依據；LLM 說明須通過引用檢查，失敗改用模板回答

限制：官方活動建議沒有活動強度維度；只支援臺中市；預測上限 24 小時。

## Installation

需要 Python 3.10 以上。

```bash
git clone https://github.com/L34F-yeah/AIoT_Team15_AirWise.git
cd AIoT_Team15_AirWise
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .
cp .env.example .env   # Windows 用：copy .env.example .env；然後填入 API 金鑰
```

需要的金鑰：

| 變數 | 取得方式 |
| --- | --- |
| `MOENV_API_KEY` | 環境部資料開放平臺註冊會員：https://data.moenv.gov.tw/ |
| `CWA_API_KEY` | 中央氣象署氣象資料開放平臺「取得授權碼」：https://opendata.cwa.gov.tw/ |
| `OPENAI_API_KEY` | OpenAI 平台 API Keys 頁面：https://platform.openai.com/ |
| `OPENAI_MODEL` | 開發用模型名稱，`.env.example` 預設 `gpt-4.1-mini`（E2 評測建議用 `gpt-4.1`，見 How to Run） |

## How to Run

```bash
# 1. 測試資料工具：印出台中市各測站即時 AQI
python -m airwise.tools.aqi --county 臺中市

# 2. 測試規則引擎（不需 API）
python -m airwise.rules.engine --aqi 128 --group sensitive --intensity vigorous

# 3. 下載三個測站的歷史資料到 data/raw/（約 8 分鐘），並訓練預測模型到 data/models/
#    第 4 步的問答與介面需要訓練好的模型，第 5 步的 run_e1.py 需要 data/raw/；run_e2/run_e3 用模擬資料，不需要這一步
python data/download.py
python -m airwise.forecast.service --train

# 4. 命令列問答（單輪）／啟動聊天介面（可多輪反問）
python -m airwise.agent "明天早上 7 點在西屯區慢跑 30 分鐘可以嗎？" --group sensitive
streamlit run app/main.py

# 5. 測試與評測（結果寫入 eval/results/）
python -m pytest -q
python eval/run_e1.py                                  # 預測實驗，約 30 秒，不需 OpenAI
OPENAI_MODEL=gpt-4.1 python eval/run_e2.py             # 50 題問答 + 消融（需 OpenAI，產生模型 ≠ 評審 gpt-4o）
python eval/run_e3.py                                  # LLM 盲評（需 OpenAI）
```

Windows PowerShell 設定環境變數：`$env:OPENAI_MODEL="gpt-4.1"; python eval/run_e2.py`。

## 評測結果（實測；完整說明與限制見 DESIGN.md §11）

| 實驗 | 重點結果 |
| --- | --- |
| E1 預測（3 測站、2025 全年） | XGBoost 相對持續法的 MAE 改善：1h −30.8%、6h −2.4%、12h +8.9%、24h +11.3%；α=0.1 區間覆蓋率持續法 0.88–0.91，XGBoost 1h 僅 0.55 |
| E2 問答（50 題，模擬資料） | 指引一致率：純 LLM 40%、LLM＋資料 67%、AirWise 83%；來源揭露率 AirWise 29/29；安全降級 12/12 |
| E3 LLM 盲評（12 情境） | LLM 評審 24/24 偏好 AirWise（非真人偏好，基線為刻意簡單的 App 風格回答） |

E2/E3 使用模擬情境與 LLM 評審、標準答案為單一標註者（未計算 Cohen's κ），解讀時請見 DESIGN.md 的限制說明。

## 專題文件

| 文件 | 說明 |
| --- | --- |
| [DESIGN.md](DESIGN.md) | 系統設計文件：架構、資料、實作對照、實測結果（§11）與限制；以此為準 |
| [期末簡報（pptx）](docs/presentation/AirWise_期末簡報.pptx) | 24 頁簡報（含 E1/E2 圖表與講稿備註）；大綱、Demo 影片腳本、繳交檢查表也在 [docs/presentation/](docs/presentation/) |
| [期末專題提案（PDF）](docs/proposal/AirWise_期末專題提案_Proposal.pdf) | 第 15 組提案正式版（提案階段版本，E3 仍寫線上問卷、成果為預期目標，與最終實作的差異見 DESIGN.md）：Introduction、Related Work、Deep Research、架構、流程、Algorithm 1、評估計畫、時程；[LaTeX 原始檔](docs/proposal/AirWise_期末專題提案_Proposal.tex)以 XeLaTeX 編譯 |
| [論文（會議雙欄格式 PDF）](docs/paper/AirWise_conference_paper.pdf) | 6 頁 IEEE 會議風格排版（另有 [Word 檔](docs/paper/AirWise_conference_paper.docx)、[Markdown 原稿](docs/paper/AirWise_IEEE_Transactions_draft.md)，由 `docs/paper/build_docx.py` 產生）；英文論文：Abstract、Index Terms、方法公式與定理、實驗設計、參考文獻（含實測結果與限制；LSTM 未實作） |
| [研究論述](docs/research/AirWise_研究論述_證據預期貢獻與摘要.pdf) | A–F 研究故事與證據、五項預期貢獻、學術價值、專業摘要（PDF 為提案階段版本；[Markdown 版](docs/research/AirWise_研究論述_證據預期貢獻與摘要.md)已加上實測對照表） |
| [A–Z SOP 專題解析](docs/az-sop-review/AirWise_AZ_SOP_專題解析.pdf) | 依規範與 A–Z SOP 逐項檢核缺口與補強清單 |
| [A–Z 專題解析資訊圖表](docs/az-sop-review/AirWise_AZ_專題解析資訊圖表.pdf) | 上一份的一頁圖表版 |

## Repository 結構

```
AIoT_Team15_AirWise/
├── README.md            專題介紹、安裝、執行、Demo
├── DESIGN.md            系統設計文件（持續更新）
├── CLAUDE.md            給 Claude Code 讀的專案規則
├── pyproject.toml、requirements.txt、.env.example
├── data/                資料說明與下載腳本（raw/、models/、rag/ 不進版控）
├── knowledge/           aqi_rules.yaml（13 條規則，官方原文與來源）
├── src/airwise/         agent、decision、output、tools、forecast、rules、rag
├── tests/               pytest 測試（54 項）
├── eval/                run_e1/e2/e3.py、build_qa_set.py（50 題）、e3_scenarios.jsonl、results/
├── app/                 Streamlit 介面
└── docs/                專題文件（索引見 docs/README.md）
    ├── proposal/        期末專題提案（PDF + LaTeX 原始檔）
    ├── paper/           IEEE Transactions 格式論文草稿
    ├── presentation/    期末簡報與 Demo 影片大綱
    ├── research/        研究論述：證據、預期貢獻、摘要
    └── az-sop-review/   依規範與 A–Z SOP 的檢核文件與資訊圖表
```

## Demo

- Demo 影片（YouTube，約 14.5 分鐘）：https://youtu.be/iahm949IlNc ——旁白為 AI 語音，介面示範段落使用模擬測站資料。
- Demo site（GitHub Pages，需在 repo Settings → Pages 啟用 `main` 分支的 `/docs`）：https://l34f-yeah.github.io/AIoT_Team15_AirWise/
- 介面截圖：[回答](docs/assets/shot_answer.png)、[Evidence](docs/assets/shot_evidence.png)、[拒答](docs/assets/shot_refuse.png)
- 簡報（pptx）與影片大綱見 [docs/presentation/](docs/presentation/)；影片產生流程見 [demo/README.md](demo/README.md)。

## 免責聲明

AirWise 提供的是依公開資料與官方指引產生的一般性建議，不能取代醫療專業意見。
