import csv
import math
import sqlite3
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


ROOT_DIR = Path(__file__).resolve().parents[2]
ANSWERS_PATH = ROOT_DIR / "outputs" / "answer_table.csv"
REPORT_ANSWERS_PATH = ROOT_DIR / "outputs" / "report_answers.csv"
DATABASE_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"
REPORT_PATH = ROOT_DIR / "outputs" / "executive_readout.pdf"


def _read_answers() -> list[dict[str, str]]:
    with ANSWERS_PATH.open(encoding="utf-8", newline="") as answer_file:
        rows = list(csv.DictReader(answer_file))

    report_rows = rows[:12]
    expected_ids = [f"Q{number:02d}" for number in range(1, 13)]
    if [row["question_id"] for row in report_rows] != expected_ids:
        raise ValueError("The first 12 answer rows must be Q01 through Q12.")

    return report_rows


def _validate_queries(rows: list[dict[str, str]]) -> None:
    if not DATABASE_PATH.exists():
        raise FileNotFoundError(f"Analytics database not found: {DATABASE_PATH}")

    database_uri = DATABASE_PATH.as_uri() + "?mode=ro"
    with sqlite3.connect(database_uri, uri=True) as connection:
        results = {
            row["question_id"]: connection.execute(row["sql"]).fetchall()
            for row in rows
        }

    for row in rows:
        if not results[row["question_id"]]:
            raise ValueError(f"{row['question_id']} returned no rows.")

    expected = {row["question_id"]: row["value"] for row in rows}
    answers = {row["question_id"]: row["answer"] for row in rows}
    q07_ctr = float(results["Q07"][0][1]) * 100
    q08_rate = float(results["Q08"][0][3]) * 100
    q09_advertiser_aov = float(results["Q09"][0][1])
    q09_nonadvertiser_aov = float(results["Q09"][1][1])
    q10_drop = abs(float(results["Q10"][0][3]))
    q12_spend = float(results["Q12"][0][2])
    checks = {
        "Q01": math.isclose(
            float(results["Q01"][0][0]), float(expected["Q01"]), abs_tol=0.01
        )
        and f"{float(results['Q01'][0][0]):,.0f}" in answers["Q01"],
        "Q02": int(results["Q02"][0][0]) == int(expected["Q02"])
        and f"{int(results['Q02'][0][0]):,}" in answers["Q02"],
        "Q03": math.isclose(
            float(results["Q03"][0][0]), float(expected["Q03"]), abs_tol=1e-12
        )
        and f"{float(results['Q03'][0][0]) * 100:.2f}%" in answers["Q03"],
        "Q04": math.isclose(
            float(results["Q04"][0][0]), float(expected["Q04"]), abs_tol=1e-12
        )
        and f"{int(results['Q04'][0][1]):,}" in answers["Q04"]
        and f"{float(results['Q04'][0][0]) * 100:.2f}%" in answers["Q04"],
        "Q05": math.isclose(
            float(results["Q05"][0][0]), float(expected["Q05"]), abs_tol=0.01
        )
        and f"{float(results['Q05'][0][0]):,.0f}" in answers["Q05"],
        "Q06": math.isclose(
            float(results["Q06"][0][2]), float(expected["Q06"]), abs_tol=1e-12
        )
        and f"{float(results['Q06'][0][0]):,.0f}" in answers["Q06"]
        and f"{float(results['Q06'][0][1]):,.0f}" in answers["Q06"]
        and f"{float(results['Q06'][0][2]):.2f}x" in answers["Q06"],
        "Q07": results["Q07"][0][0] == expected["Q07"]
        and results["Q07"][0][0] in answers["Q07"]
        and f"{q07_ctr:.2f}%" in answers["Q07"],
        "Q08": results["Q08"][0][0] == expected["Q08"]
        and results["Q08"][0][0] in answers["Q08"]
        and f"{int(results['Q08'][0][1]):,}" in answers["Q08"]
        and f"{q08_rate:.2f}%" in answers["Q08"],
        "Q09": math.isclose(
            q09_advertiser_aov - q09_nonadvertiser_aov,
            float(expected["Q09"]),
            abs_tol=1e-9,
        )
        and f"{q09_advertiser_aov:.2f}" in answers["Q09"]
        and f"{q09_nonadvertiser_aov:.2f}" in answers["Q09"]
        and f"{q09_advertiser_aov - q09_nonadvertiser_aov:.2f}" in answers["Q09"],
        "Q10": f"week {results['Q10'][0][0]}" == expected["Q10"]
        and f"INR {q10_drop:,.0f}" in answers["Q10"],
        "Q11": (
            f"cancelled={results['Q11'][0][0] * 100:.2f}%; "
            f"payment_failed={results['Q11'][0][1] * 100:.2f}%"
        )
        == expected["Q11"],
        "Q12": results["Q12"][0][0] == expected["Q12"]
        and results["Q12"][0][0] in answers["Q12"]
        and f"{q12_spend:,.2f}" in answers["Q12"],
    }

    failed = [question_id for question_id, passed in checks.items() if not passed]
    if failed:
        raise ValueError(f"Answer values do not match SQL results: {', '.join(failed)}")


