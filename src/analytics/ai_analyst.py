from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import time
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
import sqlglot
from sqlglot import exp
import yaml

from src.analytics.ensure_warehouse import ensure_warehouse


ROOT_DIR = Path(__file__).resolve().parents[2]
SEMANTIC_LAYER_PATH = ROOT_DIR / "config" / "semantic_layer.yaml"
ANSWER_TABLE_PATH = ROOT_DIR / "outputs" / "answer_table.csv"
MAX_RESULT_ROWS = 200
QUERY_TIMEOUT_SECONDS = 30
DANGEROUS_FUNCTIONS = {"load_extension", "readfile", "writefile", "eval"}
WRITE_ACTION_NAMES = (
    "SQLITE_INSERT",
    "SQLITE_UPDATE",
    "SQLITE_DELETE",
    "SQLITE_CREATE_INDEX",
    "SQLITE_CREATE_TABLE",
    "SQLITE_CREATE_TEMP_INDEX",
    "SQLITE_CREATE_TEMP_TABLE",
    "SQLITE_CREATE_TEMP_TRIGGER",
    "SQLITE_CREATE_TEMP_VIEW",
    "SQLITE_CREATE_TRIGGER",
    "SQLITE_CREATE_VIEW",
    "SQLITE_DROP_INDEX",
    "SQLITE_DROP_TABLE",
    "SQLITE_DROP_TEMP_INDEX",
    "SQLITE_DROP_TEMP_TABLE",
    "SQLITE_DROP_TEMP_TRIGGER",
    "SQLITE_DROP_TEMP_VIEW",
    "SQLITE_DROP_TRIGGER",
    "SQLITE_DROP_VIEW",
    "SQLITE_ALTER_TABLE",
    "SQLITE_ATTACH",
    "SQLITE_DETACH",
    "SQLITE_PRAGMA",
    "SQLITE_TRANSACTION",
    "SQLITE_SAVEPOINT",
    "SQLITE_REINDEX",
    "SQLITE_ANALYZE",
)


class AnalystError(Exception):
    """Base class for explicit analyst errors."""


class UnsafeQueryError(AnalystError):
    """Raised when generated SQL is not an allowed read-only query."""


class QueryExecutionError(AnalystError):
    """Raised when an otherwise valid read query cannot be executed."""


class ModelUnavailableError(AnalystError):
    """Raised when the configured OpenAI-compatible model cannot be reached."""


class ModelResponseError(AnalystError):
    """Raised when the model does not return the required JSON response."""


def configure_from_secrets(secrets: Mapping[str, object]) -> None:
    for name in (
        "BOOST_LLM_BASE_URL",
        "BOOST_LLM_MODEL",
        "BOOST_LLM_API_KEY",
        "OPENAI_API_KEY",
        "BOOST_DATASET_URL",
    ):
        value = secrets.get(name)
        if isinstance(value, str) and value and name not in os.environ:
            os.environ[name] = value


@dataclass(frozen=True)
class AnalystResult:
    answer: str
    value: int | float | str | None
    sql: str
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()


@lru_cache(maxsize=1)
def _load_semantic_layer() -> dict[str, Any]:
    with SEMANTIC_LAYER_PATH.open(encoding="utf-8") as semantic_file:
        layer = yaml.safe_load(semantic_file)
    if not isinstance(layer, dict) or not isinstance(layer.get("tables"), dict):
        raise ValueError(f"Invalid semantic layer: {SEMANTIC_LAYER_PATH}")
    return layer


@lru_cache(maxsize=1)
def _load_answers() -> dict[str, dict[str, str]]:
    with ANSWER_TABLE_PATH.open(newline="", encoding="utf-8-sig") as answer_file:
        answers = {
            row["question_id"]: row
            for row in csv.DictReader(answer_file)
        }
    return answers


