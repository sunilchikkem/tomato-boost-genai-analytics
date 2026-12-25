import csv
import json
import math
import sqlite3
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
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
ANSWERS_PATH = ROOT_DIR / "outputs" / "answer_table.csv"
REPORT_ANSWERS_PATH = ROOT_DIR / "outputs" / "report_answers.csv"
DATABASE_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"
INCREMENTALITY_PATH = ROOT_DIR / "outputs" / "incrementality.json"
WEEK21_PATH = ROOT_DIR / "outputs" / "week21_root_cause.json"
BUSINESS_REPORT_PATH = (
    ROOT_DIR / "outputs" / "CFO_Memo_and_12_Business_Questions.pdf"
)
EXECUTIVE_REPORT_PATH = ROOT_DIR / "outputs" / "executive_readout.pdf"


def _read_answers() -> list[dict[str, str]]:
    with ANSWERS_PATH.open(encoding="utf-8", newline="") as answer_file:
        rows = list(csv.DictReader(answer_file))

    report_rows = rows[:12]
    expected_ids = [f"Q{number:02d}" for number in range(1, 13)]
    if [row["question_id"] for row in report_rows] != expected_ids:
        raise ValueError("The first 12 answer rows must be Q01 through Q12.")
    return report_rows


def _validate_queries(rows: list[dict[str, str]]) -> dict[str, list[tuple]]:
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
    return results


def _read_analysis(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise FileNotFoundError(
            f"Analysis output not found: {path}. Run its documented analysis first."
        )
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise ValueError(f"Analysis output must be a JSON object: {path}")
    return result


def _validate_analysis(
    incrementality: dict[str, object], week21: dict[str, object]
) -> None:
    spend = float(incrementality["valid_click_spend_in_treatment_period_inr"])
    incremental_gmv = float(incrementality["incremental_gmv_inr"])
    if spend <= 0 or not math.isclose(
        incremental_gmv,
        float(incrementality["effects"]["delivered_gmv_inr"]["incremental_total"]),
        abs_tol=0.01,
    ):
        raise ValueError("Incrementality output does not reconcile to its GMV effect.")
    if not math.isclose(
        float(incrementality["incremental_roas"]),
        incremental_gmv / spend,
        abs_tol=1e-12,
    ):
        raise ValueError("Incremental ROAS does not reconcile to GMV and spend.")

    kolkata = week21["kolkata"]
    decomposition = kolkata["decomposition_inr"]
    if not math.isclose(
        float(decomposition["sum"]),
        float(kolkata["gmv_change_inr"]),
        abs_tol=0.01,
    ):
        raise ValueError("Week-21 GMV decomposition does not reconcile.")


def _paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text), style)


