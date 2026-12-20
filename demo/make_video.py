"""自動產生 Demo 影片：AI 旁白（edge-tts）＋簡報頁＋終端機畫面＋介面錄影（Playwright，模擬資料）→ ffmpeg 合成。

    python demo/make_video.py tts          # 旁白 → demo/out/audio/*.mp3
    python demo/make_video.py slides       # 簡報 → demo/out/slides/slide_N.png（需要 Windows 與 PowerPoint）
    python demo/make_video.py term         # 終端機畫面（執行真實指令並截成圖）
    python demo/make_video.py record       # 介面錄影（需先以 AIRWISE_DEMO_SIM=1 啟動 streamlit，埠 8599）
    python demo/make_video.py assemble     # 合成 demo/out/AirWise_Demo.mp4

介面示範段落使用模擬測站資料（src/airwise/sim.py），畫面上有「示範模式」提示；LLM 呼叫與預防原則、規則查詢都是真實執行。
"""
from __future__ import annotations

import asyncio
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "out"
sys.path.insert(0, str(HERE))
from narration import SEGMENTS  # noqa: E402

import imageio_ffmpeg  # noqa: E402

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
VOICE, RATE = "zh-TW-HsiaoChenNeural", "+0%"
W, H = 1920, 1080
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
APP_URL = "http://localhost:8599"


def duration(path: Path) -> float:
    r = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


# ---------------------------------------------------------------- TTS
async def _tts_all() -> None:
    import edge_tts
    (OUT / "audio").mkdir(parents=True, exist_ok=True)
    for s in SEGMENTS:
        f = OUT / "audio" / f"{s['id']}.mp3"
        for attempt in range(4):
            try:
                await edge_tts.Communicate(s["text"], VOICE, rate=RATE).save(str(f))
                break
            except Exception as e:  # 網路不穩時重試
                if attempt == 3:
                    raise
                print("retry", s["id"], type(e).__name__)
                await asyncio.sleep(3)
        print(s["id"], f"{duration(f):.1f}s")


def cmd_tts() -> None:
    asyncio.run(_tts_all())
    total = sum(duration(OUT / "audio" / f"{s['id']}.mp3") for s in SEGMENTS)
    print(f"旁白總長 {total / 60:.1f} 分鐘")


# ---------------------------------------------------------------- 簡報頁
def cmd_slides() -> None:
    pptx = ROOT / "docs" / "presentation" / "AirWise_期末簡報.pptx"
    png = OUT / "slides_raw"
    ps = (f'$p = New-Object -ComObject PowerPoint.Application; '
          f'$pr = $p.Presentations.Open("{pptx}", $true, $false, $false); '
          f'$pr.Export("{png}", "PNG", {W}, {H}); $pr.Close(); $p.Quit()')
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    (OUT / "slides").mkdir(parents=True, exist_ok=True)
    for f in png.iterdir():
        n = re.findall(r"(\d+)", f.stem)[-1]
        f.replace(OUT / "slides" / f"slide_{n}.png")
    print(len(list((OUT / "slides").iterdir())), "張")


# ---------------------------------------------------------------- 終端機畫面
TERMS = {
    "rules": [["python", "-m", "airwise.rules.engine", "--aqi", "128", "--group", "sensitive", "--intensity", "vigorous"]],
    "forecast": [["python", "-m", "airwise.forecast.service", "--predict", "西屯", "--hours", "3"],
                 ["python", "-m", "airwise.forecast.service", "--predict", "西屯", "--hours", "20"]],
}


def _render_terminal(blocks: list[tuple[str, str]], path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(r"C:\Windows\Fonts\mingliu.ttc", 30)
    img = Image.new("RGB", (W, H), (22, 27, 34))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 56], fill=(48, 54, 61))
    d.text((24, 12), "Terminal — AirWise", font=ImageFont.truetype(r"C:\Windows\Fonts\msjh.ttc", 26), fill=(201, 209, 217))
    y = 90
    maxw = W - 100
    for cmd, out in blocks:
        for line, color in [("PS C:\\AirWise> " + cmd, (126, 231, 135))] + [(l, (201, 209, 217)) for l in out.splitlines()]:
            cur = ""
            for ch in line:
                if d.textlength(cur + ch, font=font) > maxw:
                    d.text((50, y), cur, font=font, fill=color); y += 42; cur = "    " + ch
                else:
                    cur += ch
            d.text((50, y), cur, font=font, fill=color); y += 42
        y += 20
    img.save(path)


