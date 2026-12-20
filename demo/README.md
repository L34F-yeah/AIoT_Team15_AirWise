# Demo 影片自動產生

`make_video.py` 把「AI 旁白＋簡報頁＋終端機畫面＋介面錄影」合成一支影片（約 14.5 分鐘）。旁白稿在 `narration.py`。

```bash
pip install edge-tts playwright imageio-ffmpeg pillow   # 另需 Microsoft Edge 與（簡報頁）PowerPoint
python -m playwright install ffmpeg
python demo/make_video.py tts          # 旁白（edge-tts，zh-TW-HsiaoChenNeural）
python demo/make_video.py slides       # 匯出簡報頁（Windows + PowerPoint）
python demo/make_video.py term         # 終端機畫面（執行真實指令）
# 另一個終端機：以示範模式啟動介面
#   PowerShell: $env:AIRWISE_DEMO_SIM="1"; $env:PYTHONPATH="src"; streamlit run app/main.py --server.port 8599 --server.headless true
python demo/make_video.py record       # 介面錄影（Playwright 操作 Edge）
python demo/make_video.py assemble     # 輸出 demo/out/AirWise_Demo.mp4（不進版控）
```

- 介面示範使用**模擬測站資料**（`src/airwise/sim.py`，固定時間 2026-12-17 09:00），畫面上有「示範模式」提示；LLM、預防原則、規則查詢、引用檢查都是真實執行。
- 終端機段落（規則引擎、預測服務）是執行當下的真實輸出。
- 旁白為 AI 語音；改簡報或旁白後重跑對應步驟即可。簡報頁序號對應 `narration.py` 的 `slide=`。
