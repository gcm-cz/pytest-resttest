from typing import Annotated

from fastapi import Body, FastAPI, Form
from starlette.requests import Request

app = FastAPI()


@app.post("/text")
async def hello_text(request: Request) -> str:
    """Endpoint that echoes raw text body."""

    return f"Hello, {(await request.body()).decode('utf-8')}!"


@app.post("/json")
async def hello_json(who: Annotated[str, Body(embed=True)]) -> str:
    """Endpoint that echoes JSON body."""

    return f"Hello, {who}!"


@app.post("/form")
async def hello_form(who: Annotated[str, Form()]) -> str:
    """Endpoint that echoes form body."""

    return f"Hello, {who}!"
