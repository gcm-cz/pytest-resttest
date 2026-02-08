"""
Test application to demonstrate direct ASGI app testing.
"""

from fastapi import FastAPI

app = FastAPI()


@app.get("/")
async def index() -> str:
    """Test endpoint, accessible at '/'."""
    return "Hello, World!"
