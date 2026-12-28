"""The planner edition: a full write-in planner built around a product's checklists.

The short checklist PDF (render/pdf.py) is quick to print and pin up. This is
the substantial version: reusable checklist pages, a planning page beside each
one, month or week pages, a record log and notes. It is used three ways:

- the inside of the Amazon paperback (black ink, wider inner margin);
- the PDF sold on Google Play Books;
- an extra file in the digital product (US Letter and A4, in colour).

The words come from the product's approved content; everything else is ruled
forms, drawn by code. Which forms depends on the topic: a home or garden
planner gets twelve month pages and a maintenance log, a wedding or a move
gets week pages, a budget and contacts. Nothing is padded with blank pages.

Measurements follow KDP's paperback rules (sources in
publishing/capabilities.py): 24 to 110 pages here, inner margin at least
0.375 in, outer at least 0.25 in, lines at least 0.75 pt, text at least 7 pt,
fonts embedded. Bitstream Vera (shipped with reportlab, free licence that
allows embedding) is used for all text.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import reportlab
from reportlab.lib.colors import Color, HexColor, black, white
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT_DIR = Path(reportlab.__file__).parent / "fonts"
SANS, BOLD, ITALIC = "YF-Sans", "YF-Sans-Bold", "YF-Sans-Italic"
FONT_FILES = {SANS: FONT_DIR / "Vera.ttf", BOLD: FONT_DIR / "VeraBd.ttf", ITALIC: FONT_DIR / "VeraIt.ttf"}

IN = 72.0
MIN_PAGES, MAX_PAGES = 24, 110     # above 110 pages KDP's printing cost starts to rise
ROUNDS = 6

# Plain replacements for characters the font has no drawing for.
SUBSTITUTES = str.maketrans({"✓": "", "✔": "", "☐": "", "→": "to", "➜": "to", "•": "-", "\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u200b": ""})

# Topics that come round again every month, and topics that end on a day.
PROJECT_FAMILIES = {"wedding", "events", "outdoors", "travel", "moving", "property", "work"}
LOG_COLUMNS = {
    "home": (("Date", 1.0), ("What was done", 3.0), ("Who did it", 1.4), ("Cost", 0.8), ("Next due", 1.0)),
    "garden": (("Date", 1.0), ("What was done or planted", 3.0), ("Where", 1.4), ("Cost", 0.8), ("Check again", 1.0)),
    "pets": (("Date", 1.0), ("What happened", 3.0), ("Who", 1.2), ("Cost", 0.8), ("Next due", 1.0)),
    "food": (("Week of", 1.0), ("Meals planned", 3.2), ("To buy", 2.4), ("Spent", 0.8)),
    "study": (("Date", 1.0), ("What I worked on", 3.2), ("Time", 0.8), ("What's next", 2.2)),
    "homeschool": (("Date", 1.0), ("What we covered", 3.2), ("Who", 1.0), ("What's next", 2.0)),
    "productivity": (("Date", 1.0), ("What I finished", 3.2), ("Time", 0.8), ("What's next", 2.2)),
}
DEFAULT_LOG = (("Date", 1.0), ("What", 3.2), ("Who", 1.2), ("Cost", 0.8), ("Notes", 1.6))


def register_fonts() -> None:
    if SANS not in pdfmetrics.getRegisteredFontNames():
        for name, path in FONT_FILES.items():
            pdfmetrics.registerFont(TTFont(name, str(path)))


def tidy(text: str) -> str:
    return " ".join(str(text).translate(SUBSTITUTES).split())


def unsupported(text: str) -> list[str]:
    """Characters the embedded font can't draw (they would print as boxes)."""
    register_fonts()
    known = pdfmetrics.getFont(SANS).face.charToGlyph
    return sorted({ch for ch in tidy(text) if ord(ch) not in known and not ch.isspace()})


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    lines, cur = [], ""
    for word in tidy(text).split(" "):
        trial = f"{cur} {word}".strip()
        if pdfmetrics.stringWidth(trial, font, size) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


@dataclass
class Page:
    kind: str
    heading: str
    data: dict = field(default_factory=dict)
    toc: str = ""                # shown in the contents if set


