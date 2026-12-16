"""Printable checklist PDF renderer (reportlab, BSD licence).

Uses only the PDF standard Helvetica fonts, which need no font licence or
embedding. Produces US Letter and A4 editions so buyers anywhere can print.
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    CondPageBreak,
    Flowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

ACCENT = colors.HexColor("#2F5D62")
MUTED = colors.HexColor("#5E6B70")

TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=24, leading=29, textColor=ACCENT)
SUBTITLE = ParagraphStyle("subtitle", fontName="Helvetica", fontSize=13, leading=17, textColor=MUTED)
BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=11, leading=15)
HEADING = ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=ACCENT, spaceBefore=10, spaceAfter=6)
ITEM = ParagraphStyle("item", fontName="Helvetica", fontSize=11, leading=14.5)


class CheckItem(Flowable):
    """A checkbox square followed by wrapped text."""

    BOX = 3.6 * mm
    GAP = 3 * mm

    def __init__(self, text: str):
        super().__init__()
        self.para = Paragraph(escape(text), ITEM)

    def wrap(self, avail_width, avail_height):
        _, h = self.para.wrap(avail_width - self.BOX - self.GAP, avail_height)
        self.height = max(h, self.BOX) + 2.2 * mm
        self.width = avail_width
        return self.width, self.height

    def draw(self):
        c = self.canv
        top = self.height - 1.2 * mm
        c.setStrokeColor(ACCENT)
        c.setLineWidth(0.9)
        c.rect(0, top - self.BOX - 0.4 * mm, self.BOX, self.BOX, stroke=1, fill=0)
        self.para.drawOn(c, self.BOX + self.GAP, top - self.para.height)


class Rule(Flowable):
    def __init__(self, width_frac=1.0):
        super().__init__()
        self.width_frac = width_frac

    def wrap(self, w, h):
        self.width = w
        return w, 6

    def draw(self):
        self.canv.setStrokeColor(colors.HexColor("#C9D3D5"))
        self.canv.setLineWidth(0.6)
        self.canv.line(0, 3, self.width * self.width_frac, 3)


def _footer(store_name: str, title: str):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(MUTED)
        w, _ = doc.pagesize
        canvas.drawString(doc.leftMargin, 10 * mm, f"{title} · {store_name}")
        canvas.drawRightString(w - doc.rightMargin, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    return draw


def render_checklist(content: dict, out_path: Path, store_name: str, pagesize=LETTER) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp.pdf")
    doc = SimpleDocTemplate(
        str(tmp),
        pagesize=pagesize,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=content["title"],
        author=store_name,
        subject=content["subtitle"],
        creator="YieldFlow",
    )
    story: list = [
        Paragraph(escape(content["title"]), TITLE),
        Spacer(1, 3 * mm),
        Paragraph(escape(content["subtitle"]), SUBTITLE),
        Spacer(1, 6 * mm),
        Paragraph(escape(content["intro"]), BODY),
        Spacer(1, 4 * mm),
    ]
    for sec in content["sections"]:
        block = [Paragraph(escape(sec["heading"]), HEADING)]
        block += [CheckItem(i) for i in sec["items"]]
        story.append(CondPageBreak(40 * mm))
        # Keep short sections whole; long ones may split across pages.
        story.append(KeepTogether(block) if len(sec["items"]) <= 8 else block[0])
        if len(sec["items"]) > 8:
            story.extend(block[1:])
    story += [PageBreak(), Paragraph("Notes", HEADING)]
    story += [Rule() for _ in range(26)]
    footer = _footer(store_name, content["title"])
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    tmp.replace(out_path)  # atomic: a half-written file never looks finished
    return out_path


def render_editions(content: dict, out_dir: Path, slug: str, store_name: str) -> list[Path]:
    return [
        render_checklist(content, out_dir / f"{slug}-us-letter.pdf", store_name, LETTER),
        render_checklist(content, out_dir / f"{slug}-a4.pdf", store_name, A4),
    ]
