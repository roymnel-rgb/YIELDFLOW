"""Covers for the book editions, drawn by code (nothing to license).

One design, two outputs drawn by the same function so they always match:

- a print-ready PDF for Amazon: back, spine and front as one flat page with
  bleed, sized from the page count;
- a picture of the front for Google Play Books and for looking at.

Sizes follow KDP's cover rules (sources in publishing/capabilities.py):
0.125 in bleed on every outside edge, spine = pages x 0.002252 in on white
paper, no words on the spine below 80 pages, and a clear white space of at
least 2 x 1.2 in at the bottom right of the back cover for Amazon's barcode.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

from .images import palette_for
from .planner import BOLD, FONT_FILES, IN, SANS, register_fonts, tidy, wrap

BLEED = 0.125 * IN
SPINE_PER_PAGE = 0.002252 * IN          # white paper, black ink
SAFE = 0.375 * IN                       # nothing important closer to a trimmed edge than this
BARCODE = (2.2 * IN, 1.4 * IN)          # a little more than the 2 x 1.2 in KDP prints on
MIN_SPINE_TEXT_PAGES = 80


def spine_width(pages: int) -> float:
    return pages * SPINE_PER_PAGE


def full_size(pages: int, trim) -> tuple[float, float]:
    """Flat cover size in points: bleed, back, spine, front, bleed."""
    return 2 * BLEED + 2 * trim[0] + spine_width(pages), 2 * BLEED + trim[1]


def barcode_box(pages: int, trim) -> tuple[float, float, float, float]:
    """x, y, width, height of the white barcode space, in points from the bottom left."""
    w, h = BARCODE
    return BLEED + trim[0] - .25 * IN - w, BLEED + .25 * IN, w, h


class _PDF:
    def __init__(self, path: Path, size, title: str, author: str):
        register_fonts()
        self.c = canvas.Canvas(str(path), pagesize=size, initialFontName=SANS, pageCompression=1)
        self.c.setTitle(title)
        self.c.setAuthor(author)
        self.c.setCreator("YieldFlow")

    def rect(self, x, y, w, h, fill=None, stroke=None, lw=1.0, r=0.0):
        if fill:
            self.c.setFillColor(HexColor(fill))
        if stroke:
            self.c.setStrokeColor(HexColor(stroke))
            self.c.setLineWidth(lw)
        self.c.roundRect(x, y, w, h, r, stroke=1 if stroke else 0, fill=1 if fill else 0)

    def line(self, x0, y0, x1, y1, color, lw):
        self.c.setStrokeColor(HexColor(color))
        self.c.setLineWidth(lw)
        self.c.line(x0, y0, x1, y1)

    def text(self, x, y, s, font, size, color):
        self.c.setFont(font, size)
        self.c.setFillColor(HexColor(color))
        self.c.drawString(x, y, s)

    def save(self):
        self.c.showPage()
        self.c.save()


class _Picture:
    """The same calls on a Pillow image, so the picture matches the print."""

    def __init__(self, size, scale: float):
        self.k, self.h = scale, size[1]
        self.img = Image.new("RGB", (round(size[0] * scale), round(size[1] * scale)), "white")
        self.d = ImageDraw.Draw(self.img)

    def _y(self, y):
        return (self.h - y) * self.k

    def rect(self, x, y, w, h, fill=None, stroke=None, lw=1.0, r=0.0):
        self.d.rounded_rectangle((x * self.k, self._y(y + h), (x + w) * self.k, self._y(y)), radius=r * self.k, fill=fill,
                                 outline=stroke, width=max(1, round(lw * self.k)) if stroke else 0)

    def line(self, x0, y0, x1, y1, color, lw):
        self.d.line((x0 * self.k, self._y(y0), x1 * self.k, self._y(y1)), fill=color, width=max(1, round(lw * self.k)))

    def text(self, x, y, s, font, size, color):
        f = ImageFont.truetype(str(FONT_FILES[font]), round(size * self.k))
        self.d.text((x * self.k, self._y(y)), s, font=f, fill=color, anchor="ls")


def _fit(text: str, font: str, width: float, start: float, smallest: float, max_lines: int) -> tuple[float, list[str]]:
    size = start
    while size > smallest and (len(wrap(text, font, size, width)) > max_lines
                               or any(pdfmetrics.stringWidth(w, font, size) > width for w in tidy(text).split())):
        size -= 1
    return size, wrap(text, font, size, width)[:max_lines]


def _front(s, x: float, y: float, trim, slug: str, title: str, subtitle: str, author: str, lines: list[str], spine: float = 0) -> None:
    """The front cover with its bottom left corner (at the trim line) at x, y.
    Its colour band runs on over the spine, so a small shift when the book is
    folded doesn't show as a stripe."""
    accent, bg, light = palette_for(slug)
    w, h = trim
    pad = .7 * IN
    band = h * .47
    s.rect(x - spine, y + h - band, w + spine + BLEED, band + BLEED, fill=accent)
    size, title_lines = _fit(title, BOLD, w - 2 * pad, 46, 24, 4)
    ty = y + h - .95 * IN
    for ln in title_lines:
        ty -= size * 1.0
        s.text(x + pad, ty, ln, BOLD, size, "#FFFFFF")
        ty -= size * .2
    sub_size, sub_lines = _fit(subtitle, SANS, w - 2 * pad, 15, 11, 4)
    ty -= 10
    for ln in sub_lines:
        ty -= sub_size * 1.38
        s.text(x + pad, ty, ln, SANS, sub_size, light)
    # A page of the planner with the reader's first real tasks on it.
    pw, top, bottom = w * .56, y + h - band + .42 * IN, y + 1.15 * IN
    px = x + (w - pw) / 2
    s.rect(px + 5, bottom - 5, pw, top - bottom, fill=light, r=6)
    s.rect(px, bottom, pw, top - bottom, fill="#FFFFFF", stroke=accent, lw=1.6, r=6)
    s.rect(px + 18, top - 40, pw - 36, 20, fill=accent, r=2)
    row = (top - 56 - bottom - 14) / max(1, len(lines))
    for i, text in enumerate(lines):
        ly = top - 56 - (i + 1) * row + row * .35
        s.rect(px + 20, ly, 11, 11, stroke=accent, lw=1.4)
        if i < 3:
            s.line(px + 22, ly + 5, px + 25, ly + 2, accent, 1.8)
            s.line(px + 25, ly + 2, px + 30, ly + 10, accent, 1.8)
        shown = wrap(text, SANS, 9.5, pw - 66)
        s.text(px + 40, ly + 1.5, shown[0] + ("..." if len(shown) > 1 else ""), SANS, 9.5, "#39474B")
    aw = pdfmetrics.stringWidth(author, BOLD, 13)
    s.text(x + (w - aw) / 2, y + .55 * IN, author, BOLD, 13, accent)