def _paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text), style)


def build_report() -> None:
    rows = _read_answers()
    _validate_queries(rows)

    REPORT_ANSWERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REPORT_ANSWERS_PATH.open("w", encoding="utf-8", newline="") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "CFOReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=17,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#18324B"),
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "CFOReportSubtitle",
        parent=styles["Normal"],
        fontSize=7.5,
        leading=9,
        textColor=colors.HexColor("#526477"),
    )
    memo_style = ParagraphStyle(
        "CFOMemo",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#18324B"),
    )
    cell_style = ParagraphStyle(
        "ReportCell",
        parent=styles["Normal"],
        fontSize=7,
        leading=8.5,
        textColor=colors.HexColor("#233447"),
    )
    header_style = ParagraphStyle(
        "ReportHeader",
        parent=cell_style,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )

    page_width, _ = landscape(A4)
    content_width = page_width - 36 * mm
    story = [
        Paragraph("Tomato Boost | CFO readout", title_style),
        Paragraph(
            "Six-month performance • Questions 1–12 from the supplied business-question list",
            subtitle_style,
        ),
        Spacer(1, 5),
    ]

    memo_text = (
        "<b>Decision:</b> The 3.75x figure is seven-day attributed ROAS, not proof of "
        "incremental return. The rollout estimate is 0.50x incremental ROAS "
        "(95% city-bootstrap interval: -0.07x to 1.09x), so positive payback is "
        "not established. <b>Action:</b> Keep spend caps, test with randomized "
        "holdouts, and price against incremental contribution margin. Investigate "
        "the Kolkata Android 7.4.0 conversion anomaly; current evidence is diagnostic, "
        "not causal."
    )
    memo = Table([[Paragraph(memo_text, memo_style)],], colWidths=[content_width])
    memo.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF4F8")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#B7C7D5")),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.extend([memo, Spacer(1, 6)])

    table_data = [[
        _paragraph("ID", header_style),
        _paragraph("Business question", header_style),
        _paragraph("Answer", header_style),
    ]]
    for row in rows:
        table_data.append(
            [
                _paragraph(row["question_id"], cell_style),
                _paragraph(row["question"], cell_style),
                _paragraph(row["answer"], cell_style),
            ]
        )

    question_width = content_width * 0.31
    id_width = 32
    answer_width = content_width - question_width - id_width
    question_table = Table(
        table_data,
        colWidths=[id_width, question_width, answer_width],
        repeatRows=1,
        hAlign="LEFT",
    )
    question_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E85D3F")),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D4DDE5")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F7F9FB")],
                ),
            ]
        )
    )
    story.extend(
        [
            Paragraph("Business questions and answers", styles["Heading3"]),
            question_table,
            Spacer(1, 4),
            Paragraph(
                "Audit trail: outputs/report_answers.csv contains the 12 reported "
                "answers and their SQL. The report build reruns each query against "
                "the read-only warehouse and checks its reported value.",
                subtitle_style,
            ),
        ]
    )

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(
        str(REPORT_PATH),
        pagesize=landscape(A4),
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title="Tomato Boost CFO readout",
        author="Tomato Boost analytics",
    )
    document.build(story)
    print(f"Report: {REPORT_PATH}")
    print(f"Question answers: {REPORT_ANSWERS_PATH} ({len(rows)} questions)")


if __name__ == "__main__":
    build_report()
