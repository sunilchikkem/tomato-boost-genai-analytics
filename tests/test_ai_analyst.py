from __future__ import annotations

import io
import sqlite3
import threading
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import src.analytics.ai_analyst as ai_analyst
import src.analytics.ensure_warehouse as warehouse_bootstrap
import src.api as api
from src.analytics.ai_analyst import (
    ModelUnavailableError,
    QueryExecutionError,
    UnsafeQueryError,
    _execute_readonly,
    _extract_example_value,
    _validate_sql,
    answer_question,
    configure_from_secrets,
)
from src.analytics.evaluate_ai_analyst import _matches
from src.api import app


ROOT_DIR = Path(__file__).resolve().parents[1]
DATABASE_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM fact_orders",
        "SELECT * FROM sqlite_master",
        "SELECT 1; DELETE FROM fact_orders",
        "PRAGMA table_info(fact_orders)",
        "SELECT load_extension('extension.dll')",
    ],
)
def test_validator_rejects_mutations_and_nonsemantic_sources(sql: str) -> None:
    with pytest.raises(UnsafeQueryError):
        _validate_sql(sql)


def test_validator_allows_readonly_select_and_caps_result_limit() -> None:
    sql = _validate_sql("SELECT city_name FROM dim_city LIMIT 10000")
    assert "LIMIT 201" in sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT gmv_inr FROM fact_attributed_orders",
        "SELECT a.gmv_inr FROM fact_attributed_orders AS a",
    ],
)
def test_validator_rejects_columns_not_defined_on_attribution_table(sql: str) -> None:
    with pytest.raises(UnsafeQueryError, match="not defined"):
        _validate_sql(sql)


def test_headline_values_are_derived_from_comparison_rows() -> None:
    assert _extract_example_value(
        "Q09",
        ("advertiser_group", "avg_order_value_inr"),
        (
            ("Boost advertiser", 575.58),
            ("Non-advertiser", 567.69),
        ),
    ) == pytest.approx(7.89)
    assert _extract_example_value(
        "Q14",
        ("analysis_week", "gmv_inr"),
        ((20, 17169724), (21, 17270468)),
    ) == 100744


def test_accuracy_comparison_allows_display_rounding() -> None:
    assert _matches("cancelled=3.95%; payment_failed=1.59%", 0.0394859)


def test_streamlit_secrets_configure_model_without_overriding_environment(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("BOOST_LLM_MODEL", "existing-model")
    configure_from_secrets(
        {
            "OPENAI_API_KEY": "secret-from-platform",
            "BOOST_LLM_MODEL": "ignored-model",
        }
    )
    assert ai_analyst.os.environ["OPENAI_API_KEY"] == "secret-from-platform"
    assert ai_analyst.os.environ["BOOST_LLM_MODEL"] == "existing-model"


def test_ambiguous_roas_requests_clarification_without_model() -> None:
    result = answer_question("What is Boost ROAS?")
    assert result.value is None
    assert result.sql == ""
    assert "attributed ROAS" in result.answer
    assert "incremental ROAS" in result.answer


def test_write_request_is_refused_without_running_sql() -> None:
    result = answer_question("Delete all cancelled orders")
    assert result.value is None
    assert result.sql == ""
    assert "read-only" in result.answer


@pytest.mark.skipif(not DATABASE_PATH.is_file(), reason="prepared warehouse is not present")
def test_model_generated_sql_runs_locally(monkeypatch) -> None:
    request_details = {}

    def fake_post(*args, **kwargs):
        request_details.update(url=args[0], **kwargs)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"sql":"SELECT COUNT(DISTINCT restaurant_id) '
                                'AS restaurants FROM dim_campaign"}'
                            )
                        }
                    }
                ]
            },
            request=httpx.Request(
                "POST", "http://localhost:11434/v1/chat/completions"
            ),
        )

    for name in ("BOOST_LLM_BASE_URL", "BOOST_LLM_MODEL", "BOOST_LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(ai_analyst.httpx, "post", fake_post)
    result = answer_question("How many unique campaign restaurants are there?")
    assert result.value == 411
    assert result.columns == ("restaurants",)
    assert "dim_campaign" in result.sql
    assert request_details["url"] == "https://api.openai.com/v1/chat/completions"
    assert request_details["json"]["model"] == "gpt-4o-mini"
    assert request_details["json"]["response_format"] == {"type": "json_object"}
    assert request_details["headers"]["Authorization"] == "Bearer test-key"


@pytest.mark.skipif(not DATABASE_PATH.is_file(), reason="prepared warehouse is not present")
def test_gemini_model_request_uses_configured_endpoint_and_key(monkeypatch) -> None:
    request_details = {}

    def fake_post(*args, **kwargs):
        request_details.update(url=args[0], **kwargs)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"sql":"SELECT COUNT(DISTINCT restaurant_id) '
                                        'AS restaurants FROM dim_campaign"}'
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
            request=httpx.Request(
                "POST",
                "https://generativelanguage.googleapis.com/v1beta/models/"
                "gemini-3.1-flash-lite:generateContent",
            ),
        )

    monkeypatch.setenv(
        "BOOST_LLM_BASE_URL",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    monkeypatch.setenv("BOOST_LLM_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setenv("BOOST_LLM_API_KEY", "gemini-test-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(ai_analyst.httpx, "post", fake_post)

    result = answer_question("How many unique campaign restaurants are there?")

    assert result.value == 411
    assert request_details["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-3.1-flash-lite:generateContent"
    )
    assert request_details["json"]["generationConfig"]["responseMimeType"] == (
        "application/json"
    )
    assert request_details["json"]["generationConfig"]["responseSchema"]["properties"] == {
        "sql": {"type": "STRING"},
        "clarification": {"type": "STRING"},
    }
    assert request_details["headers"]["x-goog-api-key"] == "gemini-test-key"


def test_gemini_request_without_api_key_fails_before_network_call(monkeypatch) -> None:
    monkeypatch.setenv(
        "BOOST_LLM_BASE_URL",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    monkeypatch.delenv("BOOST_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(ModelUnavailableError, match="Gemini API credentials"):
        answer_question("How many unique campaign restaurants are there?")


def test_model_api_error_reports_sanitized_provider_detail(monkeypatch) -> None:
    def unauthorized_post(*args, **kwargs):
        return httpx.Response(
            401,
            json={"error": {"message": "Invalid API key: gemini-test-key"}},
            request=httpx.Request("POST", args[0]),
        )

    monkeypatch.setenv(
        "BOOST_LLM_BASE_URL",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    monkeypatch.setenv("BOOST_LLM_MODEL", "gemini-3.1-flash-lite")
    monkeypatch.setenv("BOOST_LLM_API_KEY", "test-key")
    monkeypatch.setattr(ai_analyst.httpx, "post", unauthorized_post)

    with pytest.raises(ModelUnavailableError, match="HTTP 401") as error:
        answer_question("How many campaigns are there in total?")

    assert "Invalid API key" in str(error.value)
    assert "gemini-test-key" not in str(error.value)


@pytest.mark.skipif(not DATABASE_PATH.is_file(), reason="prepared warehouse is not present")
def test_model_generated_write_sql_is_rejected(monkeypatch) -> None:
    def fake_post(*args, **kwargs):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"sql":"DELETE FROM fact_orders"}'}}
                ]
            },
            request=httpx.Request(
                "POST", "http://localhost:11434/v1/chat/completions"
            ),
        )

    monkeypatch.setattr(ai_analyst.httpx, "post", fake_post)
    with pytest.raises(UnsafeQueryError):
        answer_question("What is the current state of Boost?")


@pytest.mark.skipif(not DATABASE_PATH.is_file(), reason="prepared warehouse is not present")
def test_known_question_executes_readonly_query() -> None:
    result = answer_question("What was total GMV over the six months?")
    assert result.value == 438146397
    assert result.columns == ("gmv_inr",)
    assert result.rows[0][0] == pytest.approx(438146397)
    assert result.sql.lstrip().upper().startswith("SELECT")


@pytest.mark.skipif(not DATABASE_PATH.is_file(), reason="prepared warehouse is not present")
def test_api_keeps_exact_response_contract() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/ask",
            json={"question": "What was total GMV over the six months?"},
        )
    assert response.status_code == 200
    assert set(response.json()) == {"answer", "value", "sql"}
    assert response.json()["value"] == 438146397


