"""把論文 Markdown 稿排成 IEEE 會議雙欄格式的 Word（.docx），並可用 Word 匯出 PDF。

    python docs/paper/build_docx.py            # → docs/paper/AirWise_conference_paper.docx
    python docs/paper/build_docx.py --pdf      # 另外用 Word（Windows）匯出 PDF

只支援這份稿用到的 Markdown 子集（標題、段落、清單、表格、程式區塊、$$ 公式、行內 **粗體** *斜體* `code` $math$）。
公式以 matplotlib mathtext 轉成圖片；行內數學轉成 Unicode 與上下標。
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

HERE = Path(__file__).resolve().parent
SRC = HERE / "AirWise_IEEE_Transactions_draft.md"
OUT = HERE / "AirWise_conference_paper.docx"
ASSET = Path(tempfile.mkdtemp(prefix="airwise_paper_"))
FONT, CJK = "Times New Roman", "Microsoft JhengHei"
COL_W = 3.4  # 欄寬（英吋）

SYM = {r"\alpha": "α", r"\ge": "≥", r"\le": "≤", r"\in": "∈", r"\dots": "…", r"\lceil": "⌈", r"\rceil": "⌉",
       r"\Rightarrow": "⇒", r"\max": "max", r"\min": "min", r"\times": "×", r"\kappa": "κ", r"\tau": "τ",
       r"\mu": "μ", r"\,": "\u2009", r"\ ": " ", r"\{": "{", r"\}": "}", r"\mid": "|", r"\subseteq": "⊆",
       r"\cdot": "·", r"\le ": "≤ ", r"\ge ": "≥ "}


# ------------------------------------------------------------ 行內數學 → (文字, 'n'|'sub'|'sup', italic)
def _group(s: str, i: int) -> tuple[str, int]:
    """讀取 {...} 或單一字元，回傳(內容, 下一個位置)。"""
    if i < len(s) and s[i] == "{":
        d, j = 1, i + 1
        while j < len(s) and d:
            d += {"{": 1, "}": -1}.get(s[j], 0)
            j += 1
        return s[i + 1:j - 1], j
    return s[i:i + 1], i + 1


def math_runs(m: str, mode: str = "n") -> list[tuple[str, str, bool]]:
    out: list[tuple[str, str, bool]] = []
    i = 0
    while i < len(m):
        c = m[i]
        if c == "\\":
            mm = re.match(r"\\(hat|mathbf|mathrm|text)\{", m[i:])
            if mm:
                inner, j = _group(m, i + len(mm.group(0)) - 1)
                name = mm.group(1)
                if name == "hat":
                    out.extend((t + "\u0302" if k == 0 else t, md, it) for k, (t, md, it) in
                               enumerate(math_runs(inner, mode)))
                else:
                    out.extend((t, md, False) for t, md, _ in math_runs(inner, mode))
                i = j
                continue
            mm = re.match(r"\\[A-Za-z]+|\\.", m[i:])
            tok = mm.group(0)
            out.append((SYM.get(tok, tok[1:] if tok[1:].isalpha() else tok), mode, False))
            i += len(tok)
        elif c in "_^":
            g, j = _group(m, i + 1)
            out.extend(math_runs(g, "sub" if c == "_" else "sup"))
            i = j
        elif c in "{}":
            i += 1
        else:
            out.append((c, mode, c.isalpha()))
            i += 1
    return out


# ------------------------------------------------------------ 公式圖片
def _tex(s: str) -> str:
    s = re.sub(r"\\tag\{[^}]*\}", "", s)
    s = re.sub(r"\\text\{\s*([^}]*?)\s*\}", lambda m: r"\mathrm{" + m.group(1).replace(" ", r"\ ") + "}", s)
    s = s.replace(r"\big", "").replace(r"\Big", "").replace(r"\arg\min", r"\mathrm{arg\,min}").replace(r"\;", r"\ ")
    s = re.sub(r"\\ge(?![a-z])", r"\\geq", s)
    s = re.sub(r"\\le(?![a-z])", r"\\leq", s)
    return " ".join(s.split())


def eq_image(tex: str, idx: int) -> Path:
    path = ASSET / f"eq{idx}.png"
    if "cases" in tex:  # L* = { L(ŷ+q), g = sensitive ; L(ŷ), otherwise }
        fig = plt.figure(figsize=(3.0, 0.62))
        fig.text(0.02, 0.5, r"$L^{*}\;=$", fontsize=11, va="center")
        fig.text(0.19, 0.5, "{", fontsize=34, va="center")
        fig.text(0.27, 0.70, r"$L(\hat{y}+q),\quad g=\mathrm{sensitive},$", fontsize=10.5, va="center")
        fig.text(0.27, 0.27, r"$L(\hat{y}),\quad \mathrm{otherwise}.$", fontsize=10.5, va="center")
        fig.savefig(path, dpi=300, pad_inches=0.04)
    else:
        parts = [p.strip().rstrip(",") for p in re.split(r"\\quad", _tex(tex))] if len(tex) > 110 else [_tex(tex)]
        n = len(parts)
        fig = plt.figure(figsize=(3.4, 0.28 * n))
        for k, part in enumerate(parts):
            fig.text(0.0, 1 - (k + 0.5) / n, f"${part}$" + ("," if k < n - 1 else ""), fontsize=10.5, va="center")
        fig.savefig(path, dpi=300, bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)
    return path


def fig1_image() -> Path:
    path = ASSET / "fig1.png"
    fig, ax = plt.subplots(figsize=(3.4, 2.55))
    ax.set_ylim(0, 8.3)
    ax.axis("off")
    boxes = {  # 編號: (x, y, 文字)
        1: (0.1, 6.6, "① User\nScenario"), 2: (3.6, 6.6, "② Query +\nProfile"), 3: (7.1, 6.6, "③ Planner\nAgent (LLM)"),
        4: (0.1, 3.7, "④ Data\nAcquisition"), 5: (3.6, 3.7, "⑤ Analytics\nEngine"), 6: (7.1, 3.7, "⑥ Domain\nKnowledge"),
        7: (3.6, 0.8, "⑦ Decision"), 8: (7.1, 0.8, "⑧ Output &\nInteraction"),
    }
    w, h = 2.8, 1.5
    for k, (x, y, t) in boxes.items():
        ax.add_patch(plt.Rectangle((x, y), w, h, fc="#eaf4f6", ec="#0b4f5c", lw=0.8))
        ax.text(x + w / 2, y + h / 2, t, ha="center", va="center", fontsize=6.2)

    def arrow(a, b, ls="-"):
        ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle="-|>", lw=0.7, color="#333", shrinkA=0, shrinkB=0, ls=ls))
    arrow((2.9, 7.35), (3.6, 7.35)); arrow((6.4, 7.35), (7.1, 7.35))      # ①→②→③
    ax.plot([8.5, 8.5], [6.6, 6.1], color="#333", lw=0.7)                    # ③ 以工具呼叫取用 ④⑤⑥
    ax.plot([1.5, 8.5], [6.1, 6.1], color="#333", lw=0.7, ls="--")
    for x in (1.5, 5.0, 8.5):
        arrow((x, 6.1), (x, 5.2), "--")
    arrow((7.1, 4.2), (6.4, 2.3)); arrow((5.0, 3.7), (5.0, 2.3))           # ⑥→⑦、⑤→⑦
    arrow((2.9, 4.45), (3.6, 4.45)); arrow((6.4, 1.55), (7.1, 1.55))       # ④→⑤、⑦→⑧
    ax.plot([8.5, 8.5, -0.15, -0.15], [0.8, 0.15, 0.15, 7.35], color="#333", lw=0.7)  # ⑧→①
    arrow((-0.15, 7.35), (0.1, 7.35))
    ax.set_xlim(-0.4, 10)
    ax.text(8.4, 5.75, "tool calls", fontsize=5, ha="right", color="#555", style="italic")
    fig.savefig(path, dpi=300, bbox_inches="tight", pad_inches=0.03)
    plt.close(fig)
    return path


# ------------------------------------------------------------ docx 輔助
def set_run_font(run, size=None, bold=None, italic=None, name=FONT, sub=None, sup=None):
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.append(rf)
    rf.set(qn("w:ascii"), name); rf.set(qn("w:hAnsi"), name); rf.set(qn("w:eastAsia"), CJK)
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if sub:
        run.font.subscript = True
    if sup:
        run.font.superscript = True


def add_inline(par, text: str, size=10, bold=False, italic=False, mono_name="Courier New"):
    """解析 **粗體** *斜體* `code` $math$ 並加入 run。"""
    pos = 0
    pat = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\$([^$]+)\$|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")
    for m in pat.finditer(text):
        if m.start() > pos:
            set_run_font(par.add_run(text[pos:m.start()]), size, bold, italic)
        if m.group(1) is not None:
            add_inline(par, m.group(1), size, True, italic)
        elif m.group(2) is not None:
            set_run_font(par.add_run(m.group(2)), size - 1, bold, italic, name=mono_name)
        elif m.group(3) is not None:
            for t, md, it in math_runs(m.group(3)):
                set_run_font(par.add_run(t), size, bold, italic or it, sub=md == "sub", sup=md == "sup")
        else:
            add_inline(par, m.group(4), size, bold, True)
        pos = m.end()
    if pos < len(text):
        set_run_font(par.add_run(text[pos:]), size, bold, italic)


def fmt(par, align=WD_ALIGN_PARAGRAPH.JUSTIFY, before=0, after=3, indent=None, keep_next=False):
    pf = par.paragraph_format
    par.alignment = align
    pf.space_before, pf.space_after, pf.line_spacing = Pt(before), Pt(after), 1.0
    if indent is not None:
        pf.left_indent = Inches(indent)
    pf.keep_with_next = keep_next


def shade(cell, color):
    tcpr = cell._element.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), color)
    tcpr.append(shd)


def set_cols(section, n: int, space=0.25):
    sp = section._sectPr
    for e in sp.findall(qn("w:cols")):
        sp.remove(e)
    cols = OxmlElement("w:cols")
    cols.set(qn("w:num"), str(n)); cols.set(qn("w:space"), str(int(space * 1440)))
    sp.append(cols)


def add_table(doc, rows: list[list[str]], aligns: list[str]):
    n = len(rows[0])
    t = doc.add_table(rows=len(rows), cols=n)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    size = 6.5 if n >= 5 else 7.5
    t.autofit = False
    first = 0.65 if n >= 6 else (0.8 if n >= 5 else 0.7)
    widths = [first] + [(COL_W + 0.1 - first) / (n - 1)] * (n - 1)
    for r, row in enumerate(rows):
        for c, txt in enumerate(row):
            cell = t.cell(r, c)
            cell.width = Inches(widths[c])
            p = cell.paragraphs[0]
            fmt(p, WD_ALIGN_PARAGRAPH.LEFT if aligns[c] == "l" else WD_ALIGN_PARAGRAPH.CENTER, 0, 0)
            add_inline(p, txt, size, bold=(r == 0))
            if r == 0:
                shade(cell, "E7EEF1")
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


# ------------------------------------------------------------ 主流程
def build(src: Path = SRC, out: Path = OUT) -> None:
    lines = src.read_text(encoding="utf-8").splitlines()
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.75)
    sec.top_margin, sec.bottom_margin = Inches(0.75), Inches(0.9)
    st = doc.styles["Normal"]
    st.font.name, st.font.size = FONT, Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), CJK)

    i, eq_n, in_body = 0, 0, False
    pending_alg = False
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s or s == "---":
            i += 1
            continue
        # ---- 標題
        if s.startswith("# "):
            p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 0, 8)
            add_inline(p, s[2:], 20, bold=True)
        elif s.startswith("## "):
            if not in_body:
                in_body = True
                ns = doc.add_section(WD_SECTION.CONTINUOUS)
                set_cols(ns, 2)
            name = s[3:]
            if name == "References":
                name = "REFERENCES"
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 8, 3, keep_next=True)
                add_inline(p, name, 10)
            else:
                m = re.match(r"([IVX]+)\. (.+)", name)
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 8, 3, keep_next=True)
                add_inline(p, f"{m[1]}. {m[2].upper()}", 10)
            for r in p.runs:
                r.font.small_caps = False
        elif s.startswith("### "):
            p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.LEFT, 4, 2, keep_next=True)
            add_inline(p, s[4:], 10, italic=True)
        # ---- 摘要與索引詞（原稿的粗斜體混排，特殊處理）
        elif s.startswith("***Abstract*"):
            body = s[len("***Abstract*—"):].rstrip("*")
            p = doc.add_paragraph(); fmt(p, before=4, after=2)
            p.paragraph_format.left_indent = p.paragraph_format.right_indent = Inches(0.35)
            set_run_font(p.add_run("Abstract—"), 9, True, True)
            add_inline(p, body, 9, bold=True)
        elif s.startswith("***Index Terms*"):
            body = s[len("***Index Terms*—"):].rstrip("*")
            p = doc.add_paragraph(); fmt(p, before=2, after=6)
            p.paragraph_format.left_indent = p.paragraph_format.right_indent = Inches(0.35)
            set_run_font(p.add_run("Index Terms—"), 9, True, True)
            add_inline(p, body, 9, bold=True)
        # ---- 引用區塊
        elif s.startswith(">"):
            p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 4)
            add_inline(p, s.lstrip("> "), 8, italic=True)
        # ---- 程式區塊（圖 1 或演算法）
        elif s.startswith("```"):
            j = i + 1
            block = []
            while not lines[j].strip().startswith("```"):
                block.append(lines[j]); j += 1
            i = j
            if any("①" in b for b in block):
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 2, 2, keep_next=True)
                p.add_run().add_picture(str(fig1_image()), width=Inches(COL_W))
            else:
                t = doc.add_table(rows=1, cols=1); t.style = "Table Grid"; t.alignment = WD_TABLE_ALIGNMENT.CENTER
                cell = t.cell(0, 0); shade(cell, "F5F7F8")
                cell.paragraphs[0]._element.getparent().remove(cell.paragraphs[0]._element)
                for b in block:
                    p = cell.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.LEFT, 0, 0)
                    set_run_font(p.add_run(b), 5.8, name="Courier New")
                doc.add_paragraph().paragraph_format.space_after = Pt(2)
        # ---- 顯示公式
        elif s.startswith("$$"):
            j = i + 1
            block = []
            while not lines[j].strip().startswith("$$"):
                block.append(lines[j]); j += 1
            i = j
            tex = " ".join(b.strip() for b in block)
            num = re.search(r"\\tag\{(\d+)\}", tex)
            eq_n += 1
            p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.LEFT, 2, 4)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(COL_W / 2), WD_TAB_ALIGNMENT.CENTER)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(COL_W), WD_TAB_ALIGNMENT.RIGHT)
            p.add_run("\t")
            img = eq_image(tex, eq_n)
            from PIL import Image
            wpx, _ = Image.open(img).size
            width = min(wpx / 300, COL_W - 0.45)
            p.add_run().add_picture(str(img), width=Inches(width))
            set_run_font(p.add_run(f"\t({num[1]})" if num else ""), 10)
        # ---- 表格
        elif s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(cells); i += 1
            aligns = ["c" if c.startswith(":") and c.endswith(":") else "l" for c in rows[1]]
            add_table(doc, [rows[0]] + rows[2:], aligns)
            continue
        # ---- 清單
        elif re.match(r"(- |\d+\. )", s):
            m = re.match(r"(- |(\d+)\. )", s)
            p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 2, indent=0.2)
            p.paragraph_format.first_line_indent = Inches(-0.2)
            label = "•\t" if m.group(1) == "- " else f"{m.group(2)}.\t"
            set_run_font(p.add_run(label), 10)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(0.2))
            add_inline(p, s[m.end():], 10)
        # ---- 參考文獻
        elif re.match(r"\[\d+\] ", s):
            p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 2, indent=0.3)
            p.paragraph_format.first_line_indent = Inches(-0.3)
            add_inline(p, s, 8)
        # ---- 表格標題、圖說、一般段落
        else:
            if s.startswith("**TABLE") and i + 1 < len(lines) and lines[i + 1].strip().startswith("**"):
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 4, 0, keep_next=True)
                add_inline(p, s.strip("*"), 8, bold=False)
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 0, 3, keep_next=True)
                add_inline(p, lines[i + 1].strip().strip("*"), 8)
                i += 2
                continue
            if s.startswith("*Fig."):
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 0, 5)
                add_inline(p, s.strip("*"), 8)
            elif not in_body:  # 作者與單位
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 0, 3)
                add_inline(p, s, 11 if s.startswith("**") else 10)
            else:
                p = doc.add_paragraph(); fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 4)
                p.paragraph_format.first_line_indent = Inches(0.0)
                add_inline(p, s, 10)
        i += 1

    # 頁尾頁碼
    for sct in doc.sections:
        fp = sct.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if not fp.runs:
            r = fp.add_run()
            for tag, txt in (("begin", None), (None, "PAGE"), ("end", None)):
                if tag:
                    e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), tag)
                else:
                    e = OxmlElement("w:instrText"); e.set(qn("xml:space"), "preserve"); e.text = txt
                r._r.append(e)
            set_run_font(r, 8)
    doc.save(out)
    print("已輸出", out)


def to_pdf(docx: Path) -> Path:
    pdf = docx.with_suffix(".pdf")
    ps = (f'$w = New-Object -ComObject Word.Application; $w.Visible = $false; '
          f'$d = $w.Documents.Open("{docx}"); $d.ExportAsFixedFormat("{pdf}", 17); '
          f'Write-Output ("pages=" + $d.ComputeStatistics(2)); $d.Close($false); $w.Quit()')
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(r.stdout.strip(), r.stderr.strip()[:300])
    return pdf


if __name__ == "__main__":
    build()
    if "--pdf" in sys.argv:
        to_pdf(OUT)