def build_report() -> None:
    rows = _read_answers()
    query_results = _validate_queries(rows)
    incrementality = _read_analysis(INCREMENTALITY_PATH)
    week21 = _read_analysis(WEEK21_PATH)
    _validate_analysis(incrementality, week21)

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
        fontSize=18,
        leading=20,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#18324B"),
        spaceAfter=1,
    )
    subtitle_style = ParagraphStyle(
        "CFOReportSubtitle",
        parent=styles["Normal"],
        fontSize=8,
        leading=9.5,
        textColor=colors.HexColor("#526477"),
    )
    memo_style = ParagraphStyle(
        "CFOMemo",
        parent=styles["Normal"],
        fontSize=8.8,
        leading=11,
        textColor=colors.HexColor("#18324B"),
    )
    cell_style = ParagraphStyle(
        "ReportCell",
        parent=styles["Normal"],
        fontSize=7.8,
        leading=9.2,
        textColor=colors.HexColor("#233447"),
    )
    header_style = ParagraphStyle(
        "ReportHeader",
        parent=cell_style,
        fontName="Helvetica-Bold",
        fontSize=8.2,
        leading=9.5,
        textColor=colors.white,
    )

    content_width = landscape(A4)[0] - 24 * mm
    incrementality_ci = incrementality["incremental_roas_ci95"]
    kolkata = week21["kolkata"]
    app_version = kolkata["android_7_4_0"]
    memo_text = (
        "<b>CFO memo — decision:</b> Six-month delivered net GMV was "
        f"INR {float(query_results['Q01'][0][0]):,.0f}. Sales-style seven-day "
        f"attributed ROAS was {float(query_results['Q06'][0][2]):.2f}x; the "
        "staggered-rollout estimate was "
        f"{float(incrementality['incremental_roas']):.2f}x incremental GMV per rupee "
        f"of spend (95% city-bootstrap CI {incrementality_ci[0]:.2f}x to "
        f"{incrementality_ci[1]:.2f}x). Since the interval includes zero and 1.0, "
        "positive incremental payback is not established. Keep CPCs and budgets "
        "capped; test bid/price cells using randomized holdouts and scale only "
        "when incremental contribution clears the margin hurdle. Pizza conversion "
        "and Ahmedabad CTR are test candidates, not proven causal winners. "
        f"Kolkata week 21 GMV fell INR {abs(float(kolkata['gmv_change_inr'])):,.0f}; "
        f"Android 7.4.0's estimated INR "
        f"{float(app_version['estimated_missing_gmv_inr']):,.0f} shortfall is a "
        "diagnostic counterfactual, not proof of cause; investigate the release "
        "and checkout funnel before changing local ad spend."
    )
    memo = Table(
        [[Paragraph(memo_text, memo_style)]],
        colWidths=[content_width],
    )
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

    table_data = [
        [
            _paragraph("ID", header_style),
            _paragraph("Business question", header_style),
            _paragraph("Validated answer", header_style),
        ]
    ]
    for row in rows:
        table_data.append(
            [
                _paragraph(row["question_id"], cell_style),
                _paragraph(row["question"], cell_style),
                _paragraph(row["answer"], cell_style),
            ]
        )

    id_width = 26
    question_width = content_width * 0.36
    answer_width = content_width - id_width - question_width
    answer_table = Table(
        table_data,
        colWidths=[id_width, question_width, answer_width],
        repeatRows=1,
        hAlign="LEFT",
    )
    answer_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E85D3F")),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D4DDE5")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F7F9FB")],
                ),
            ]
        )
    )

    story = [
        Paragraph("Tomato Boost | CFO memo & business-question answers", title_style),
        Paragraph(
            "Six-month performance • 9 cities • 26 analysis weeks • INR unless stated",
            subtitle_style,
        ),
        Spacer(1, 4),
        memo,
        Spacer(1, 5),
        Paragraph("Validated answers to business questions Q01–Q12", title_style),
        Spacer(1, 2),
        answer_table,
        Spacer(1, 3),
        Paragraph(
            "Metric note: attributed ROAS uses seven-day last-click attribution and "
            "is not incremental ROAS. DiD uses 4 early-rollout vs 5 control cities; "
            "its city-bootstrap interval is uncertain. Kolkata app-version comparison "
            "is observational. Each displayed answer is checked against its SQL "
            "query on the read-only warehouse; SQL audit: outputs/report_answers.csv.",
            subtitle_style,
        ),
    ]

    BUSINESS_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(
        str(BUSINESS_REPORT_PATH),
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=8 * mm,
        bottomMargin=8 * mm,
        title="Tomato Boost CFO memo and business-question answers",
        author="Tomato Boost analytics",
    )
    document.build(story)
    _build_executive_readout(incrementality, week21)
    print(f"Business-question report: {BUSINESS_REPORT_PATH}")
    print(f"Executive readout: {EXECUTIVE_REPORT_PATH}")
    print(f"Validated question answers: {REPORT_ANSWERS_PATH} ({len(rows)} questions)")


