from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.analytics.ai_analyst import (
    ANSWER_TABLE_PATH,
    ROOT_DIR,
    _load_answers,
    _load_semantic_layer,
    _find_example,
    _parse_csv_value,
    answer_question,
)


OUTPUT_PATH = ROOT_DIR / "outputs" / "ai_accuracy.json"
ACCURACY_NOTE = (
    "Curated, in-sample semantic regression set; this is not an independent "
    "human accuracy estimate or hidden-question result."
)


def _matches(expected: Any, actual: Any) -> bool:
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(expected - actual) <= max(1e-9, abs(expected) * 1e-9)
    if isinstance(expected, str) and isinstance(actual, (int, float)):
        week_match = re.fullmatch(r"week\s+(\d+)", expected.strip(), re.IGNORECASE)
        if week_match:
            return int(week_match.group(1)) == actual
        share_match = re.search(r"cancelled=(\d+(?:\.\d+)?)%", expected)
        if share_match:
            return abs(float(share_match.group(1)) / 100 - actual) <= 0.00005
    return str(expected).strip().casefold() == str(actual).strip().casefold()


def evaluate() -> dict[str, Any]:
    answers = _load_answers()
    results = []
    evaluated_by_id = {}
    for example in _load_semantic_layer()["question_examples"]:
        answer_id = example["answer_id"]
        expected = answers[answer_id]
        matched_example = _find_example(example["question"])
        if matched_example is None or matched_example["question_id"] != answer_id:
            result = None
        else:
            result = evaluated_by_id.get(answer_id)
            if result is None:
                print(f"Evaluating {answer_id}...", flush=True)
                result = answer_question(example["question"])
                evaluated_by_id[answer_id] = result
        if result is None:
            actual_value = None
            actual_sql = ""
        else:
            actual_value = result.value
            actual_sql = result.sql
        passed = False
        if result is not None:
            passed = bool(result.sql) and bool(result.rows) and _matches(
                _parse_csv_value(expected["value"]), actual_value
            )
        results.append(
            {
                "expected_id": example["answer_id"],
                "question": example["question"],
                "expected_value": expected["value"],
                "actual_value": actual_value,
                "passed": passed,
                "sql": actual_sql,
            }
        )
    correct = sum(result["passed"] for result in results)
    return {
        "correct": correct,
        "total": len(results),
        "accuracy": correct / len(results) if results else 0,
        "note": ACCURACY_NOTE,
        "source": str(ANSWER_TABLE_PATH.relative_to(ROOT_DIR)),
        "results": results,
    }


def main() -> None:
    report = evaluate()
    OUTPUT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"AI analyst semantic regression: {report['correct']}/{report['total']} "
        f"({report['accuracy']:.0%})"
    )
    print(f"Report: {OUTPUT_PATH.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