def layout(product: dict, family: str) -> list[Page]:
    """The list of pages, before drawing. Always an even number of pages."""
    project = family in PROJECT_FAMILIES
    pages = [Page("title", ""), Page("credits", ""), Page("howto", "How to use this planner", {"project": project}, "How to use this planner"),
             Page("contents", "Contents"), Page("overview", "At a glance", {}, "At a glance")]
    for s in product["sections"]:
        # Checklist on the left, its planning page on the right.
        pages += [Page("checklist", s["heading"], {"items": s["items"]}, s["heading"]), Page("plan", f"Plan: {s['heading']}")]
    if project:
        pages += [Page("week", "Week of", {}, "Week pages" if i == 0 else "") for i in range(10)]
        pages += [Page("table", "Budget", {"columns": (("Item", 3.0), ("Estimate", 1.0), ("Actual", 1.0), ("Paid", 0.7), ("Notes", 1.7))},
                       "Budget" if i == 0 else "") for i in range(2)]
        pages += [Page("table", "People and contacts", {"columns": (("Name", 2.0), ("What for", 1.8), ("Phone", 1.5), ("Email or notes", 2.4))},
                       "People and contacts" if i == 0 else "") for i in range(2)]
        logs = 2
    else:
        pages += [Page("month", "Month", {}, "Month pages" if i == 0 else "") for i in range(12)]
        logs = 4
    columns = LOG_COLUMNS.get(family, DEFAULT_LOG)
    pages += [Page("table", "Record log", {"columns": columns}, "Record log" if i == 0 else "") for i in range(logs)]
    notes = 4 if (len(pages) + 4) % 2 == 0 else 5
    while len(pages) + notes < MIN_PAGES:
        notes += 2
    pages += [Page("notes", "Notes", {}, "Notes" if i == 0 else "") for i in range(notes)]
    return pages


def contents_list(product: dict, family: str) -> list[str]:
    """What's inside, counted from the real page list (used in the listing)."""
    pages = layout(product, family)
    n = lambda kind, heading=None: sum(1 for p in pages if p.kind == kind and (heading is None or p.heading == heading))  # noqa: E731
    out = [f"{n('checklist')} checklists with {product['items']} tasks, each with room for {ROUNDS} rounds",
           f"A planning page beside every checklist: who, by when, what to buy"]
    if n("month"):
        out.append(f"{n('month')} undated month pages")
    if n("week"):
        out.append(f"{n('week')} undated week pages")
    if n("table", "Budget"):
        out.append("Budget and contact pages")
    out += [f"{n('table', 'Record log')} record log pages", f"{n('notes')} lined notes pages"]
    return out


