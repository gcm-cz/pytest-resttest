from __future__ import annotations

from typing import Any

from pydantic import Field

from pytest_resttest.models import BaseModel
from pytest_resttest.models.jinja import Jinja


class Query(BaseModel):
    """Query model for database operations."""

    query: Jinja[str]
    args: list[Jinja[Any]] = Field(default_factory=list)
