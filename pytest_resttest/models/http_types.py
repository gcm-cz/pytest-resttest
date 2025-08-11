from typing import TypeAlias

from pydantic import AnyHttpUrl

from pytest_resttest.models.base import BaseModel
from pytest_resttest.models.jinja import Jinja


class ASGITarget(BaseModel):
    """Model describing ASGI application as target for HTTP request tests."""

    app: str


ScalarType: TypeAlias = str | int | float | bool
Headers: TypeAlias = Jinja[dict[str, Jinja[ScalarType] | list[Jinja[ScalarType]]] | list[tuple[str, Jinja[ScalarType]]]]
Cookies: TypeAlias = Jinja[dict[str, Jinja[ScalarType] | list[Jinja[ScalarType]]] | list[tuple[str, Jinja[ScalarType]]]]
Query: TypeAlias = Jinja[dict[str, Jinja[ScalarType] | list[Jinja[ScalarType]]] | list[tuple[str, Jinja[ScalarType]]]]

HttpTarget: TypeAlias = AnyHttpUrl | ASGITarget