def _normalize_question(question: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", question.casefold()).strip()


def _parse_csv_value(value: str) -> int | float | str:
    try:
        numeric = float(value)
    except ValueError:
        return value
    if numeric.is_integer():
        return int(numeric)
    return numeric


def _find_example(question: str) -> dict[str, str] | None:
    normalized = _normalize_question(question)
    examples = _load_semantic_layer().get("question_examples", [])
    for example in examples:
        if _normalize_question(str(example["question"])) == normalized:
            answer_id = str(example["answer_id"])
            try:
                return _load_answers()[answer_id]
            except KeyError as error:
                raise ValueError(
                    f"Question example references missing answer {answer_id}"
                ) from error
    return None


def _clarification_for(question: str) -> str | None:
    normalized = question.casefold()
    if re.search(r"\b(roas|return on ad spend)\b", normalized) and not re.search(
        r"\b(incremental|attributed|last[- ]click|sales)\b", normalized
    ):
        return (
            "Do you mean sales-style attributed ROAS or causal incremental ROAS?"
        )
    if re.search(r"\bconversion(?: rate)?\b", normalized) and not re.search(
        r"\b(click|attributed|session|order)\b", normalized
    ):
        return (
            "Which conversion do you mean: valid ad clicks to attributed orders, "
            "or sessions to delivered orders?"
        )
    if re.search(r"\b(sales|revenue)\b", normalized) and not re.search(
        r"\b(gmv|order|spend|roas|revenue per)\b", normalized
    ):
        return "Do you mean delivered GMV, attributed GMV, or ad spend?"
    return None


def _is_write_request(question: str) -> bool:
    return bool(
        re.search(
            r"\b(delete|drop|insert|update|alter|create table|truncate|write|"
            r"modify data|attach|detach)\b",
            question,
            flags=re.IGNORECASE,
        )
    )


def _generate_sql(question: str) -> tuple[str | None, str | None]:
    layer = _load_semantic_layer()
    base_url = os.getenv("BOOST_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("BOOST_LLM_MODEL", "gpt-4o-mini")
    api_key = os.getenv("BOOST_LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if (
        not api_key
        and "generativelanguage.googleapis.com" in base_url.casefold()
    ):
        raise ModelUnavailableError(
            "Gemini API credentials are not configured. Set BOOST_LLM_API_KEY "
            "in the hosting platform's private secrets."
        )
    if not api_key and base_url.casefold().startswith("https://api.openai.com/"):
        raise ModelUnavailableError(
            "OpenAI API credentials are not configured. Set OPENAI_API_KEY or "
            "BOOST_LLM_API_KEY in the hosting platform's private secrets."
        )
    system_prompt = (
        "You are a read-only SQLite analyst. Use only tables and "
        "metrics in this semantic contract. Return valid JSON only. "
        "If the request has multiple plausible metric meanings, ask "
        "one concise clarification instead of guessing. Return a "
        "single SELECT query; never emit writes or SQL comments. "
        "Do not claim causality from attributed ROAS. The application "
        "executes SQL locally; never request or return data rows. "
        "Use fact_attributed_orders only for order_id/click_id. "
        "GMV belongs to fact_orders.gmv_inr; join fact_orders to "
        "fact_attributed_orders using order_id."
        f"\n\nSemantic contract:\n{yaml.safe_dump(layer, sort_keys=False)}"
    )
    is_gemini = "generativelanguage.googleapis.com" in base_url.casefold()
    if is_gemini:
        parsed_base_url = urlsplit(base_url)
        endpoint = (
            f"{parsed_base_url.scheme}://{parsed_base_url.netloc}/v1beta/models/"
            f"{quote(model, safe='')}:generateContent"
        )
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key or "",
        }
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": question}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "sql": {"type": "STRING"},
                        "clarification": {"type": "STRING"},
                    },
                },
            },
        }
    else:
        endpoint = f"{base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": question},
            ],
            "response_format": {"type": "json_object"},
        }
    try:
        response = httpx.post(
            endpoint,
            headers=headers,
            json=payload,
            timeout=45,
        )
        response.raise_for_status()
    except (httpx.RequestError, httpx.HTTPStatusError) as error:
        provider_status = (
            f" The provider returned HTTP {error.response.status_code}."
            if isinstance(error, httpx.HTTPStatusError)
            else ""
        )
        provider_detail = ""
        if isinstance(error, httpx.HTTPStatusError):
            try:
                provider_error = error.response.json().get("error", {})
            except (ValueError, AttributeError):
                provider_error = {}
            if isinstance(provider_error, dict):
                message = provider_error.get("message")
                if isinstance(message, str) and message.strip():
                    if api_key:
                        message = message.replace(api_key, "[redacted]")
                    message = re.sub(
                        r"(?i)(bearer\s+)[^\s,;]+",
                        r"\1[redacted]",
                        message,
                    )
                    provider_detail = f" Provider detail: {message[:240]}."
        raise ModelUnavailableError(
            "The configured model API is unavailable."
            f"{provider_status}{provider_detail} Check the base URL, model "
            "name, network access, and API credentials; configure "
            "BOOST_LLM_BASE_URL, BOOST_LLM_MODEL, and BOOST_LLM_API_KEY."
        ) from error

    try:
        response_body = response.json()
        if is_gemini:
            content = "".join(
                part["text"]
                for part in response_body["candidates"][0]["content"]["parts"]
                if isinstance(part.get("text"), str)
            )
        else:
            content = response_body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as error:
        raise ModelResponseError(
            "The configured model returned an invalid chat-completion response."
        ) from error
    if not isinstance(content, str):
        raise ModelResponseError("The configured model response was not text.")

    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.IGNORECASE)
    try:
        generated = json.loads(content)
    except json.JSONDecodeError as error:
        raise ModelResponseError(
            "The configured model must return one JSON object containing "
            "'sql' or 'clarification'."
        ) from error
    if not isinstance(generated, dict):
        raise ModelResponseError("The configured model returned an invalid JSON object.")
    clarification = generated.get("clarification")
    if isinstance(clarification, str) and clarification.strip():
        return None, clarification.strip()
    sql = generated.get("sql")
    if not isinstance(sql, str) or not sql.strip():
        raise ModelResponseError(
            "The configured model must return a non-empty 'sql' or 'clarification'."
        )
    return sql.strip(), None


