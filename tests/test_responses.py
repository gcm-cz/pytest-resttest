from typing import Any

import pytest

from pytest_resttest.compare.complex_compare import assert_complex


@pytest.mark.parametrize(
    ("expected", "real"),
    (
            (
                    {"hello": "world", "world": "{{ storedResult.id }}"},
                    {"hello": "world", "world": 1234},
            ),
            (
                    {"hello": "world", "world": "{{ value is integer }}"},
                    {"hello": "world", "world": 1234},
            ),
            (
                    {
                        "id": "{{ value is integer }}",
                    },
                    {
                        "id": 123456,
                    },
            ),
            (
                    {
                        "businessId": "{{ '311%07d' | format(storedResult.id) | int }}",
                    },
                    {
                        "businessId": 3110001234,
                    },
            ),
    ),
)
@pytest.mark.asyncio
async def test_jinja_in_response_succeeds(expected: Any, real: Any) -> None:
    stored_results = {
        "id": 1234,
        "a": "a",
        "b": "b",
    }

    await assert_complex(
        expected,
        real,
        partial_content=True,
        context={
            "storedResult": stored_results,
            "response": real,
        },
    )


@pytest.mark.parametrize(
    ("expected", "real"),
    (
            (
                    {"hello": "world", "world": "{{ storedResult.id }}"},
                    {"hello": "world", "world": 1235},
            ),
            (
                    {"hello": "world", "world": "{{ value is string }}"},
                    {"hello": "world", "world": 1234},
            ),
            (
                    {
                        "something": {
                            "id": "{{ value is integer }}",
                        }
                    },
                    {
                        "something": {
                            "id": "hello",
                        }
                    },
            ),
    ),
)
@pytest.mark.asyncio
async def test_jinja_in_response_fails(expected: Any, real: Any) -> None:
    stored_results = {
        "id": 1234,
        "a": "a",
        "b": "b",
    }

    with pytest.raises(AssertionError):
        await assert_complex(
            expected,
            real,
            partial_content=True,
            context={
                "storedResult": stored_results,
                "response": real,
            },
        )


@pytest.mark.asyncio
async def test_jinja_undefined() -> None:
    with pytest.raises(AssertionError, match="'undefined_variable' is undefined"):
        await assert_complex(
            {"hello": "{{ undefined_variable }}"},
            {"hello": "world"},
            partial_content=True,
            context={"storedResult": {}, "response": {}},
        )
