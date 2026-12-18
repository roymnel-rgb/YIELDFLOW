"""Editable product formats: DOCX (Word), XLSX (Excel tracker), CSV and a ZIP bundle.

Made from the same QA'd content as the PDFs, with free libraries only:
python-docx (MIT), openpyxl (MIT) and Python's own csv/zipfile. Every file is
written to a temporary name and renamed, so a shutdown never leaves a
half-written file that looks finished.
"""
from __future__ import annotations

import csv
import os
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ACCENT = "2F5D62"
DONE_VALUES = ("Yes", "No")


def _atomic(path: Path, write) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    write(tmp)
    os.replace(tmp, path)
    return path


def rows(content: dict) -> list[tuple[str, str]]:
    return [(s["heading"], item) for s in content["sections"] for item in s["items"]]


# ---------------------------------------------------------------- DOCX

def render_docx(content: dict, out: Path, store_name: str) -> Path:
    doc = Document()
    styles = doc.styles
    styles["Normal"].font.name = "Calibri"
    styles["Normal"].font.size = Pt(11)
    doc.core_properties.title = content["title"]
    doc.core_properties.subject = content["subtitle"]
    doc.core_properties.author = store_name

    h = doc.add_heading(content["title"], level=0)
    h.alignment = WD_ALIGN_PARAGRAPH.LEFT
    sub = doc.add_paragraph(content["subtitle"])
    sub.runs[0].italic = True
    doc.add_paragraph(content["intro"])
    for s in content["sections"]:
        heading = doc.add_heading(s["heading"], level=1)
        for run in heading.runs:
            run.font.color.rgb = RGBColor.from_string(ACCENT)
        for item in s["items"]:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            box = p.add_run("\u2610  ")
            box.font.size = Pt(13)
            p.add_run(item)
    doc.add_page_break()
    doc.add_heading("Notes", level=1)
    for _ in range(18):
        doc.add_paragraph("_" * 80)
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = f"{content['title']} \u00b7 {store_name} \u00b7 for personal use"
    footer.runs[0].font.size = Pt(8)
    return _atomic(out, lambda p: doc.save(str(p)))


# ---------------------------------------------------------------- XLSX