def _back(s, trim, pages: int, slug: str, title: str, inside: list[str]) -> None:
    accent, bg, light = palette_for(slug)
    w, h = trim
    x, pad = BLEED, .8 * IN
    y = BLEED + h - 1.15 * IN
    size, lines = _fit(title, BOLD, w - 2 * pad, 24, 15, 3)
    for ln in lines:
        s.text(x + pad, y, ln, BOLD, size, accent)
        y -= size * 1.25
    y -= 12
    s.line(x + pad, y, x + pad + 90, y, accent, 3)
    y -= 34
    s.text(x + pad, y, "Inside this planner", BOLD, 13, "#1F2A2D")
    y -= 10
    for item in inside:
        y -= 14
        for i, ln in enumerate(wrap(item, SANS, 11.5, w - 2 * pad - 24)):
            y -= 0 if i == 0 else 16
            if i == 0:
                s.rect(x + pad, y - 1, 10, 10, stroke=accent, lw=1.3)
            s.text(x + pad + 22, y, ln, SANS, 11.5, "#39474B")
        y -= 10
    bx, by, bw, bh = barcode_box(pages, trim)
    s.rect(bx, by, bw, bh, fill="#FFFFFF")


def render_print_cover(path: Path, *, pages: int, trim, slug: str, title: str, subtitle: str, author: str,
                       tasks: list[str], inside: list[str]) -> tuple[float, float]:
    """The flat paperback cover. Returns its size in points."""
    register_fonts()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.pdf")
    title, subtitle, author = tidy(title), tidy(subtitle), tidy(author)
    size = full_size(pages, trim)
    s = _PDF(tmp, size, title, author)
    s.rect(0, 0, *size, fill=palette_for(slug)[1])
    front_x = BLEED + trim[0] + spine_width(pages)
    _back(s, trim, pages, slug, title, inside)
    _front(s, front_x, BLEED, trim, slug, title, subtitle, author, tasks, spine=spine_width(pages))
    s.save()
    tmp.replace(path)
    return size


def render_front_picture(path: Path, *, trim, slug: str, title: str, subtitle: str, author: str, tasks: list[str],
                         width: int = 1600) -> Path:
    """The front cover as a picture (JPEG)."""
    register_fonts()
    path.parent.mkdir(parents=True, exist_ok=True)
    s = _Picture(trim, width / trim[0])
    s.rect(0, 0, *trim, fill=palette_for(slug)[1])
    _front(s, 0, 0, trim, slug, tidy(title), tidy(subtitle), tidy(author), tasks)
    tmp = path.with_suffix(".tmp.jpg")
    s.img.save(tmp, "JPEG", quality=92, subsampling=0)
    tmp.replace(path)
    return path
