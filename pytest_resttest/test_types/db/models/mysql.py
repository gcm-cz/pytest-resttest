from __future__ import annotations

from datetime import tzinfo
from math import isnan
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from pydantic import Field, GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema

from pytest_resttest.jinja.evaluate import evaluate_jinja, is_template_string
from pytest_resttest.models import BaseModel
from pytest_resttest.models.exceptions import JinjaEvaluateError, TestConfigError, TestMalformed
from pytest_resttest.models.jinja import Jinja


class _TzInfoPydantic:
    """Pydantic type hints for parsing tzinfo objects."""

    @classmethod
    def _from_str(cls, value: str | tzinfo) -> tzinfo:
        if isinstance(value, str):
            return ZoneInfo(value)

        if isinstance(value, tzinfo):
            return value

        raise ValueError("Unexpected value for tzinfo: must be a string or tzinfo instance.")

    @classmethod
    def _serialize(cls, value: tzinfo) -> str:
        if isinstance(value, ZoneInfo):
            return value.key

        if value.utcoffset(None) is None or isnan(value.utcoffset(None).total_seconds()):
            return "UTC"

        return value.tzname(None) or "UTC"

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: GetCoreSchemaHandler) -> CoreSchema:
        # pylint: disable=unused-argument
        return core_schema.no_info_before_validator_function(
            cls._from_str,
            core_schema.str_schema(),
            serialization=core_schema.plain_serializer_function_ser_schema(
                cls._serialize, return_schema=core_schema.str_schema()
            ),
        )


PydanticTzInfo = Annotated[tzinfo, _TzInfoPydantic]


class FinalMySQLConfig(BaseModel):
    """Configuration for MySQL database connections after evaluating Jinja templates."""

    host: str
    port: int
    user: str
    password: str
    database: str
    charset: str
    max_pool_size: int
    max_spare_conns: int
    min_spare_conns: int
    max_conn_lifetime: int | None
    max_conn_usage: int | None
    connect_timeout: int | None
    read_timeout: int | None
    write_timeout: int | None
    wait_timeout: int | None
    remote_app: str | None
    timezone: PydanticTzInfo


class MySQLConfig(BaseModel):
    """Target specifier for MySQL database connections."""

    host: Jinja[str] = "localhost"
    port: Jinja[int] = 3306
    user: Jinja[str] = "root"
    password: Jinja[str] = ""
    database: Jinja[str] = ""
    charset: Jinja[str] = "utf8mb4"
    max_pool_size: Jinja[int] = 100
    max_spare_conns: Jinja[int] = 10
    min_spare_conns: Jinja[int] = 0
    max_conn_lifetime: Jinja[int | None] = None
    max_conn_usage: Jinja[int | None] = None
    connect_timeout: Jinja[int | None] = None
    read_timeout: Jinja[int | None] = None
    write_timeout: Jinja[int | None] = None
    wait_timeout: Jinja[int | None] = None
    remote_app: Jinja[str | None] = None
    timezone: Jinja[PydanticTzInfo] = Field(default="UTC")

    async def evaluate_jinja(self, context: dict[str, Any]) -> FinalMySQLConfig:
        """
        Evaluate Jinja templates in the configuration fields.

        Args:
            context: The context for Jinja evaluation.

        Returns:
            MySQL configuration with evaluated fields.

        Raises:
            TestMalformed: If there are errors during Jinja evaluation.
        """

        kwargs = self.model_dump(mode="python")

        errors: list[TestConfigError] = []

        for key, value in kwargs.items():
            if is_template_string(value):
                try:
                    kwargs[key] = await evaluate_jinja(value, context)
                except Exception as exc:  # noqa: BLE001
                    errors.append(
                        JinjaEvaluateError(
                            loc=[key],
                            msg=f"Error evaluating template: {exc!s}",
                            input=value,
                        )
                    )

        if errors:
            raise TestMalformed(errors)

        out = FinalMySQLConfig(**kwargs)
        out.model_fields_set.clear()
        out.model_fields_set.update(self.model_fields_set)

        return out