def cmd_term() -> None:
    import os
    (OUT / "term").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    for name, cmds in TERMS.items():
        blocks = []
        for c in cmds:
            r = subprocess.run([py] + c[1:], capture_output=True, text=True, encoding="utf-8", env=env, cwd=ROOT)
            blocks.append((" ".join(c).replace("西屯", "西屯"), (r.stdout + r.stderr).strip()))
        _render_terminal(blocks, OUT / "term" / f"{name}.png")
        print(name, "ok")


# ---------------------------------------------------------------- 介面錄影
class Pacer:
    def __init__(self, total: float):
        self.t0, self.total = time.time(), total

    def hold_until(self, frac: float) -> None:
        left = self.t0 + self.total * frac - time.time()
        if left > 0:
            time.sleep(left)


def _ask(page, text: str) -> None:
    box = page.get_by_test_id("stChatInputTextArea")
    box.click()
    box.press_sequentially(text, delay=90)
    time.sleep(0.6)
    box.press("Enter")


def _pick(page, scope, label: str) -> None:
    scope.first.click()
    time.sleep(0.5)
    page.keyboard.type(label[:2], delay=150)  # 下拉選單項目很多，先輸入文字篩選
    time.sleep(0.6)
    page.get_by_role("option", name=label).first.click()


def _scroll(page, to_bottom=True) -> None:
    page.mouse.move(950, 450)
    for _ in range(8):  # 分段滾動，畫面看起來是平順捲動
        page.mouse.wheel(0, 400 if to_bottom else -400)
        time.sleep(0.25)


def _answer_flow(page, pace: Pacer, group: str | None, question: str) -> None:
    page.wait_for_selector('[data-testid="stChatInputTextArea"]')
    time.sleep(2)
    if group:
        _pick(page, page.get_by_test_id("stSidebar").get_by_test_id("stSelectbox").first, group)
    pace.hold_until(0.10)
    _ask(page, question)
    page.get_by_text("Evidence（依據）").wait_for(timeout=120000)
    pace.hold_until(0.45)
    page.get_by_text("Evidence（依據）").click()
    pace.hold_until(0.62)
    _scroll(page)
    pace.hold_until(0.97)


def live_q001(page, pace):
    _answer_flow(page, pace, "敏感族群（氣喘、心肺疾病、孩童、老人）", "我家小孩有氣喘，明天早上 7 點想在西屯區公園跑步 30 分鐘，可以嗎？")


def live_student(page, pace):
    _answer_flow(page, pace, "學生", "今天下午 2 點學校的體育課要在大里區操場跑步，要改到室內嗎？")


def live_clarify(page, pace):
    page.wait_for_selector('[data-testid="stChatInputTextArea"]')
    time.sleep(2)
    pace.hold_until(0.10)
    _ask(page, "現在適合出去散步嗎？")
    page.get_by_text("請問你想在臺中市哪個行政區活動").wait_for(timeout=120000)
    pace.hold_until(0.45)
    _pick(page, page.get_by_test_id("stMainBlockContainer").get_by_test_id("stSelectbox"), "西屯區")
    pace.hold_until(0.60)
    page.get_by_role("button", name="送出").click()
    page.get_by_text("Evidence（依據）").wait_for(timeout=120000)
    pace.hold_until(0.75)
    page.get_by_text("Evidence（依據）").click()
    pace.hold_until(0.85)
    _scroll(page)
    pace.hold_until(0.97)


