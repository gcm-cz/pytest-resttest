import traceback
from collections.abc import Mapping
from typing import Any

import pytest
from assertpy import assert_that

from pytest_resttest.jinja import evaluate_jinja


@pytest.mark.parametrize(
    ("input_value", "expected_result", "stored_results"),
    (
            ("test string", "test string", {}),
            ("something {{ 123 }}", "something 123", {}),
            ("1", "1", {}),
            ('"1"', '"1"', {}),
            ('"{"x": "123"}"', '"{"x": "123"}"', {}),
            ("{{ 'jinja' }}", "jinja", {}),
            ("{{ '1' }}", "1", {}),
            ("{{ 123 }}", 123, {}),
            (
                    "{{ ('311' + '%07d' % storedResult.orderId) | int }}",
                    3110001234,
                    {"orderId": 1234},
            ),
            ("{% set test = 1 %}{{ test }}", 1, {}),
    ),
)
@pytest.mark.asyncio
async def test_basic_jinja_in_dynamic_value(input_value: str, expected_result: Any, stored_results: Mapping[str, Any]) -> None:
    assert_that(await evaluate_jinja(input_value, {"storedResult": stored_results})).is_equal_to(expected_result)


@pytest.fixture
def fixture() -> None:
    traceback.print_stack()


def test_jinja_with_fixture(fixture: None) -> None:
    assert True
