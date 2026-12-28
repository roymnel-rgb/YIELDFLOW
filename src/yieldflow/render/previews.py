"""Pictures of the planner's real pages, so shoppers can see what's inside.

The same code that draws the PDF (planner.Pen) draws these, on a picture
instead of a page. So they show exactly what the buyer gets and can't drift
away from it. Nothing is an AI image or a stock photo.

- ``render_inside``: two pictures for a download's listing, each with two whole
  pages side by side (Gumroad takes up to 15 pictures per product);
- ``render_strips``: three wide pictures for Amazon's free "A+ Content".
  Amazon shows no sample pages for planners published without an ISBN and
  suggests pictures of the inside instead. Sizes and rules are in
  publishing/capabilities.py; the words follow Amazon's A+ rules (numbers
  under 10 spelled out, titles capitalised, no price, no promises, nothing
  tied to a date).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import LETTER

from . import planner
from .images import palette_for
from .planner import BOLD, FONT_FILES, SANS, tidy, wrap

STRIP = (1940, 600)                 # Amazon's "Standard Image & Text Overlay" at its sharpest; 970 x 300 is the smallest it takes
STRIP_MAX_BYTES = 2_000_000
INSIDE = (1600, 1200)
FINER = 2                           # pages are drawn this much larger and then reduced, which smooths lines and letters
WORDS = {2: "Two", 4: "Four", 6: "Six", 8: "Eight", 10: "Ten", 12: "Twelve"}


class PictureCanvas:
    """The reportlab canvas calls the planner's pages use, drawn on a picture.

    Dashes come out solid; only the contents page has them, and it is never
    pictured."""

    def __init__(self, size, scale: float):
        self.k, self.h = scale, size[1]
        self.img = Image.new("RGB", (round(size[0] * scale), round(size[1] * scale)), "white")
        self.d = ImageDraw.Draw(self.img)
        self.fill = self.stroke = (0, 0, 0)
        self.width = 1
        self.font: tuple[str, float] = (SANS, 10)
        self._loaded: dict = {}

    @staticmethod
    def _rgb(colour) -> tuple[int, int, int]:
        return tuple(round(v * 255) for v in (colour.red, colour.green, colour.blue))

    def _at(self, x: float, y: float) -> tuple[float, float]:
        return x * self.k, (self.h - y) * self.k

    # -- state
    def setFillColor(self, colour) -> None:  # noqa: N802  (reportlab's names)
        self.fill = self._rgb(colour)

    def setStrokeColor(self, colour) -> None:  # noqa: N802
        self.stroke = self._rgb(colour)

    def setLineWidth(self, width: float) -> None:  # noqa: N802
        self.width = max(1, round(width * self.k))

    def setFont(self, name: str, size: float) -> None:  # noqa: N802
        self.font = (name, size)

    def setDash(self, *_) -> None:  # noqa: N802
        pass

    def saveState(self) -> None:  # noqa: N802
        pass

    def restoreState(self) -> None:  # noqa: N802
        pass

    def showPage(self) -> None:  # noqa: N802
        pass

    # -- drawing
    def line(self, x0, y0, x1, y1) -> None:
        self.d.line((*self._at(x0, y0), *self._at(x1, y1)), fill=self.stroke, width=self.width)

    def rect(self, x, y, w, h, stroke=1, fill=0) -> None:
        self.d.rectangle((*self._at(x, y + h), *self._at(x + w, y)), fill=self.fill if fill else None,
                         outline=self.stroke if stroke else None, width=self.width if stroke else 0)

    def circle(self, x, y, r, stroke=1, fill=0) -> None:
        self.d.ellipse((*self._at(x - r, y + r), *self._at(x + r, y - r)), fill=self.fill if fill else None,
                       outline=self.stroke if stroke else None, width=self.width if stroke else 0)

    def _text(self, x, y, s: str, anchor: str) -> None:
        name, size = self.font
        px = max(1, round(size * self.k))
        if (name, px) not in self._loaded:
            self._loaded[(name, px)] = ImageFont.truetype(str(FONT_FILES[name]), px)
        self.d.text(self._at(x, y), s, font=self._loaded[(name, px)], fill=self.fill, anchor=anchor)

    def drawString(self, x, y, s) -> None:  # noqa: N802
        self._text(x, y, s, "ls")

    def drawRightString(self, x, y, s) -> None:  # noqa: N802
        self._text(x, y, s, "rs")

    def drawCentredString(self, x, y, s) -> None:  # noqa: N802
        self._text(x, y, s, "ms")


def _page(product: dict, family: str, kind: str, width: int, *, title: str, subtitle: str, author: str, accent: str | None,
          print_book: bool) -> Image.Image:
    """The first page of this kind, as a picture this many pixels wide."""
    number, page = next((i, p) for i, p in enumerate(planner.layout(product, family), 1) if p.kind == kind)
    c = PictureCanvas(LETTER, width * FINER / LETTER[0])
    planner.Pen(c, product, tidy(title), tidy(subtitle), tidy(author), LETTER, accent, *planner.margins(print_book), 0).draw(number, page)
    return c.img.resize((width, round(width * LETTER[1] / LETTER[0])), Image.LANCZOS)


def _paste_page(img: Image.Image, page: Image.Image, x: int, y: int, edge: str) -> None:
    """A sheet of paper with a thin edge; anything below the picture is cut off."""
    d = ImageDraw.Draw(img)
    d.rectangle((x - 3, y - 3, x + page.width + 2, y + page.height + 2), fill=edge)
    img.paste(page, (x, y))


def _write(d: ImageDraw.ImageDraw, x: int, y: int, text: str, font: str, size: int, width: int, colour: str, smallest: int, lines: int) -> int:
    """Text in at most this many lines, smaller if it has to be. Returns the y below it."""
    while size > smallest and len(wrap(text, font, size, width)) > lines:
        size -= 2
    f = ImageFont.truetype(str(FONT_FILES[font]), size)
    for ln in wrap(text, font, size, width):
        d.text((x, y), ln, font=f, fill=colour, anchor="la")
        y += round(size * 1.28)
    return y


def _save(img: Image.Image, path: Path, **how) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.tmp{path.suffix}")
    img.save(tmp, **how)
    tmp.replace(path)
    return path


def _calendar(product: dict, family: str) -> tuple[str, int]:
    """("month" or "week", how many of those pages the planner has)."""
    kinds = [p.kind for p in planner.layout(product, family)]
    kind = "month" if "month" in kinds else "week"
    return kind, kinds.count(kind)


# ------------------------------------------------------------- the download

def render_inside(product: dict, family: str, paths: list[Path], *, slug: str, title: str, subtitle: str, author: str) -> list[Path]:
    """Two pictures of the colour planner, two whole pages in each."""
    planner.register_fonts()
    accent, bg, light = palette_for(slug)
    kind, _ = _calendar(product, family)
    table = "a budget" if family in planner.PROJECT_FAMILIES else "a record log"
    for path, kinds, text in zip(paths, (("checklist", "plan"), (kind, "table")),
                                 ("Inside: every checklist has its own planning page", f"Inside: undated {kind} pages and {table}")):
        img = Image.new("RGB", INSIDE, bg)
        width, gap, top = 730, 40, 158
        _write(ImageDraw.Draw(img), 50, 44, text, BOLD, 50, INSIDE[0] - 100, accent, 32, 1)
        for i, k in enumerate(kinds):
            page = _page(product, family, k, width, title=title, subtitle=subtitle, author=author, accent=accent, print_book=False)
            _paste_page(img, page, (INSIDE[0] - 2 * width - gap) // 2 + i * (width + gap), top, light)
        _save(img, path, format="PNG")
    return list(paths)


# --------------------------------------------------------------- Amazon A+

def strips(product: dict, family: str) -> list[dict]:
    """What the three Amazon pictures show, with the words in and about them."""
    kind, n = _calendar(product, family)
    rounds, count = WORDS.get(planner.ROUNDS, str(planner.ROUNDS)), WORDS.get(n, str(n))
    return [
        {"file": "inside-1.jpg", "kind": "checklist", "headline": "Checklists You Can Use Again",
         "text": f"{rounds} date columns on every checklist page.",
         "alt": f"Checklist page with {rounds.lower()} columns of boxes to tick"},
        {"file": "inside-2.jpg", "kind": "plan", "headline": "A Planning Page for Every Checklist", "text": "Who does what, by when, and what to buy.",
         "alt": "Planning page with a table for what, who and by when, a shopping list and room for notes"},
        {"file": "inside-3.jpg", "kind": kind, "headline": f"{count} Undated {kind.capitalize()} Pages",
         "text": f"Start any {kind} you like.", "alt": "Undated month page with a calendar grid and two short to-do lists" if kind == "month"
         else "Undated week page with three main tasks and a box for each day"},
    ]


def render_strips(product: dict, family: str, folder: Path, *, slug: str, title: str, subtitle: str, author: str) -> list[Path]:
    """Amazon's three pictures: a close-up of the printed page beside a short caption."""
    planner.register_fonts()
    accent, bg, light = palette_for(slug)
    out = []
    for strip in strips(product, family):
        img = Image.new("RGB", STRIP, bg)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, 680, STRIP[1]), fill=accent)
        y = _write(d, 64, 96, strip["headline"], BOLD, 68, 560, "#FFFFFF", 48, 3)
        _write(d, 64, y + 22, strip["text"], SANS, 42, 560, "#FFFFFF", 36, 4)
        page = _page(product, family, strip["kind"], 1140, title=title, subtitle=subtitle, author=author, accent=None, print_book=True)
        _paste_page(img, page.crop((0, 0, page.width, STRIP[1] - 24)), 740, 40, light)
        out.append(_save(img, folder / strip["file"], format="JPEG", quality=92, subsampling=0))
    return out