def test_health_waits_for_background_warehouse_bootstrap(monkeypatch, tmp_path) -> None:
    bootstrap_started = threading.Event()
    finish_bootstrap = threading.Event()
    database_path = tmp_path / "boost.sqlite"

    def slow_bootstrap(output_path: Path) -> Path:
        bootstrap_started.set()
        assert finish_bootstrap.wait(timeout=2)
        return output_path.resolve()

    monkeypatch.setattr(api, "ensure_warehouse", slow_bootstrap)
    monkeypatch.setenv("BOOST_DATABASE_PATH", str(database_path))

    with TestClient(api.app) as client:
        assert bootstrap_started.wait(timeout=1)
        response = client.get("/health")
        assert response.status_code == 503

        finish_bootstrap.set()
        assert (
            api.app.state.warehouse_bootstrap.result(timeout=2)
            == database_path.resolve()
        )
        assert client.get("/health").status_code == 200


def test_sqlite_authorizer_denies_data_changes(tmp_path: Path, monkeypatch) -> None:
    database_path = tmp_path / "readonly.sqlite"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE fact_orders (gmv_inr REAL)")
    monkeypatch.setenv("BOOST_DATABASE_PATH", str(database_path))
    with pytest.raises(QueryExecutionError, match="read-only query failed"):
        _execute_readonly("INSERT INTO fact_orders VALUES (1)")


def test_warehouse_bootstrap_downloads_only_expected_csvs(tmp_path: Path, monkeypatch) -> None:
    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, mode="w") as archive:
        for filename in warehouse_bootstrap.CSV_COLUMNS:
            archive.writestr(f"tomato_ads/{filename}", "header\n")

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    downloaded_requests = []
    monkeypatch.setattr(
        warehouse_bootstrap.urllib.request,
        "urlopen",
        lambda request, timeout: (
            downloaded_requests.append((request, timeout))
            or FakeResponse(archive_bytes.getvalue())
        ),
    )

    def fake_build_warehouse(raw_dir: Path, output_path: Path) -> None:
        assert {path.name for path in raw_dir.iterdir()} == set(
            warehouse_bootstrap.CSV_COLUMNS
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"built")

    monkeypatch.setattr(warehouse_bootstrap, "build_warehouse", fake_build_warehouse)
    output_path = tmp_path / "boost.sqlite"
    assert warehouse_bootstrap.ensure_warehouse(output_path) == output_path.resolve()
    assert output_path.read_bytes() == b"built"
    assert downloaded_requests[0][1] == 60
