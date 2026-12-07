import html
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Frame,
    Paragraph,
    PageTemplate,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "report.md"
OUTPUT = ROOT / "report.pdf"
FONT_PATH = Path("C:/Windows/Fonts/arial.ttf")
FONT_BOLD_PATH = Path("C:/Windows/Fonts/arialbd.ttf")


def register_fonts():
    if FONT_PATH.exists() and FONT_BOLD_PATH.exists():
        pdfmetrics.registerFont(TTFont("ReportSans", str(FONT_PATH)))
        pdfmetrics.registerFont(TTFont("ReportSans-Bold", str(FONT_BOLD_PATH)))
        return "ReportSans", "ReportSans-Bold"
    return "Helvetica", "Helvetica-Bold"


def clean_markup(value):
    value = re.sub(r"`([^`]*)`", r"\1", value)
    value = value.replace("**", "")
    return html.escape(value)


def make_table(rows, body_font):
    data = [
        [Paragraph(clean_markup(cell), ParagraphStyle(
            "TableCell",
            fontName=body_font,
            fontSize=8,
            leading=10,
        )) for cell in row]
        for row in rows
    ]
    if len(rows[0]) == 3 and rows[0][0].strip().startswith("№"):
        widths = [15 * mm, 105 * mm, 50 * mm]
    elif len(rows[0]) == 3:
        widths = [35 * mm, 75 * mm, 60 * mm]
    else:
        widths = None
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24476b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), body_font),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#9aa9b6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef3f7")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table


def footer(canvas, document):
    canvas.saveState()
    canvas.setFont("ReportSans", 8)
    canvas.setFillColor(colors.HexColor("#5b6770"))
    canvas.drawString(20 * mm, 12 * mm, "Лабораторная работа № 5")
    canvas.drawRightString(190 * mm, 12 * mm, str(document.page))
    canvas.restoreState()


def build():
    body_font, bold_font = register_fonts()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="ReportTitle",
        parent=styles["Title"],
        fontName=bold_font,
        fontSize=18,
        leading=22,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#17365d"),
        spaceAfter=12,
    ))
    styles.add(ParagraphStyle(
        name="ReportHeading",
        parent=styles["Heading2"],
        fontName=bold_font,
        fontSize=13,
        leading=16,
        textColor=colors.HexColor("#24476b"),
        spaceBefore=8,
        spaceAfter=5,
    ))
    styles.add(ParagraphStyle(
        name="ReportSubheading",
        parent=styles["Heading3"],
        fontName=bold_font,
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#24476b"),
        spaceBefore=6,
        spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="ReportBody",
        parent=styles["BodyText"],
        fontName=body_font,
        fontSize=9,
        leading=12,
        spaceAfter=5,
    ))
    styles.add(ParagraphStyle(
        name="ReportBullet",
        parent=styles["BodyText"],
        fontName=body_font,
        fontSize=9,
        leading=12,
        leftIndent=12,
        firstLineIndent=-8,
        spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="ReportNotice",
        parent=styles["BodyText"],
        fontName=bold_font,
        fontSize=9,
        leading=12,
        borderColor=colors.HexColor("#c0504d"),
        borderWidth=0.8,
        borderPadding=7,
        backColor=colors.HexColor("#fff2f2"),
        textColor=colors.HexColor("#8b1e1e"),
        spaceBefore=5,
        spaceAfter=8,
    ))
    story = []
    table_rows = []

    def flush_table():
        if table_rows:
            story.append(make_table(table_rows, body_font))
            story.append(Spacer(1, 6))
            table_rows.clear()

    for raw_line in SOURCE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                table_rows.append(cells)
            continue
        flush_table()
        if not line:
            continue
        if line.startswith("# "):
            story.append(Paragraph(clean_markup(line[2:]), styles["ReportTitle"]))
        elif line.startswith("## "):
            story.append(Paragraph(clean_markup(line[3:]), styles["ReportHeading"]))
        elif line.startswith("### "):
            story.append(Paragraph(clean_markup(line[4:]), styles["ReportSubheading"]))
        elif line.startswith("> "):
            story.append(Paragraph(clean_markup(line[2:]), styles["ReportNotice"]))
        elif line.startswith("- "):
            story.append(Paragraph("&#8226; " + clean_markup(line[2:]), styles["ReportBullet"]))
        else:
            story.append(Paragraph(clean_markup(line), styles["ReportBody"]))
    flush_table()

    document = SimpleDocTemplate(
        str(OUTPUT),
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=17 * mm,
        bottomMargin=20 * mm,
        title="Лабораторная работа № 5",
        author="",
    )
    document.addPageTemplates([
        PageTemplate(
            id="report",
            frames=Frame(
                document.leftMargin,
                document.bottomMargin,
                document.width,
                document.height,
                id="report-frame",
            ),
            onPage=footer,
        )
    ])
    document.build(story)
    print(OUTPUT)


if __name__ == "__main__":
    build()
