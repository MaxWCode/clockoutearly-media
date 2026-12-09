#!/usr/bin/env python3
"""Render carousel posts from content/posts/*.json into PNG slides.

Usage:
    python3 render.py            # render every post
    python3 render.py 01 04      # render only posts whose id starts with these

Each post renders to renders/<id>/NN.jpg plus renders/<id>/caption.txt.
Uses the installed Google Chrome in headless mode, plus Pillow.
"""
import html
import os
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
OUT = ROOT / "renders"
FONTS = ROOT / "assets" / "fonts"

# 4:5 portrait. Instagram's publishing API (used for automatic posting)
# only accepts up to 4:5, so we don't use 3:4 here.
W, H = 1080, 1350

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]


def find_chrome():
    for c in CHROME_CANDIDATES:
        if c and Path(c).exists():
            return c
    sys.exit("Google Chrome not found. Install it, or edit CHROME_CANDIDATES in render.py.")


def rich(text):
    """Escape text, then turn **word** into a highlighted span and newlines into breaks."""
    t = html.escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r'<span class="hl">\1</span>', t)
    return t.replace("\n", "<br>")


CSS = """
@font-face { font-family: Inter; src: url('FONTS/Inter.ttf'); font-weight: 100 900; }
@font-face { font-family: Mono; src: url('FONTS/JetBrainsMono.ttf'); font-weight: 100 800; }
:root { --bg: BG; --fg: FG; --hl: HL; --dim: rgba(245,245,240,.55); --panel: #18181C; }
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: Wpx; height: Hpx; background: var(--bg); color: var(--fg);
  font-family: Inter, sans-serif; -webkit-font-smoothing: antialiased; overflow: hidden; }
.slide { position: relative; width: 100%; height: 100%; padding: 96px 92px 150px; display: flex;
  flex-direction: column; justify-content: center; }
.fit { overflow: hidden; display: flex; flex-direction: column; justify-content: center; max-height: 100%; }
.hl { color: var(--hl); }
.label { font-size: 30px; font-weight: 700; letter-spacing: .14em; text-transform: uppercase;
  color: var(--hl); margin-bottom: 36px; }
.cover h1 { font-size: 104px; line-height: 1.04; font-weight: 800; letter-spacing: -.035em; }
.cover .sub { margin-top: 44px; font-size: 38px; color: var(--dim); font-weight: 500; }
.text p { font-size: 64px; line-height: 1.18; font-weight: 700; letter-spacing: -.02em; }
.text .small { margin-top: 36px; font-size: 38px; line-height: 1.35; font-weight: 500; color: var(--dim); letter-spacing: 0; }
.box { background: var(--panel); border: 2px solid #2A2A30; border-radius: 28px; padding: 48px 52px; }
.prompt pre { font-family: Mono, monospace; font-size: 36px; line-height: 1.45; white-space: pre-wrap;
  word-wrap: break-word; color: var(--fg); }
.prompt .hint { margin-top: 32px; font-size: 32px; color: var(--dim); font-weight: 500; }
.output .body { font-size: 36px; line-height: 1.42; font-weight: 500; }
.output .src { margin-top: 28px; font-size: 26px; color: var(--dim); }
table { width: 100%; border-collapse: collapse; font-size: 30px; line-height: 1.3; }
th { text-align: left; color: var(--hl); font-weight: 700; padding: 0 14px 18px 0; border-bottom: 2px solid #2A2A30; }
td { padding: 18px 14px 18px 0; border-bottom: 1px solid #26262B; vertical-align: top; font-weight: 500; }
td.unclear { color: #FF7A59; font-weight: 700; }
.cta h2 { font-size: 88px; line-height: 1.08; font-weight: 800; letter-spacing: -.03em; }
.cta .sub { margin-top: 44px; font-size: 40px; color: var(--dim); font-weight: 500; }
.footer { position: absolute; left: 92px; right: 92px; bottom: 64px; display: flex;
  justify-content: space-between; align-items: center; font-size: 28px; font-weight: 600; color: var(--dim); }
.footer .handle::before { content: ''; display: inline-block; width: 18px; height: 18px; border-radius: 50%;
  background: var(--hl); margin-right: 14px; vertical-align: 1px; }
.swipe { color: var(--hl); }
"""