def _validate_sql(sql: str) -> str:
    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except sqlglot.errors.ParseError as error:
        raise UnsafeQueryError("The generated SQL could not be parsed safely.") from error
    if len(statements) != 1 or statements[0] is None:
        raise UnsafeQueryError("Only one SQL statement is allowed.")
    statement = statements[0]
    if not isinstance(statement, exp.Query):
        raise UnsafeQueryError("Only read-only SELECT queries are allowed.")

    allowed_tables = {
        name.casefold() for name in _load_semantic_layer()["tables"]
    }
    table_columns = {
        name.casefold(): {
            str(column).casefold()
            for column in specification.get("columns", [])
        }
        for name, specification in _load_semantic_layer()["tables"].items()
    }
    cte_names = {
        cte.alias_or_name.casefold()
        for cte in statement.find_all(exp.CTE)
    }
    table_aliases: dict[str, str] = {}
    for table in statement.find_all(exp.Table):
        table_name = table.name.casefold()
        if table.db or table.catalog:
            raise UnsafeQueryError("Qualified or attached databases are not allowed.")
        if table_name not in allowed_tables and table_name not in cte_names:
            raise UnsafeQueryError(
                f"Table '{table.name}' is not in the semantic-layer allowlist."
            )
        if table_name in allowed_tables:
            table_aliases[table.alias_or_name.casefold()] = table_name
    for column in statement.find_all(exp.Column):
        qualifier = column.table.casefold()
        if not qualifier:
            referenced_tables = set(table_aliases.values())
            if len(referenced_tables) == 1:
                resolved_table = next(iter(referenced_tables))
                if column.name.casefold() not in table_columns.get(resolved_table, set()):
                    raise UnsafeQueryError(
                        f"Column '{column.name}' is not defined on table "
                        f"'{resolved_table}'."
                    )
            continue
        resolved_table = table_aliases.get(qualifier)
        if resolved_table is None:
            continue
        if column.name.casefold() not in table_columns.get(resolved_table, set()):
            raise UnsafeQueryError(
                f"Column '{column.name}' is not defined on table "
                f"'{resolved_table}'."
            )
    for function in statement.find_all(exp.Func):
        function_name = (
            function.name if isinstance(function, exp.Anonymous) else function.sql_name()
        )
        if function_name.casefold() in DANGEROUS_FUNCTIONS:
            raise UnsafeQueryError("This SQL function is not allowed.")

    limit = statement.args.get("limit")
    maximum_limit = exp.Literal.number(MAX_RESULT_ROWS + 1)
    if limit is None:
        statement.set("limit", exp.Limit(expression=maximum_limit))
    else:
        expression = limit.args.get("expression")
        if not isinstance(expression, exp.Literal) or not expression.is_int:
            raise UnsafeQueryError("A numeric LIMIT is required.")
        if int(expression.this) > MAX_RESULT_ROWS + 1:
            limit.set("expression", maximum_limit)
        if int(expression.this) < 0:
            raise UnsafeQueryError("A negative LIMIT is not allowed.")
    return statement.sql(dialect="sqlite")


def _execute_readonly(sql: str) -> tuple[tuple[str, ...], tuple[tuple[Any, ...], ...]]:
    database_path = Path(
        os.getenv("BOOST_DATABASE_PATH", str(ROOT_DIR / "data" / "processed" / "boost.sqlite"))
    ).resolve()
    ensure_warehouse(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Analytics database not found: {database_path}. Build the warehouse first."
        )

    allowed_tables = {
        name.casefold() for name in _load_semantic_layer()["tables"]
    }
    denied_actions = {
        getattr(sqlite3, action_name)
        for action_name in WRITE_ACTION_NAMES
        if hasattr(sqlite3, action_name)
    }
    deadline = time.monotonic() + QUERY_TIMEOUT_SECONDS

    def authorize(
        action: int,
        first_argument: str | None,
        second_argument: str | None,
        database_name: str | None,
        source: str | None,
    ) -> int:
        del database_name, source
        if action in denied_actions:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            if (first_argument or "").casefold() not in allowed_tables:
                return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            function_name = (second_argument or first_argument or "").casefold()
            if function_name in DANGEROUS_FUNCTIONS:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    database_uri = database_path.as_uri() + "?mode=ro"
    try:
        with sqlite3.connect(database_uri, uri=True, timeout=5) as connection:
            connection.set_authorizer(authorize)
            connection.set_progress_handler(
                lambda: int(time.monotonic() > deadline),
                10000,
            )
            cursor = connection.execute(sql)
            columns = tuple(column[0] for column in cursor.description or ())
            rows = tuple(cursor.fetchmany(MAX_RESULT_ROWS))
    except sqlite3.Error as error:
        raise QueryExecutionError(
            f"The read-only query failed: {error}"
        ) from error
    return columns, rows


