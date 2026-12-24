from __future__ import annotations

import os
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from src.analytics.ai_analyst import (
    ModelResponseError,
    ModelUnavailableError,
    QueryExecutionError,
    UnsafeQueryError,
    answer_question,
)
from src.analytics.build_warehouse import DEFAULT_OUTPUT_PATH
from src.analytics.ensure_warehouse import (
    WarehouseBootstrapError,
    ensure_warehouse,
)


_WAREHOUSE_EXECUTOR = ThreadPoolExecutor(
    max_workers=1,
    thread_name_prefix="warehouse-bootstrap",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    database_path = Path(
        os.getenv("BOOST_DATABASE_PATH", str(DEFAULT_OUTPUT_PATH))
    )
    app.state.warehouse_bootstrap = _WAREHOUSE_EXECUTOR.submit(
        ensure_warehouse, database_path
    )
    yield


app = FastAPI(title="Boost AI Analyst", version="1.0.0", lifespan=lifespan)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class AskResponse(BaseModel):
    answer: str
    value: int | float | str | None
    sql: str


@app.get("/health")
def health(request: Request) -> dict[str, str]:
    bootstrap: Future[Path] = request.app.state.warehouse_bootstrap
    if not bootstrap.done():
        raise HTTPException(
            status_code=503,
            detail="Analytics warehouse is building.",
        )
    try:
        bootstrap.result()
    except WarehouseBootstrapError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"status": "ok"}


@app.post("/api/ask", response_model=AskResponse)
def ask(request: AskRequest) -> AskResponse:
    try:
        result = answer_question(request.question)
    except UnsafeQueryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except QueryExecutionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except ModelUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ModelResponseError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except WarehouseBootstrapError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return AskResponse(answer=result.answer, value=result.value, sql=result.sql)
