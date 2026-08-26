"""ASGI application for the Pact recording example."""

import time

from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI()


@app.get("/products/{product_id}")
async def get_product(product_id: int) -> JSONResponse:
    """
    Return a product.

    ``id`` is server-assigned and ``generated_at`` changes on every call, while ``name`` and
    ``display`` are stable — so this one endpoint shows every recording behaviour at once.
    """
    return JSONResponse({
        "id": product_id,
        "name": "Widget",
        "display": "badge",
        "generated_at": time.time(),
    })
