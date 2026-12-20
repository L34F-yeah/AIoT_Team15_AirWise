# Data

大型原始檔不進版控（`data/raw/` 已在 .gitignore），用腳本重現：

```bash
python data/download.py                          # 西屯、忠明、大里，兩個資料集，約 8 分鐘
python data/download.py --stations 豐原 沙鹿    # 其他測站
python data/download.py --datasets aqx_p_488    # 只下載官方逐時 AQI
```

| 產出（`data/raw/`） | 來源 | 內容 |
| --- | --- | --- |
| `aqx_p_488_<測站>.csv`、`aqi_<測站>.csv` | 環境部 aqx_p_488 | 原始資料列；轉成連續逐時表的官方 AQI 與污染物平均值（預測目標） |
| `aqx_p_15_<測站>.csv`、`hourly_<測站>.csv` | 環境部 aqx_p_15 | 原始資料列；轉成連續逐時表的污染物濃度與氣象觀測（預測特徵） |

重要事實（詳見 DESIGN.md §5）：環境部 API 的 `year_month` 參數無效，歷史資料靠測站篩選加翻頁取得；
aqx_p_15 的 `monitorvalueHH` 對應 (HH+1):00，轉換已處理。
