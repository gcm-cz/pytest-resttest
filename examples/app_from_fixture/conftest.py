import pytest
from fastapi import FastAPI


@pytest.fixture
def app() -> FastAPI:
    """
    Fixture returning instance of ASGI application to be used as test target.
    """

    server = FastAPI()

    @server.get("/")
    async def index() -> str:
        """Test endpoint, accessible at '/'."""
        return "Hello, World!"

    return server
