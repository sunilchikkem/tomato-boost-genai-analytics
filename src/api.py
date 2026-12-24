from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.analytics.ai_analyst import (
    ModelResponseError,
    ModelUnavailableError,
    QueryExecutionError,
    UnsafeQueryError,
    answer_question,
)
from src.analytics.ensure_warehouse import WarehouseBootstrapError


app = FastAPI(title="Boost AI Analyst", version="1.0.0")


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class AskResponse(BaseModel):
    answer: str
    value: int | float | str | None
    sql: str


@app.get("/health")
def health() -> dict[str, str]:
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
