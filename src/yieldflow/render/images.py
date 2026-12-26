"""Cover and promotional images (Pillow).

Deterministic vector-style artwork: no AI image model, no stock imagery, so
there is nothing to licence. Fonts: DejaVu Sans if installed (free licence
permitting commercial use), else Pillow's bundled default font.
"""
from __future__ import annotations

import hashlib
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PALETTES = [
    ("#2F5D62", "#DFEEEA", "#A7C4BC"),
    ("#5B4B8A", "#EEEAF6", "#C2B8E0"),
    ("#8A4B3B", "#F7ECE6", "#E3BBA9"),
    ("#2E4A7D", "#E7EEF8", "#AFC3E3"),
    ("#4F6F3A", "#EDF3E6", "#BFD3AE"),
]

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
]


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def palette_for(slug: str):
    idx = int(hashlib.sha256(slug.encode()).hexdigest(), 16) % len(PALETTES)
    return PALETTES[idx]


def _wrap(draw, text, font, max_width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _fit_title(draw, title, max_width, max_lines, start=96, minimum=40):
    size = start
    while size >= minimum:
        font = _font(size)
        lines = _wrap(draw, title, font, max_width)
        if len(lines) <= max_lines:
            return font, lines
        size -= 4
    font = _font(minimum)
    return font, textwrap.wrap(title, 28)[:max_lines]


def _page_mock(draw, box, accent, light):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(box, radius=18, fill="white", outline=light, width=4)
    pad = (x1 - x0) * 0.1
    line_y = y0 + pad * 1.6
    draw.rectangle((x0 + pad, y0 + pad * 0.7, x1 - pad, y0 + pad * 1.05), fill=accent)
    step = (y1 - y0 - pad * 2.2) / 9
    for _ in range(9):
        b = step * 0.42
        draw.rectangle((x0 + pad, line_y, x0 + pad + b, line_y + b), outline=accent, width=3)
        draw.line((x0 + pad + b * 1.8, line_y + b / 2, x1 - pad, line_y + b / 2), fill=light, width=5)
        line_y += step


def _save(img: Image.Image, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.png")
    img.save(tmp, "PNG", optimize=True)
    tmp.replace(path)
    return path


def render_cover(title: str, subtitle: str, store: str, slug: str, path: Path, size=(1600, 1200)) -> Path:
    accent, bg, light = palette_for(slug)
    w, h = size
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    text_w = int(w * 0.52)
    font, lines = _fit_title(d, title, text_w, 4, start=int(h * 0.08))
    y = int(h * 0.16)
    for ln in lines:
        d.text((int(w * 0.06), y), ln, font=font, fill=accent)
        y += int(font.size * 1.18)
    sub_font = _font(int(h * 0.032))
    y += int(h * 0.03)
    for ln in _wrap(d, subtitle, sub_font, text_w)[:3]:
        d.text((int(w * 0.06), y), ln, font=sub_font, fill="#39474B")
        y += int(sub_font.size * 1.35)
    tag_font = _font(int(h * 0.028))
    d.text((int(w * 0.06), int(h * 0.86)), "Printable PDF · US Letter + A4", font=tag_font, fill=accent)
    _page_mock(d, (int(w * 0.64), int(h * 0.1), int(w * 0.94), int(h * 0.9)), accent, light)
    return _save(img, path)


def render_square(title: str, slug: str, path: Path, size=1080) -> Path:
    accent, bg, light = palette_for(slug)
    img = Image.new("RGB", (size, size), bg)
    d = ImageDraw.Draw(img)
    font, lines = _fit_title(d, title, int(size * 0.84), 4, start=int(size * 0.085))
    y = int(size * 0.08)
    for ln in lines:
        d.text((int(size * 0.08), y), ln, font=font, fill=accent)
        y += int(font.size * 1.18)
    top = max(y + int(size * 0.04), int(size * 0.42))
    _page_mock(d, (int(size * 0.22), top, int(size * 0.78), int(size * 0.95)), accent, light)
    return _save(img, path)


def render_pin(title: str, subtitle: str, slug: str, path: Path, size=(1000, 1500)) -> Path:
    accent, bg, light = palette_for(slug)
    w, h = size
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    font, lines = _fit_title(d, title, int(w * 0.86), 5, start=int(w * 0.09))
    y = int(h * 0.06)
    for ln in lines:
        d.text((int(w * 0.07), y), ln, font=font, fill=accent)
        y += int(font.size * 1.18)
    sub_font = _font(int(w * 0.04))
    for ln in _wrap(d, subtitle, sub_font, int(w * 0.86))[:3]:
        d.text((int(w * 0.07), y + 10), ln, font=sub_font, fill="#39474B")
        y += int(sub_font.size * 1.35)
    top = max(y + int(h * 0.04), int(h * 0.4))
    _page_mock(d, (int(w * 0.16), top, int(w * 0.84), int(h * 0.95)), accent, light)
    return _save(img, path)


def render_list_pin(heading: str, lines: list[str], more: int, title: str, slug: str, path: Path, size=(1000, 1500)) -> Path:
    """A pin showing a few of the product's real checklist lines."""
    accent, bg, light = palette_for(slug)
    w, h = size
    img = Image.new("RGB", size, accent)
    d = ImageDraw.Draw(img)
    pad = int(w * 0.07)
    font, head = _fit_title(d, heading, w - 2 * pad, 3, start=int(w * 0.09))
    y = int(h * 0.05)
    for ln in head:
        d.text((pad, y), ln, font=font, fill="white")
        y += int(font.size * 1.18)
    foot_font, foot = _fit_title(d, title, w - 2 * pad, 2, start=int(w * 0.05), minimum=28)
    foot_h = int(foot_font.size * 1.25) * len(foot)
    top, bottom = y + int(h * 0.03), h - foot_h - int(h * 0.06)
    d.rounded_rectangle((pad * 0.6, top, w - pad * 0.6, bottom), radius=24, fill=bg)
    more_font = _font(int(w * 0.034))
    room = bottom - top - int(h * 0.04) - (int(more_font.size * 2) if more else 0)
    text_x, text_w = int(pad * 1.2 + w * 0.075), int(w - pad * 2.4 - w * 0.075)
    for fs in range(int(w * 0.048), 17, -2):  # the largest size at which every line fits whole
        body = _font(fs)
        wrapped = [_wrap(d, ln, body, text_w) for ln in lines]
        used = sum(len(x) for x in wrapped) * int(fs * 1.3)
        if used + len(lines) * int(fs * 0.6) <= room:
            break
    gap = min(int(fs * 1.6), (room - used) // max(1, len(lines)))
    y = top + int(h * 0.02) + gap // 2
    for ln in wrapped:
        box = int(fs * 0.95)
        d.rectangle((int(pad * 1.2), y + fs * 0.12, int(pad * 1.2) + box, y + fs * 0.12 + box), outline=accent, width=4)
        for part in ln:
            d.text((text_x, y), part, font=body, fill="#1f2a2d")
            y += int(fs * 1.3)
        y += gap
    if more:
        d.text((text_x, bottom - int(more_font.size * 2)), f"+ {more} more in this section", font=more_font, fill=accent)
    y = h - foot_h - int(h * 0.03)
    for ln in foot:
        d.text((pad, y), ln, font=foot_font, fill=light)
        y += int(foot_font.size * 1.25)
    return _save(img, path)
