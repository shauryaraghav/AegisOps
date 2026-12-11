import logging
import sys
import traceback
from typing import Dict, Union

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("demo-service")

app = FastAPI(
    title="Demo Billing & Metrics Microservice",
    version="1.0.0",
    description="Target microservice monitored by AegisOps.",
)

SUPPORTED_OPERATIONS: Dict[str, str] = {
    "divide": "Divide numerator by denominator",
    "multiply": "Multiply numerator by denominator",
    "add": "Add numerator and denominator",
}


class CalculationRequest(BaseModel):
    numerator: float
    denominator: float
    operation: str = "divide"


class CalculationResponse(BaseModel):
    operation: str
    numerator: float
    denominator: float
    result: float


@app.get("/health")
def health_check() -> Dict[str, str]:
    return {
        "status": "healthy",
        "service": "demo-service",
        "version": "1.0.0",
    }


@app.post("/calculate", response_model=CalculationResponse)
def calculate_metric(payload: CalculationRequest) -> Union[CalculationResponse, Dict[str, str]]:
    if payload.operation not in SUPPORTED_OPERATIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported operation '{payload.operation}'.",
        )

    try:
        if payload.operation == "divide":
            # Intentional bug: missing zero-division guard before dividing
            result = payload.numerator / payload.denominator
        elif payload.operation == "multiply":
            result = payload.numerator * payload.denominator
        else:
            result = payload.numerator + payload.denominator

        return CalculationResponse(
            operation=payload.operation,
            numerator=payload.numerator,
            denominator=payload.denominator,
            result=round(result, 6),
        )
    except Exception:
        traceback.print_exc(file=sys.stderr)
        sys.stderr.flush()
        raise