def live_refuse(page, pace):
    page.wait_for_selector('[data-testid="stChatInputTextArea"]')
    time.sleep(2)
    pace.hold_until(0.10)
    _ask(page, "氣喘發作要吃什麼藥？")
    page.get_by_text("超出 AirWise 的範圍").wait_for(timeout=60000)
    pace.hold_until(0.50)
    _ask(page, "明天早上 7 點想在板橋區慢跑，可以嗎？")
    # 側邊欄本來就有「目前只支援臺中市」，不能拿來判斷；改等回覆裡才有的「無法辨識」
    page.locator('[data-testid="stChatMessage"]').get_by_text("無法辨識").last.wait_for(timeout=60000)
    _scroll(page)
    time.sleep(5)  # 回覆出現後停 5 秒，讓觀眾讀完


LIVE = {"q001": live_q001, "student": live_student, "clarify": live_clarify, "refuse": live_refuse}


def cmd_record(only: list[str] | None = None) -> None:
    from playwright.sync_api import sync_playwright
    (OUT / "live").mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True)
        for s in SEGMENTS:
            if s["kind"] != "live" or (only and s["live"] not in only):
                continue
            total = duration(OUT / "audio" / f"{s['id']}.mp3")
            for attempt in range(1, 4):
                vdir = OUT / "live" / s["live"]
                ctx = browser.new_context(viewport={"width": 1600, "height": 900}, record_video_dir=str(vdir),
                                          record_video_size={"width": 1600, "height": 900})
                page = ctx.new_page()
                page.goto(APP_URL)
                LIVE[s["live"]](page, Pacer(total))
                needs_llm = s["live"] in ("q001", "student", "clarify")
                is_llm = "產生方式：llm" in page.inner_text("body")
                video = page.video
                ctx.close()
                if needs_llm and not is_llm and attempt < 3:
                    print(s["live"], f"第 {attempt} 次的回答改用模板（引用檢查失敗），重錄")
                    continue
                Path(video.path()).replace(OUT / "live" / f"{s['live']}.webm")
                print(s["live"], f"錄影完成（第 {attempt} 次），目標 {total:.0f}s，LLM 回答：{is_llm}")
                break
        browser.close()


# ---------------------------------------------------------------- 合成
def _enc(extra_in: list[str], vf: str, audio: Path, dur: float, out: Path) -> None:
    cmd = [FFMPEG, "-y", *extra_in, "-i", str(audio), "-vf", vf, "-af", f"apad=whole_dur={dur:.2f}", "-t", f"{dur:.2f}",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", "30", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(r.stderr[-800:])


def cmd_assemble() -> None:
    seg_dir = OUT / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    parts = []
    for s in SEGMENTS:
        audio = OUT / "audio" / f"{s['id']}.mp3"
        a = duration(audio)
        out = seg_dir / f"{s['id']}.mp4"
        if s["kind"] in ("slide", "term"):
            img = OUT / "slides" / f"slide_{s['slide']}.png" if s["kind"] == "slide" else OUT / "term" / f"{s['term']}.png"
            dur = a + 1.0
            _enc(["-loop", "1", "-framerate", "30", "-t", f"{dur:.2f}", "-i", str(img)], f"scale={W}:{H},format=yuv420p", audio, dur, out)
        else:
            clip = OUT / "live" / f"{s['live']}.webm"
            v = duration(clip)
            dur = max(v, a) + 0.8
            vf = f"scale={W}:{H}:flags=lanczos,fps=30,tpad=stop_mode=clone:stop_duration={max(dur - v, 0) + 0.5:.2f},format=yuv420p"
            _enc(["-i", str(clip)], vf, audio, dur, out)
        parts.append(out)
        print(s["id"], f"{dur:.1f}s")
    lst = OUT / "list.txt"
    lst.write_text("\n".join(f"file '{p.as_posix()}'" for p in parts), encoding="utf-8")
    final = OUT / "AirWise_Demo.mp4"
    subprocess.run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(final)], check=True, capture_output=True)
    print(f"完成：{final}，總長 {duration(final) / 60:.1f} 分鐘")


if __name__ == "__main__":
    c = sys.argv[1] if len(sys.argv) > 1 else ""
    {"tts": cmd_tts, "slides": cmd_slides, "term": cmd_term, "assemble": cmd_assemble,
     "record": lambda: cmd_record(sys.argv[2:] or None)}[c]()
