import csv
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


ROOT_DIR = Path(__file__).resolve().parents[2]
MARKDOWN_PATH = ROOT_DIR / "outputs" / "Complete_Project_Report.md"
PDF_PATH = ROOT_DIR / "outputs" / "Complete_Project_Report.pdf"


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "&#124;")
    )


def _paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(_escape(text), style)


def main() -> None:
    markdown = MARKDOWN_PATH.read_text(encoding="utf-8")
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "CompleteTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=19,
        leading=23,
        textColor=colors.HexColor("#18324B"),
        spaceAfter=10,
    )
    heading = ParagraphStyle(
        "CompleteHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=15,
        textColor=colors.HexColor("#18324B"),
        spaceBefore=8,
        spaceAfter=5,
    )
    subheading = ParagraphStyle(
        "CompleteSubheading",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#18324B"),
        spaceBefore=6,
        spaceAfter=3,
    )
    body = ParagraphStyle(
        "CompleteBody",
        parent=styles["BodyText"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#233447"),
        spaceAfter=5,
    )

    document = SimpleDocTemplate(
        str(PDF_PATH),
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="Tomato Boost Complete Project Report",
        author="Tomato Boost Analytics",
    )

    story = []
    for block in markdown.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        if block.startswith("# "):
            story.append(_paragraph(block[2:], title))
        elif block.startswith("## "):
            story.append(_paragraph(block[3:], heading))
        elif block.startswith("### "):
            story.append(_paragraph(block[4:], subheading))
        elif block.startswith("|"):
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            parsed = []
            for line in lines:
                if set(line.replace("|", "").replace("-", "").replace(":", "").strip()) == set():
                    continue
                parsed.append([cell.strip() for cell in line.strip("|").split("|")])
            if len(parsed) >= 2:
                table = Table(
                    [[Paragraph(_escape(cell), body) for cell in row] for row in parsed],
                    repeatRows=1,
                    hAlign="LEFT",
                )
                table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#18324B")),
                            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B4C1CD")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                             [colors.white, colors.HexColor("#F3F6F8")]),
                            ("LEFTPADDING", (0, 0), (-1, -1), 4),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                            ("TOPPADDING", (0, 0), (-1, -1), 3),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ]
                    )
                )
                story.extend([table, Spacer(1, 5)])
        else:
            lines = []
            for line in block.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("- "):
                    lines.append("&bull; " + _escape(line[2:]))
                else:
                    lines.append(_escape(line))
            story.append(
                Paragraph("<br/>".join(lines), body)
            )

    document.build(story)
    print(PDF_PATH)


if __name__ == "__main__":
    main()
