"""Turn a report dict into an Excel, PDF or CSV file. No Django needed, so it can be tested on its own.

report = {"title", "subtitle", "columns": [{"key", "label", "type"}], "rows": [dict], "totals": dict | None}
column type: text | int | money | pct | date
"""
import csv
import io
from datetime import date, datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

GREEN = "0F7B5F"


def _num(v):
    return float(v) if isinstance(v, Decimal) else v


def text_value(col, v):
    """How a value reads in PDF / CSV."""
    if v is None or v == "":
        return ""
    t = col.get("type", "text")
    if t == "money":
        return f"{Decimal(v):,.2f}"
    if t == "int":
        return f"{int(v):,}"
    if t == "pct":
        return f"{Decimal(v):.1f}%"
    return str(v)


def _all_rows(report):
    rows = list(report["rows"])
    if report.get("totals"):
        rows.append({**report["totals"], "_total": True})
    return rows


def to_csv(report):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([report["title"]])
    if report.get("subtitle"):
        w.writerow([report["subtitle"]])
    w.writerow([c["label"] for c in report["columns"]])
    for r in _all_rows(report):
        w.writerow([_num(r.get(c["key"])) if c.get("type") in ("money", "int", "pct") and r.get(c["key"]) not in (None, "")
                    else text_value(c, r.get(c["key"])) for c in report["columns"]])
    return ("﻿" + out.getvalue()).encode("utf-8")  # BOM so Excel opens UTF-8 correctly


def to_xlsx(report):
    wb = Workbook()
    ws = wb.active
    ws.title = report["title"][:31].replace("/", "-")
    cols = report["columns"]
    ws["A1"] = report["title"]
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = report.get("subtitle", "")
    ws["A2"].font = Font(color="666666")
    hr = 4
    for i, c in enumerate(cols, start=1):
        cell = ws.cell(row=hr, column=i, value=c["label"])
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=GREEN)
        cell.alignment = Alignment(horizontal="left" if c.get("type", "text") in ("text", "date") else "right", wrap_text=True)
    r = hr
    for row in report["rows"]:
        r += 1
        for i, c in enumerate(cols, start=1):
            v = row.get(c["key"])
            t = c.get("type", "text")
            if isinstance(v, (date, datetime)):
                v = v.isoformat()[:10]
            cell = ws.cell(row=r, column=i, value=_num(v) if t in ("money", "int", "pct") and v not in (None, "") else v)
            if t == "money":
                cell.number_format = "#,##0.00"
            elif t == "int":
                cell.number_format = "#,##0"
            elif t == "pct":
                cell.number_format = '0.0"%"'
    if report.get("totals"):
        r += 1
        first, last = hr + 1, r - 1
        for i, c in enumerate(cols, start=1):
            t = c.get("type", "text")
            key = c["key"]
            cell = ws.cell(row=r, column=i)
            if i == 1:
                cell.value = report["totals"].get(key, "Total")
            elif key in report["totals"] and t in ("money", "int") and last >= first:
                L = get_column_letter(i)
                cell.value = f"=SUM({L}{first}:{L}{last})"  # live formula, so edits in Excel update the total
            elif key in report["totals"]:
                cell.value = _num(report["totals"][key])
            cell.font = Font(bold=True)
            cell.number_format = "#,##0.00" if t == "money" else "#,##0" if t == "int" else '0.0"%"' if t == "pct" else "General"
    ws.freeze_panes = ws.cell(row=hr + 1, column=1)
    for i, c in enumerate(cols, start=1):
        width = max([len(str(c["label"]))] + [len(text_value(c, row.get(c["key"]))) for row in report["rows"][:300]]) + 3
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 10), 48)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(report, generated_by=""):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=report["title"])
    ss = getSampleStyleSheet()
    cols = report["columns"]
    cell = ss["BodyText"].clone("cell", fontSize=8, leading=10)
    story = [Paragraph(report["title"], ss["Title"])]
    if report.get("subtitle"):
        story.append(Paragraph(report["subtitle"], ss["Normal"]))
    story.append(Spacer(1, 6 * mm))
    data = [[c["label"] for c in cols]]
    for r in _all_rows(report):
        data.append([Paragraph(text_value(c, r.get(c["key"])).replace("&", "&amp;").replace("<", "&lt;"), cell)
                     if c.get("type", "text") == "text" else text_value(c, r.get(c["key"])) for c in cols])
    table = Table(data, repeatRows=1, colWidths=None)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + GREEN)), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F7F5")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for i, c in enumerate(cols):
        if c.get("type", "text") not in ("text", "date"):
            style.append(("ALIGN", (i, 0), (i, -1), "RIGHT"))
    if report.get("totals"):
        style += [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("LINEABOVE", (0, -1), (-1, -1), 1, colors.black)]
    table.setStyle(TableStyle(style))
    story.append(table)
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"Generated {datetime.now():%d %b %Y %H:%M} {generated_by}. Amounts in BDT (Tk).", ss["Normal"]))
    doc.build(story)
    return buf.getvalue()


CONTENT = {
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", to_xlsx),
    "pdf": ("application/pdf", to_pdf),
    "csv": ("text/csv; charset=utf-8", to_csv),
}
