from datetime import UTC, datetime

from fastapi import FastAPI, Query
from pydantic import BaseModel

app = FastAPI()


class SumResult(BaseModel):
    """Response of sum endpoint."""

    a: int
    b: int
    sum: int


@app.get("/sum")
async def sum_endpoint(a: int = Query(), b: int = Query()) -> SumResult:
    """Returns the sum of two integers a and b."""

    return SumResult(a=a, b=b, sum=a + b)


class ClockResult(BaseModel):
    """Response of now endpoint."""

    clock: datetime


@app.get("/clock")
async def clock_endpoint(clock: datetime | None = Query(default=None)) -> ClockResult:  # noqa: B008
    """Returns the current datetime in UTC or the datetime passed as query argument."""

    return ClockResult(clock=clock or datetime.now(tz=UTC))
