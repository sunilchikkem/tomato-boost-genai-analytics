from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


ROOT_DIR = Path(__file__).resolve().parents[2]
MARKDOWN_PATH = ROOT_DIR / "outputs" / "AI_Interview_Walkthrough_Preparation.md"
PDF_PATH = ROOT_DIR / "outputs" / "AI_Interview_Walkthrough_Preparation.pdf"


def _escape_xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> None:
    markdown = MARKDOWN_PATH.read_text(encoding="utf-8")
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="GuideTitle",
            parent=styles["Title"],
            fontSize=18,
            leading=22,
            spaceAfter=14,
        )
    )
    styles.add(
        ParagraphStyle(
            name="GuideHeading",
            parent=styles["Heading2"],
            fontSize=12,
            leading=15,
            spaceBefore=10,
            spaceAfter=5,
        )
    )
    styles.add(
        ParagraphStyle(
            name="GuideSubheading",
            parent=styles["Heading3"],
            fontSize=10,
            leading=13,
            spaceBefore=8,
            spaceAfter=4,
        )
    )
    styles.add(
        ParagraphStyle(
            name="GuideBody",
            parent=styles["BodyText"],
            fontSize=8.5,
            leading=11,
            spaceAfter=5,
        )
    )

    document = SimpleDocTemplate(
        str(PDF_PATH),
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36,
    )
    story = []
    for block in markdown.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        if block.startswith("# "):
            story.append(
                Paragraph(_escape_xml(block[2:]), styles["GuideTitle"])
            )
            story.append(Spacer(1, 0.08 * inch))
        elif block.startswith("## "):
            story.append(
                Paragraph(_escape_xml(block[3:]), styles["GuideHeading"])
            )
        elif block.startswith("### "):
            story.append(
                Paragraph(_escape_xml(block[4:]), styles["GuideSubheading"])
            )
        else:
            lines = []
            for line in block.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("- "):
                    lines.append("&bull; " + _escape_xml(line[2:]))
                elif line.startswith("`") and line.endswith("`"):
                    lines.append("<b>" + _escape_xml(line.strip("`")) + "</b>")
                else:
                    lines.append(_escape_xml(line))
            story.append(
                Paragraph("<br/>".join(lines), styles["GuideBody"])
            )

    document.build(story)
    print(PDF_PATH)


if __name__ == "__main__":
    main()