# Shrinks every font size inside .fit until the content fits the slide.
FIT_JS = """
document.fonts.ready.then(() => {
  const f = document.querySelector('.fit');
  if (!f) return;
  const slide = document.querySelector('.slide');
  const cs = getComputedStyle(slide);
  const avail = slide.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
  const els = [f, ...f.querySelectorAll('*')];
  const base = els.map(e => parseFloat(getComputedStyle(e).fontSize));
  let scale = 1;
  while (f.scrollHeight > avail && scale > 0.4) {
    scale -= 0.03;
    els.forEach((e, i) => e.style.fontSize = (base[i] * scale) + 'px');
  }
  document.body.dataset.fitted = scale.toFixed(2);
});
"""


def slide_inner(s):
    kind = s["type"]
    label = f'<div class="label">{rich(s["label"])}</div>' if s.get("label") else ""
    if kind == "cover":
        sub = f'<div class="sub">{rich(s["sub"])}</div>' if s.get("sub") else ""
        return f'<div class="fit cover"><h1>{rich(s["title"])}</h1>{sub}</div>'
    if kind == "text":
        small = f'<div class="small">{rich(s["small"])}</div>' if s.get("small") else ""
        return f'<div class="fit text">{label}<p>{rich(s["body"])}</p>{small}</div>'
    if kind == "prompt":
        hint = f'<div class="hint">{rich(s["hint"])}</div>' if s.get("hint") else ""
        return (f'<div class="fit prompt">{label or "<div class=label>Copy this prompt</div>"}'
                f'<div class="box"><pre>{html.escape(s["code"])}</pre></div>{hint}</div>')
    if kind == "output":
        src = f'<div class="src">{rich(s["source"])}</div>' if s.get("source") else ""
        if "table" in s:
            head, *rows = s["table"]
            th = "".join(f"<th>{rich(c)}</th>" for c in head)
            trs = "".join(
                "<tr>" + "".join(
                    f'<td class="{"unclear" if c == "UNCLEAR" else ""}">{rich(c)}</td>' for c in r
                ) + "</tr>" for r in rows)
            body = f"<table><tr>{th}</tr>{trs}</table>"
        else:
            body = f'<div class="body">{rich(s["body"])}</div>'
        return f'<div class="fit output">{label}<div class="box">{body}</div>{src}</div>'
    if kind == "cta":
        sub = f'<div class="sub">{rich(s["sub"])}</div>' if s.get("sub") else ""
        return f'<div class="fit cta"><h2>{rich(s["body"])}</h2>{sub}</div>'
    raise ValueError(f"unknown slide type: {kind}")


def page(s, i, n, brand):
    css = (CSS.replace("FONTS", FONTS.as_uri()).replace("BG", brand["bg"]).replace("FG", brand["fg"])
           .replace("HL", brand["highlight"]).replace("Wpx", f"{W}px").replace("Hpx", f"{H}px"))
    right = '<span class="swipe">swipe →</span>' if i == 1 and n > 1 else f"{i}/{n}"
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{css}</style></head><body>"
            f"<div class='slide'>{slide_inner(s)}"
            f"<div class='footer'><span class='handle'>{html.escape(brand['handle'])}</span><span>{right}</span></div>"
            f"</div><script>{FIT_JS}</script></body></html>")


def render_post(path, brand, chrome):
    post = json.loads(path.read_text())
    pid = post["id"]
    dest = OUT / pid
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    slides = post["slides"]
    with tempfile.TemporaryDirectory() as tmp:
        for i, s in enumerate(slides, 1):
            h = Path(tmp) / f"{i:02d}.html"
            h.write_text(page(s, i, len(slides), brand))
            png = Path(tmp) / f"{i:02d}.png"
            subprocess.run(
                [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                 *(["--no-sandbox"] if os.environ.get("CI") else []),
                 "--force-device-scale-factor=1", f"--window-size={W},{H}",
                 "--virtual-time-budget=3000", "--allow-file-access-from-files",
                 f"--screenshot={png}", h.as_uri()],
                check=True, capture_output=True)
            # Instagram's publishing API only accepts JPEG.
            Image.open(png).convert("RGB").save(dest / f"{i:02d}.jpg", quality=93)
    (dest / "caption.txt").write_text(post["caption"].strip() + "\n")
    print(f"{pid}: {len(slides)} slides -> {dest.relative_to(ROOT)}")


def main():
    brand = json.loads((CONTENT / "brand.json").read_text())
    chrome = find_chrome()
    wanted = sys.argv[1:]
    posts = sorted((CONTENT / "posts").glob("*.json"))
    for p in posts:
        if wanted and not any(p.stem.startswith(w) for w in wanted):
            continue
        render_post(p, brand, chrome)


if __name__ == "__main__":
    main()
