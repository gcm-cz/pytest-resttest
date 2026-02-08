from __future__ import annotations

from pydantic import Field

from pytest_resttest.models.base import BaseModel
from pytest_resttest.test_types.db.models.mysql import MySQLConfig


class ImportDatabaseTarget(BaseModel):
    """Target specifier for importing a database connection factory."""

    import_name: str = Field(alias="import")


class FixtureDatabaseTarget(BaseModel):
    """Target specifying a fixture which provides a database connection."""

    fixture: str


type DatabaseTarget = ImportDatabaseTarget | MySQLConfig | FixtureDatabaseTarget