def _build_executive_readout(
    incrementality: dict[str, object], week21: dict[str, object]
) -> None:
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ExecTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=19,
        leading=22,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#18324B"),
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "ExecSubtitle",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#526477"),
    )
    section_style = ParagraphStyle(
        "ExecSection",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=12,
        spaceBefore=2,
        spaceAfter=4,
        textColor=colors.HexColor("#E85D3F"),
    )
    body_style = ParagraphStyle(
        "ExecBody",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#18324B"),
        spaceAfter=4,
    )
    card_label_style = ParagraphStyle(
        "ExecCardLabel",
        parent=styles["Normal"],
        fontSize=7.5,
        leading=9,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#526477"),
    )
    card_value_style = ParagraphStyle(
        "ExecCardValue",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=17,
        textColor=colors.HexColor("#18324B"),
    )
    table_header_style = ParagraphStyle(
        "ExecTableHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=9,
        textColor=colors.white,
    )
    table_cell_style = ParagraphStyle(
        "ExecTableCell",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#233447"),
    )
    content_width = landscape(A4)[0] - 36 * mm
    column_gap = 8 * mm
    column_width = (content_width - column_gap) / 2
    accent = colors.HexColor("#E85D3F")
    light_blue = colors.HexColor("#EEF4F8")
    border = colors.HexColor("#D4DDE5")

    def callout(text: str) -> Table:
        box = Table(
            [[Paragraph(text, body_style)]],
            colWidths=[content_width],
        )
        box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), light_blue),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#B7C7D5")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        return box

    def metric_card(label: str, value: str, detail: str) -> Table:
        card = Table(
            [
                [Paragraph(escape(label), card_label_style)],
                [Paragraph(escape(value), card_value_style)],
                [Paragraph(escape(detail), card_label_style)],
            ],
            colWidths=[content_width / 3],
        )
        card.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7F9FB")),
                    ("BOX", (0, 0), (-1, -1), 0.5, border),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return card

    def two_column_sections(
        left_title: str,
        left_lines: list[str],
        right_title: str,
        right_lines: list[str],
    ) -> Table:
        left = [Paragraph(escape(left_title), section_style)]
        left.extend(Paragraph(f"- {escape(line)}", body_style) for line in left_lines)
        right = [Paragraph(escape(right_title), section_style)]
        right.extend(Paragraph(f"- {escape(line)}", body_style) for line in right_lines)
        table = Table([[left, right]], colWidths=[column_width, column_width])
        table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                    ("LINEBEFORE", (1, 0), (1, 0), 0.5, border),
                ]
            )
        )
        return table

    ci = incrementality["incremental_roas_ci95"]
    gmv_ci = incrementality["incremental_gmv_ci95_inr"]
    orders_ci = incrementality["incremental_orders_ci95"]
    city = week21["kolkata"]
    impact = city["decomposition_inr"]
    app = city["android_7_4_0"]
    page_one = [
        Paragraph("Tomato Boost | Executive readout", title_style),
        Paragraph(
            "Six-month performance • 9 cities • 26 analysis weeks • All values INR unless stated",
            subtitle_style,
        ),
        Spacer(1, 6),
        callout(
            "<b>Decision:</b> Boost's 3.75x sales figure is attributed ROAS, not "
            "incremental return. The rollout estimate is "
            f"{float(incrementality['incremental_roas']):.2f}x incremental GMV per "
            f"rupee of spend (95% city-bootstrap interval {ci[0]:.2f}x to "
            f"{ci[1]:.2f}x); the interval includes zero and 1.0. Profitable "
            "incremental payback is not established. Keep CPCs and spend capped; "
            "use randomized holdouts before repricing or scaling."
        ),
        Spacer(1, 6),
    ]
    cards = Table(
        [[
            metric_card(
                "Full-period sales metric",
                "3.75x attributed ROAS",
                "INR 29.11m attributed GMV / INR 7.77m spend",
            ),
            metric_card(
                "Early-rollout causal estimate",
                f"{float(incrementality['incremental_roas']):.2f}x incremental ROAS",
                f"95% CI {ci[0]:.2f}x to {ci[1]:.2f}x",
            ),
            metric_card(
                "Incremental delivered GMV",
                f"INR {float(incrementality['incremental_gmv_inr']) / 1_000_000:.2f}m",
                f"95% CI -INR {abs(float(gmv_ci[0])) / 1_000_000:.2f}m to INR {float(gmv_ci[1]) / 1_000_000:.2f}m",
            ),
        ]],
        colWidths=[content_width / 3] * 3,
    )
    cards.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    page_one.extend([cards, Spacer(1, 7)])
    page_one.append(
        two_column_sections(
            "What the evidence says",
            [
                "The 3.75x result credits delivered GMV to a valid same-customer, same-restaurant last click within seven days; attribution does not show the ad caused the order.",
                f"Early-rollout DiD estimates about {float(incrementality['incremental_orders']):,.0f} incremental orders (95% interval {float(orders_ci[0]):,.0f} to {float(orders_ci[1]):,.0f}); GMV uncertainty is wider and includes zero.",
                "Pre-trend slope intervals include zero for orders, GMV, and sessions, which is reassuring but not proof of parallel trends.",
            ],
            "Design limits",
            [
                "Compare 4 early-launch cities with 5 later-launch controls: weeks 1-8 pre and weeks 9-16 post.",
                "Intervals resample cities (10,000 bootstrap replicates); only 9 city clusters make them unstable.",
                "The estimate is city-level and may include concurrent local shocks; interpret as directional, not a restaurant-level treatment effect.",
            ],
        )
    )
    page_one.extend(
        [
            Spacer(1, 4),
            callout(
                "<b>Pricing and targeting:</b> Do not blanket-increase prices based on "
                "attributed ROAS. Test CPC/budget cells with randomized restaurant "
                "or city holdouts and scale only where incremental contribution after "
                "discounts and operating costs clears the margin hurdle. Pizza "
                "attributed conversion and Ahmedabad CTR are hypotheses for tests, "
                "not proven profitable segments."
            ),
            PageBreak(),
            Paragraph("Week 21 | Kolkata GMV incident", title_style),
            Paragraph(
                "24-30 Aug 2026 versus 17-23 Aug 2026 • Diagnostic, not causal",
                subtitle_style,
            ),
            Spacer(1, 6),
        ]
    )

    def table(rows: list[list[Paragraph]], widths: list[float]) -> Table:
        result = Table(rows, colWidths=widths, repeatRows=1)
        result.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), accent),
                    ("GRID", (0, 0), (-1, -1), 0.4, border),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return result

    page_two: list[object] = [
        Paragraph(
            f"Kolkata delivered GMV fell INR {abs(float(city['gmv_change_inr'])):,.0f} "
            f"({abs(float(city['gmv_change_pct'])):.1%}) week over week, while "
            f"all-India GMV rose {float(week21['all_india']['gmv_change_pct']):.2%}. "
            f"Orders fell {abs(float(city['orders_change_pct'])):.1%}; sessions "
            f"fell only {abs(float(city['sessions_change_pct'])):.1%} and order "
            f"value fell {abs(float(city['aov_change_pct'])):.1%}.",
            body_style,
        ),
        Paragraph("Reconciled GMV decomposition", section_style),
    ]
    decomposition_rows = [[
        Paragraph("Driver", table_header_style),
        Paragraph("Estimated GMV effect", table_header_style),
        Paragraph("Share of observed decline", table_header_style),
    ]]
    for label, key in (
        ("Traffic (sessions)", "traffic"),
        ("Conversion (orders per session)", "conversion"),
        ("Order value", "order_value"),
    ):
        value = float(impact[key])
        decomposition_rows.append(
            [
                Paragraph(escape(label), table_cell_style),
                Paragraph(f"-INR {abs(value):,.0f}", table_cell_style),
                Paragraph(
                    f"{abs(value) / abs(float(city['gmv_change_inr'])):.1%}",
                    table_cell_style,
                ),
            ]
        )
    decomposition_rows.append(
        [
            Paragraph("Total (reconciles)", table_cell_style),
            Paragraph(f"-INR {abs(float(impact['sum'])):,.0f}", table_cell_style),
            Paragraph("100.0%", table_cell_style),
        ]
    )
    page_two.extend(
        [
            table(
                decomposition_rows,
                [content_width * 0.48, content_width * 0.29, content_width * 0.23],
            ),
            Spacer(1, 6),
            Paragraph("Android 7.4.0 is the strongest diagnostic lead", section_style),
        ]
    )
    app_rows = [[
        Paragraph("Kolkata Android cohort", table_header_style),
        Paragraph("Sessions", table_header_style),
        Paragraph("Delivered orders", table_header_style),
        Paragraph("Orders / session", table_header_style),
    ]]
    app_rows.extend(
        [
            [
                Paragraph("Week 21 • version 7.4.0", table_cell_style),
                Paragraph(f"{int(app['sessions']):,}", table_cell_style),
                Paragraph(f"{int(app['delivered_orders']):,}", table_cell_style),
                Paragraph(f"{float(app['orders_per_session']):.2%}", table_cell_style),
            ],
            [
                Paragraph("Week 21 • version 7.4.1", table_cell_style),
                Paragraph("2,032", table_cell_style),
                Paragraph("349", table_cell_style),
                Paragraph(
                    f"{float(app['week21_android_7_4_1_orders_per_session']):.2%}",
                    table_cell_style,
                ),
            ],
            [
                Paragraph("Week 20 • version 7.3.5", table_cell_style),
                Paragraph("11,994", table_cell_style),
                Paragraph("2,049", table_cell_style),
                Paragraph(
                    f"{float(app['week20_android_7_3_5_orders_per_session']):.2%}",
                    table_cell_style,
                ),
            ],
        ]
    )
    page_two.extend(
        [
            table(
                app_rows,
                [
                    content_width * 0.46,
                    content_width * 0.16,
                    content_width * 0.19,
                    content_width * 0.19,
                ],
            ),
            Spacer(1, 6),
            callout(
                "Version 7.4.0 had "
                f"{float(app['orders_per_session']):.2%} orders per session versus "
                f"{float(app['week21_android_7_4_1_orders_per_session']):.2%} for "
                "7.4.1 in the same city and week. Applying the 7.4.1 rate to 7,606 "
                f"sessions estimates {float(app['estimated_missing_orders']):,.0f} "
                f"fewer orders and INR {float(app['estimated_missing_gmv_inr']):,.0f} "
                f"GMV ({float(app['estimated_share_of_observed_gmv_drop']):.1%} "
                "of the observed city decline). This counterfactual is not proof "
                "of causality."
            ),
            Spacer(1, 5),
            two_column_sections(
                "Recommended response",
                [
                    "Inspect release and checkout telemetry; roll back or hotfix 7.4.0 if a defect is confirmed.",
                    "Add version-level conversion guardrails and staged-release pause thresholds.",
                ],
                "Caveats and ad action",
                [
                    f"Rainfall increased from {float(city['mean_rain_week20_mm']):.1f} to {float(city['mean_rain_week21_mm']):.1f} mm; weather, version mix, and user mix may contribute.",
                    "Avoid increasing Kolkata ad bids until conversion is understood. Retest targeting with randomized holdouts.",
                ],
            ),
        ]
    )
    document = SimpleDocTemplate(
        str(EXECUTIVE_REPORT_PATH),
        pagesize=landscape(A4),
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title="Tomato Boost executive readout",
        author="Tomato Boost analytics",
    )
    document.build(page_one + page_two)


if __name__ == "__main__":
    build_report()