class Pen:
    """Draws the planner's pages on a reportlab canvas, or on a picture that
    takes the same calls (render/previews.py)."""

    def __init__(self, c, product: dict, title: str, subtitle: str, author: str, size, accent: str | None,
                 gutter: float, outer: float, year: int):
        register_fonts()
        self.c = c
        self.w, self.h = size
        self.product, self.title, self.subtitle, self.author, self.year = product, title, subtitle, author, year
        self.gutter, self.outer = gutter, outer
        self.colour = accent is not None
        self.accent = HexColor(accent) if accent else Color(.12, .12, .12)
        self.ink = black
        self.soft = Color(.42, .42, .42)
        self.rule = HexColor(accent).clone(alpha=1) if accent else Color(.45, .45, .45)
        self.band = Color(self.accent.red + (1 - self.accent.red) * .86, self.accent.green + (1 - self.accent.green) * .86,
                          self.accent.blue + (1 - self.accent.blue) * .86) if accent else Color(.89, .89, .89)
        self.n = 0
        self.overflow: list[str] = []

    def draw(self, number: int, page: Page) -> None:
        self.begin(number)
        getattr(self, f"page_{page.kind}")(page)
        if page.kind not in ("title", "credits"):
            self.footer()
        self.c.showPage()

    # -- helpers
    def begin(self, number: int) -> None:
        self.n = number
        inner_left = number % 2 == 1        # right-hand pages have the spine on their left
        self.x0 = self.gutter if inner_left else self.outer
        self.x1 = self.w - (self.outer if inner_left else self.gutter)
        self.top, self.bottom = self.h - .62 * IN, .72 * IN
        self.cw = self.x1 - self.x0

    def text(self, x, y, s, font=SANS, size=10.0, color=None, align="left") -> None:
        s = tidy(s)
        self.c.setFont(font, size)
        self.c.setFillColor(color or self.ink)
        {"left": self.c.drawString, "right": self.c.drawRightString, "center": self.c.drawCentredString}[align](x, y, s)

    def para(self, y, s, font=SANS, size=10.5, lead=1.42, width=None, x=None, color=None) -> float:
        for ln in wrap(s, font, size, width or self.cw):
            y -= size * lead
            self.text(self.x0 if x is None else x, y, ln, font, size, color)
        return y

    def hline(self, y, x0=None, x1=None, width=.75, color=None) -> None:
        self.c.setStrokeColor(color or self.rule)
        self.c.setLineWidth(width)
        self.c.line(self.x0 if x0 is None else x0, y, self.x1 if x1 is None else x1, y)

    def box(self, x, y, w, h, fill=None, width=.9, stroke=True) -> None:
        self.c.setStrokeColor(self.accent)
        self.c.setLineWidth(width)
        if fill is not None:
            self.c.setFillColor(fill)
        self.c.rect(x, y, w, h, stroke=1 if stroke else 0, fill=1 if fill is not None else 0)

    def header(self, heading: str, note: str = "") -> float:
        """Heading band; returns the y where the page body starts."""
        size = 17.0
        while size > 11 and len(wrap(heading, BOLD, size, self.cw - 16)) > 1:
            size -= .5
        lines = wrap(heading, BOLD, size, self.cw - 16)[:2]
        band = 16 + len(lines) * size * 1.2
        self.box(self.x0, self.top - band, self.cw, band, fill=self.band, stroke=False)
        y = self.top - 9
        for ln in lines:
            y -= size * 1.05
            self.text(self.x0 + 8, y, ln, BOLD, size, self.accent)
            y -= size * .15
        y = self.top - band - 4
        if note:
            y = self.para(y, note, ITALIC, 9, color=self.soft)
        return y - 10

    def footer(self) -> None:
        y = .46 * IN
        right_page = self.n % 2 == 1
        self.text(self.x1 if right_page else self.x0, y, str(self.n), SANS, 8.5, self.soft, "right" if right_page else "left")
        self.text(self.x0 if right_page else self.x1, y, self.title, SANS, 7.5, self.soft, "left" if right_page else "right")

    def lines_to(self, y, bottom=None, gap=22.0) -> None:
        bottom = self.bottom if bottom is None else bottom
        y -= gap
        while y >= bottom:
            self.hline(y)
            y -= gap

    def table(self, y, columns, bottom=None, row=25.0) -> None:
        bottom = self.bottom if bottom is None else bottom
        total = sum(w for _, w in columns)
        xs = [self.x0]
        for _, w in columns:
            xs.append(xs[-1] + self.cw * w / total)
        head = 20.0
        self.box(self.x0, y - head, self.cw, head, fill=self.band)
        for (name, _), x in zip(columns, xs):
            self.text(x + 5, y - 13.5, name, BOLD, 9, self.accent)
        rows = int((y - head - bottom) // row)
        end = y - head - rows * row
        for i in range(1, rows + 1):
            self.hline(y - head - i * row)
        self.c.setStrokeColor(self.rule)
        self.c.setLineWidth(.75)
        for x in xs:
            self.c.line(x, y - head, x, end)

    # -- pages
    def page_title(self, p) -> None:
        cx = (self.x0 + self.x1) / 2
        y = self.h * .72
        size = 30.0
        while size > 18 and len(wrap(self.title, BOLD, size, self.cw)) > 3:
            size -= 1
        for ln in wrap(self.title, BOLD, size, self.cw):
            self.text(cx, y, ln, BOLD, size, self.accent, "center")
            y -= size * 1.2
        y -= 8
        for ln in wrap(self.subtitle, SANS, 12.5, self.cw * .86):
            self.text(cx, y, ln, SANS, 12.5, self.soft, "center")
            y -= 18
        y = self.h * .30
        for label in ("This planner belongs to", "Started on"):
            self.text(cx - 170, y, label, SANS, 10.5, self.soft)
            self.hline(y - 2, cx - 170 + pdfmetrics.stringWidth(label, SANS, 10.5) + 8, cx + 170)
            y -= 34
        self.text(cx, .9 * IN, self.author, BOLD, 11, self.accent, "center")

    def page_credits(self, p) -> None:
        y = self.h * .42
        for s in (self.title, f"Published by {self.author}, {self.year}. Design and layout \u00a9 {self.year} {self.author}.",
                  "The checklists were drafted with the help of AI software and checked before publication.",
                  "They are general reminders, not professional advice. Check anything important for your own situation, and use a "
                  "qualified professional for jobs that need one."):
            y = self.para(y, s, BOLD if s == self.title else SANS, 9.5, color=self.ink if s == self.title else self.soft) - 7

    def page_howto(self, p) -> None:
        y = self.header(p.heading)
        y = self.para(y, self.product["intro"], size=11) - 12
        steps = ["Start with \u201cAt a glance\u201d and decide when each checklist needs doing.",
                 f"Each checklist has {ROUNDS} columns, so you can use the same page {ROUNDS} times. Write the date at the top of a column "
                 "and tick the tasks as you finish them.",
                 "Use the planning page on the right for who does what, by when, and what you need to buy or find.",
                 "Add your own tasks on the empty lines."]
        steps.append("Spread the work over the week pages, and keep track of costs and contacts on the budget and contact pages." if p.data["project"]
                     else "Look ahead on the month pages, and write down what you did in the record log so you know when it is next due.")
        for i, s in enumerate(steps, 1):
            self.c.setFillColor(self.accent)
            self.c.circle(self.x0 + 10, y - 13, 9.5, stroke=0, fill=1)
            self.text(self.x0 + 10, y - 16.4, str(i), BOLD, 10, white, "center")
            y = self.para(y, s, size=10.5, width=self.cw - 32, x=self.x0 + 32) - 12
        y -= 6
        self.text(self.x0, y - 12, "My reasons for doing this", BOLD, 11, self.accent)
        self.lines_to(y - 16)

    def page_contents(self, p) -> None:
        y = self.header(p.heading) - 4
        for title, number in p.data["toc"]:
            shown = wrap(title, SANS, 11, self.cw - 60)
            for i, ln in enumerate(shown):
                y -= 21 if i == 0 else 15
                self.text(self.x0, y, ln, SANS, 11)
            end = self.x0 + pdfmetrics.stringWidth(shown[-1], SANS, 11) + 6
            self.c.saveState()
            self.c.setDash(1, 3)
            self.hline(y + 2, end, self.x1 - 28)
            self.c.restoreState()
            self.text(self.x1, y, str(number), SANS, 11, align="right")

    def page_overview(self, p) -> None:
        y = self.header(p.heading, "Every checklist in this planner on one page. Pencil in when each one starts and when it has to be finished.")
        cols = (("Checklist", 3.4), ("Tasks", .7), ("Start by", 1.1), ("Finish by", 1.1), ("Done", .7))
        total = sum(w for _, w in cols)
        xs = [self.x0]
        for _, w in cols:
            xs.append(xs[-1] + self.cw * w / total)
        self.box(self.x0, y - 20, self.cw, 20, fill=self.band)
        for (name, _), x in zip(cols, xs):
            self.text(x + 5, y - 13.5, name, BOLD, 9, self.accent)
        y0 = y - 20
        y = y0
        for s in self.product["sections"]:
            lines = wrap(s["heading"], SANS, 10.5, xs[1] - xs[0] - 10)[:2]
            h = max(30.0, 12 + 13.5 * len(lines))
            ty = y - (h - 13.5 * len(lines)) / 2 - 10
            for ln in lines:
                self.text(self.x0 + 5, ty, ln, SANS, 10.5)
                ty -= 13.5
            self.text((xs[1] + xs[2]) / 2, y - h / 2 - 3.5, str(len(s["items"])), SANS, 10.5, align="center")
            self.box((xs[4] + xs[5]) / 2 - 6, y - h / 2 - 6, 12, 12)
            y -= h
            self.hline(y)
        self.c.setStrokeColor(self.rule)
        for x in xs:
            self.c.line(x, y0, x, y)
        y -= 26
        self.text(self.x0, y, "The three things that matter most right now", BOLD, 11, self.accent)
        for i in range(3):
            y -= 26
            self.text(self.x0, y + 3, f"{i + 1}.", BOLD, 10.5, self.soft)
            self.hline(y, self.x0 + 18)
        y -= 32
        self.text(self.x0, y, "Questions to sort out", BOLD, 11, self.accent)
        self.lines_to(y - 2)

    def page_checklist(self, p) -> None:
        col = 24.0
        y = self.header(p.heading, f"Write a date at the top of a column, then tick each task as you finish it. {ROUNDS} columns, {ROUNDS} rounds.")
        tx, grid = self.x0, self.x1 - ROUNDS * col
        self.text(tx, y - 24, "Task", BOLD, 9.5, self.accent)
        for i in range(ROUNDS):
            self.box(grid + i * col, y - 30, col, 30, fill=self.band)
            self.text(grid + i * col + col / 2, y - 10, str(i + 1), BOLD, 8, self.accent, "center")
        y -= 30
        size = 10.5
        # Shrink the text slightly rather than let a long list run off the page.
        while size > 8.5 and sum(max(25.0, 11 + size * 1.25 * len(wrap(t, SANS, size, grid - tx - 12))) for t in p.data["items"]) > y - self.bottom:
            size -= .25
        for t in p.data["items"]:
            lines = wrap(t, SANS, size, grid - tx - 12)
            h = max(25.0, 11 + size * 1.25 * len(lines))
            if y - h < self.bottom - 2:
                self.overflow.append(f"{p.heading}: {t[:40]}")
                break
            ty = y - (h - size * 1.25 * len(lines)) / 2 - size * .95
            for ln in lines:
                self.text(tx, ty, ln, SANS, size)
                ty -= size * 1.25
            for i in range(ROUNDS):
                self.box(grid + i * col, y - h, col, h, width=.75)
            y -= h
            self.hline(y)
        while y - 25 >= self.bottom:             # room for the reader's own tasks
            for i in range(ROUNDS):
                self.box(grid + i * col, y - 25, col, 25, width=.75)
            y -= 25
            self.hline(y)

    def page_plan(self, p) -> None:
        y = self.header(p.heading)
        mid = y - 20 - 11 * 25
        self.table(y, (("What", 3.4), ("Who", 1.2), ("By when", 1.1), ("Done", .7)), bottom=mid)
        y = mid - 26
        self.text(self.x0, y, "To buy or find", BOLD, 11, self.accent)
        half = self.cw / 2
        for i in range(5):
            y -= 22
            for x in (self.x0, self.x0 + half + 6):
                self.box(x, y, 10, 10)
                self.hline(y, x + 16, x + half - 6)
        y -= 28
        self.text(self.x0, y, "Notes", BOLD, 11, self.accent)
        self.lines_to(y - 2)

    def page_month(self, p) -> None:
        y = self.top - 20
        self.text(self.x0, y, "Month", BOLD, 13, self.accent)
        self.hline(y - 2, self.x0 + 52, self.x0 + 260)
        self.text(self.x0 + 276, y, "Year", BOLD, 13, self.accent)
        self.hline(y - 2, self.x0 + 314, self.x1)
        y -= 18
        cell, rows, rh = self.cw / 7, 6, 58.0
        days = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")     # the US way round
        if self.w < LETTER[0] - 1:                                     # A4 is for everywhere else
            days = days[1:] + days[:1]
        for i, d in enumerate(days):
            self.box(self.x0 + i * cell, y - 18, cell, 18, fill=self.band)
            self.text(self.x0 + i * cell + cell / 2, y - 12.5, d, BOLD, 9, self.accent, "center")
        y -= 18
        for r in range(rows):
            for i in range(7):
                self.box(self.x0 + i * cell, y - (r + 1) * rh, cell, rh, width=.75)
        y -= rows * rh + 24
        half = self.cw / 2
        self.text(self.x0, y, "Must happen this month", BOLD, 10.5, self.accent)
        self.text(self.x0 + half + 6, y, "Carry over to next month", BOLD, 10.5, self.accent)
        while y - 22 >= self.bottom:
            y -= 22
            self.box(self.x0, y, 10, 10)
            self.hline(y, self.x0 + 16, self.x0 + half - 6)
            self.hline(y, self.x0 + half + 6)

    def page_week(self, p) -> None:
        y = self.top - 20
        self.text(self.x0, y, "Week of", BOLD, 13, self.accent)
        self.hline(y - 2, self.x0 + 66, self.x0 + 250)
        self.text(self.x0 + 264, y, "Weeks to go", BOLD, 13, self.accent)
        self.hline(y - 2, self.x0 + 358, self.x1)
        y -= 30
        self.text(self.x0, y, "Three things that must be done", BOLD, 10.5, self.accent)
        for _ in range(3):
            y -= 23
            self.box(self.x0, y, 10, 10)
            self.hline(y, self.x0 + 16)
        y -= 14
        days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        rh = 52.0
        for i, d in enumerate(days):
            self.box(self.x0, y - (i + 1) * rh, 82, rh, fill=self.band, width=.75)
            self.text(self.x0 + 8, y - i * rh - 18, d, BOLD, 9.5, self.accent)
            self.box(self.x0 + 82, y - (i + 1) * rh, self.cw - 82, rh, width=.75)
            self.hline(y - i * rh - rh / 2, self.x0 + 82)
        y -= 7 * rh + 24
        self.text(self.x0, y, "Calls to make and things to book", BOLD, 10.5, self.accent)
        self.lines_to(y - 2)

    def page_table(self, p) -> None:
        self.table(self.header(p.heading), p.data["columns"])

    def page_notes(self, p) -> None:
        self.lines_to(self.header(p.heading) + 6)


def margins(print_book: bool) -> tuple[float, float]:
    """(inner, outer): a wide inner margin for binding, equal ones for a download."""
    return (.75 * IN, .5 * IN) if print_book else (.6 * IN, .6 * IN)


def render(product: dict, family: str, path: Path, *, title: str, subtitle: str, author: str, size=LETTER,
           accent: str | None = None, print_book: bool = True, year: int | None = None) -> dict:
    """Draw the planner. Returns page count and any text that did not fit.

    ``print_book`` uses a wide inner margin that alternates sides for binding;
    a download gets equal margins. ``accent`` None = black ink only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.pdf")
    pages, title, subtitle, author = layout(product, family), tidy(title), tidy(subtitle), tidy(author)
    register_fonts()
    c = canvas.Canvas(str(tmp), pagesize=size, initialFontName=SANS, initialFontSize=10, pageCompression=1)
    c.setTitle(title)
    c.setAuthor(author)
    c.setSubject(subtitle)
    c.setCreator("YieldFlow")
    pen = Pen(c, product, title, subtitle, author, size, accent, *margins(print_book), year or date.today().year)
    toc = [(p.toc, i) for i, p in enumerate(pages, 1) if p.toc]
    for i, p in enumerate(pages, 1):
        if p.kind == "contents":
            p.data["toc"] = toc
        pen.draw(i, p)
    c.save()
    tmp.replace(path)
    return {"pages": len(pages), "overflow": pen.overflow}


def render_editions(product: dict, family: str, letter: Path, a4: Path, *, title: str, subtitle: str, author: str, accent: str) -> dict:
    """The colour download, in both paper sizes."""
    kw = {"title": title, "subtitle": subtitle, "author": author, "accent": accent, "print_book": False}
    render(product, family, a4, size=A4, **kw)
    return render(product, family, letter, size=LETTER, **kw)
