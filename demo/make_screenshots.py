"""擷取 demo site 用的介面截圖（模擬資料的示範模式；需先以 AIRWISE_DEMO_SIM=1 啟動 streamlit，埠 8599）。

    python demo/make_screenshots.py   # → docs/assets/shot_*.png
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from make_video import APP_URL, EDGE, _ask, _pick, _scroll  # noqa: E402

ASSETS = HERE.parent / "docs" / "assets"


def main() -> None:
    from playwright.sync_api import sync_playwright
    ASSETS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=EDGE, headless=True)
        page = b.new_page(viewport={"width": 1400, "height": 900})
        page.goto(APP_URL)
        page.wait_for_selector('[data-testid="stChatInputTextArea"]')
        time.sleep(2)
        _pick(page, page.get_by_test_id("stSidebar").get_by_test_id("stSelectbox").first, "敏感族群（氣喘、心肺疾病、孩童、老人）")
        _ask(page, "我家小孩有氣喘，明天早上 7 點想在西屯區公園跑步 30 分鐘，可以嗎？")
        page.get_by_text("Evidence（依據）").wait_for(timeout=120000)
        time.sleep(1)
        page.screenshot(path=str(ASSETS / "shot_answer.png"))
        page.get_by_text("Evidence（依據）").click()
        time.sleep(1)
        _scroll(page)
        page.screenshot(path=str(ASSETS / "shot_evidence.png"))
        page.get_by_role("button", name="清除對話").click()
        time.sleep(1.5)
        _ask(page, "氣喘發作要吃什麼藥？")
        page.get_by_text("超出 AirWise 的範圍").wait_for(timeout=60000)
        time.sleep(1)
        page.screenshot(path=str(ASSETS / "shot_refuse.png"))
        b.close()


if __name__ == "__main__":
    main()