def render_xlsx(content: dict, out: Path, store_name: str) -> Path:
    data = rows(content)
    wb = Workbook()
    ws = wb.active
    ws.title = "Checklist"
    first, last = 5, 4 + len(data)

    ws["A1"] = content["title"]
    ws["A1"].font = Font(size=16, bold=True, color=ACCENT)
    ws["A2"] = content["subtitle"]
    ws["A2"].font = Font(italic=True)
    ws["D1"] = "Progress"
    ws["D1"].font = Font(bold=True)
    ws["E1"] = f'=IFERROR(COUNTIF(C{first}:C{last},"Yes")/COUNTA(B{first}:B{last}),0)'
    ws["E1"].number_format = "0%"
    ws["E1"].font = Font(size=14, bold=True, color=ACCENT)

    headers = ["Section", "Task", "Done?", "Date done", "Notes"]
    fill = PatternFill("solid", start_color=ACCENT, end_color=ACCENT)
    for col, text in enumerate(headers, start=1):
        c = ws.cell(row=4, column=col, value=text)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = fill
    for i, (section, item) in enumerate(data, start=first):
        ws.cell(row=i, column=1, value=section)
        ws.cell(row=i, column=2, value=item).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=i, column=3, value="No")
        ws.cell(row=i, column=4).number_format = "yyyy-mm-dd"
    dv = DataValidation(type="list", formula1='"' + ",".join(DONE_VALUES) + '"', allow_blank=True)
    dv.error, dv.errorTitle = "Choose Yes or No", "Done?"
    ws.add_data_validation(dv)
    dv.add(f"C{first}:C{last}")
    ws.conditional_formatting.add(
        f"A{first}:E{last}",
        FormulaRule(formula=[f'$C{first}="Yes"'], fill=PatternFill("solid", start_color="D9EAD3", end_color="D9EAD3")),
    )
    for col, width in zip("ABCDE", (24, 70, 9, 13, 36)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = f"A{first}"
    ws.auto_filter.ref = f"A4:E{last}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "4:4"

    sm = wb.create_sheet("Summary")
    sm["A1"], sm["B1"], sm["C1"], sm["D1"] = "Section", "Tasks", "Done", "Progress"
    for c in sm[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = fill
    for r, s in enumerate(content["sections"], start=2):
        sm.cell(row=r, column=1, value=s["heading"])
        sm.cell(row=r, column=2, value=f"=COUNTIF(Checklist!A{first}:A{last},A{r})")
        sm.cell(row=r, column=3, value=f'=COUNTIFS(Checklist!A{first}:A{last},A{r},Checklist!C{first}:C{last},"Yes")')
        p = sm.cell(row=r, column=4, value=f"=IFERROR(C{r}/B{r},0)")
        p.number_format = "0%"
    sm.column_dimensions["A"].width = 30
    wb.properties.title = content["title"]
    wb.properties.creator = store_name
    return _atomic(out, lambda p: wb.save(str(p)))


# ---------------------------------------------------------------- CSV

def render_csv(content: dict, out: Path) -> Path:
    def write(p: Path):
        with open(p, "w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel opens it as UTF-8
            w = csv.writer(fh)
            w.writerow(["Section", "Task", "Done", "Notes"])
            for section, item in rows(content):
                w.writerow([section, item, "", ""])
    return _atomic(out, write)


# ---------------------------------------------------------------- ZIP

README = """{title}
{line}

{subtitle}

Inside this download:
{files}

How to use: open the Word file to edit and print the checklist, use the
Excel file to tick tasks off and watch your progress, or import the CSV into
any spreadsheet or to-do app. The printable PDFs are a separate download.

Licence: for your own personal use. Please don't resell or share the files.
Made by {store}.
"""

FILE_NOTES = {".docx": "editable Word document", ".xlsx": "Excel progress tracker", ".csv": "plain CSV list"}


def render_bundle(content: dict, members: list[Path], out: Path, store_name: str) -> Path:
    listing = "\n".join(f"- {m.name} ({FILE_NOTES.get(m.suffix, 'file')})" for m in members)
    readme = README.format(title=content["title"], line="=" * len(content["title"]), subtitle=content["subtitle"],
                           files=listing, store=store_name)

    def write(p: Path):
        with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("README.txt", readme)
            for m in members:
                zf.write(m, arcname=m.name)
    return _atomic(out, write)


def render_all(content: dict, files: dict, store_name: str) -> None:
    render_docx(content, Path(files["docx"]), store_name)
    render_xlsx(content, Path(files["xlsx"]), store_name)
    render_csv(content, Path(files["csv"]))
    render_bundle(content, [Path(files["docx"]), Path(files["xlsx"]), Path(files["csv"])], Path(files["zip"]), store_name)


# ---------------------------------------------------------------- checks (used by QA)

def check_docx(path: Path, content: dict) -> tuple[bool, str]:
    try:
        doc = Document(str(path))
    except Exception as exc:
        return False, f"does not open: {exc}"
    text = "\n".join(p.text for p in doc.paragraphs)
    missing = [i for _, i in rows(content) if i not in text]
    ok = content["title"] in text and not missing
    return ok, f"{len(rows(content)) - len(missing)}/{len(rows(content))} tasks present"


def check_xlsx(path: Path, content: dict) -> tuple[bool, str]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(str(path))
    except Exception as exc:
        return False, f"does not open: {exc}"
    if "Checklist" not in wb.sheetnames or "Summary" not in wb.sheetnames:
        return False, "missing sheets"
    ws = wb["Checklist"]
    expected = rows(content)
    got = [(ws.cell(row=r, column=1).value, ws.cell(row=r, column=2).value) for r in range(5, 5 + len(expected))]
    if got != expected:
        return False, "task rows do not match the content"
    last = 4 + len(expected)
    progress = str(ws["E1"].value or "")
    if f"C5:C{last}" not in progress or not progress.startswith("="):
        return False, "progress formula missing or pointing at the wrong rows"
    if not any(f"C5:C{last}" in str(dv.sqref) for dv in ws.data_validations.dataValidation):
        return False, "Done? drop-down missing"
    sm = wb["Summary"]
    if sm.max_row != len(content["sections"]) + 1:
        return False, "summary rows do not match sections"
    return True, f"{len(expected)} tasks, progress formula and drop-down in place"


def check_csv(path: Path, content: dict) -> tuple[bool, str]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            data = list(csv.reader(fh))
    except Exception as exc:
        return False, f"does not parse: {exc}"
    ok = data[:1] == [["Section", "Task", "Done", "Notes"]] and [tuple(r[:2]) for r in data[1:]] == rows(content)
    return ok, f"{len(data) - 1} rows"


def check_zip(path: Path, expected_members: list[str]) -> tuple[bool, str]:
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            names = set(zf.namelist())
            readme = zf.read("README.txt").decode() if "README.txt" in names else ""
    except Exception as exc:
        return False, f"does not open: {exc}"
    missing = [m for m in expected_members + ["README.txt"] if m not in names]
    ok = bad is None and not missing and len(readme) > 50
    return ok, "complete" if ok else f"corrupt member {bad}" if bad else f"missing {missing}"