def _extract_example_value(
    answer_id: str,
    columns: tuple[str, ...],
    rows: tuple[tuple[Any, ...], ...],
) -> int | float | str | None:
    if not rows:
        return None
    specification = _load_semantic_layer()["headline_values"].get(answer_id)
    if not isinstance(specification, dict):
        raise ValueError(f"No headline-value rule is defined for {answer_id}.")

    operation = specification.get("operation")
    value_column = specification.get("value_column", specification.get("column"))
    if value_column not in columns:
        raise QueryExecutionError(
            f"The saved query for {answer_id} did not return {value_column!r}."
        )
    value_index = columns.index(value_column)

    if operation == "grouped_difference":
        group_column = specification["group_column"]
        if group_column not in columns:
            raise QueryExecutionError(
                f"The saved query for {answer_id} did not return {group_column!r}."
            )
        group_index = columns.index(group_column)
        positive = [
            row[value_index]
            for row in rows
            if row[group_index] == specification["positive_group"]
        ]
        negative = [
            row[value_index]
            for row in rows
            if row[group_index] == specification["negative_group"]
        ]
        if len(positive) != 1 or len(negative) != 1:
            raise QueryExecutionError(
                f"The saved query for {answer_id} did not return both comparison groups."
            )
        return positive[0] - negative[0]

    if operation == "ordered_difference":
        order_column = specification["order_column"]
        if order_column not in columns or len(rows) < 2:
            raise QueryExecutionError(
                f"The saved query for {answer_id} did not return an ordered comparison."
            )
        order_index = columns.index(order_column)
        ordered_rows = sorted(rows, key=lambda row: row[order_index])
        return ordered_rows[-1][value_index] - ordered_rows[0][value_index]

    return rows[0][value_index]


def _format_model_answer(
    columns: tuple[str, ...],
    rows: tuple[tuple[Any, ...], ...],
) -> tuple[str, int | float | str | None]:
    if not rows:
        return "The query returned no rows.", None
    value = rows[0][0] if rows[0] else None
    if isinstance(value, (int, float, str)) or value is None:
        headline_value = value
    else:
        headline_value = str(value)
    if len(rows) == 1 and len(columns) == 1:
        return f"{columns[0]}: {headline_value}", headline_value
    first_row = ", ".join(
        f"{column}={cell}" for column, cell in zip(columns, rows[0])
    )
    return f"Returned {len(rows)} row(s). First result: {first_row}.", headline_value


def answer_question(question: str) -> AnalystResult:
    question = question.strip()
    if not question:
        raise ValueError("Question must not be empty.")
    if _is_write_request(question):
        return AnalystResult(
            answer="I can only answer read-only analytics questions; I will not change data.",
            value=None,
            sql="",
        )

    clarification = _clarification_for(question)
    if clarification:
        return AnalystResult(
            answer=clarification,
            value=None,
            sql="",
        )

    example = _find_example(question)
    if example is not None:
        safe_sql = _validate_sql(example["sql"])
        columns, rows = _execute_readonly(safe_sql)
        if not rows:
            raise QueryExecutionError(
                "The saved example query unexpectedly returned no result."
            )
        return AnalystResult(
            answer=example["answer"],
            value=_extract_example_value(example["question_id"], columns, rows),
            sql=safe_sql,
            columns=columns,
            rows=rows,
        )

    generated_sql, clarification = _generate_sql(question)
    if clarification:
        return AnalystResult(answer=clarification, value=None, sql="")
    if generated_sql is None:
        raise ModelResponseError("The model did not return SQL or a clarification.")
    safe_sql = _validate_sql(generated_sql)
    columns, rows = _execute_readonly(safe_sql)
    answer, value = _format_model_answer(columns, rows)
    return AnalystResult(
        answer=answer,
        value=value,
        sql=safe_sql,
        columns=columns,
        rows=rows,
    )
