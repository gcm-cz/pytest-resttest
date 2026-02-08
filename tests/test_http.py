from contextlib import AsyncExitStack

import pytest
from assertpy import assert_that

from pytest_resttest import HttpTestBase, Suite, SuiteDefaults


@pytest.mark.asyncio
async def test_http_headers_overwrite_dict_from_dict() -> None:
    s = Suite(
        name="test",
        defaults=SuiteDefaults(
            headers={"headera": "value-a", "HeaderB": "value-b"},
        ),
    )

    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        headers={"HeaderA": "value-a-b", "HeaderC": "value-c"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert_that(params["headers"]).contains_only(
        ("headera", "value-a-b"),
        ("headerb", "value-b"),
        ("headerc", "value-c"),
    )


@pytest.mark.asyncio
async def test_http_headers_append_list_to_dict() -> None:
    s = Suite(
        name="test",
        defaults=SuiteDefaults(
            headers={"headera": "value-a", "HeaderB": "value-b"},
        ),
    )

    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        headers=[("HeaderA", "value-a-b"), ("HeaderC", "value-c")],
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert_that(params["headers"]).contains_only(
        ("headera", "value-a"),
        ("headera", "value-a-b"),
        ("headerb", "value-b"),
        ("headerc", "value-c"),
    )


@pytest.mark.asyncio
async def test_http_headers_append_list_to_list() -> None:
    s = Suite(
        name="test",
        defaults=SuiteDefaults(
            headers=[("headera", "value-a"), ("HeaderB", "value-b")],
        ),
    )

    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        headers=[("HeaderA", "value-a-b"), ("HeaderC", "value-c")],
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert_that(params["headers"]).contains_only(
        ("headera", "value-a"),
        ("headera", "value-a-b"),
        ("headerb", "value-b"),
        ("headerc", "value-c"),
    )


@pytest.mark.asyncio
async def test_http_headers_append_dict_to_list() -> None:
    s = Suite(
        name="test",
        defaults=SuiteDefaults(
            headers=[("headera", "value-a"), ("HeaderB", "value-b")],
        ),
    )

    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        headers={"HeaderA": "value-a-b", "HeaderC": "value-c"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert_that(params["headers"]).contains_only(
        ("headera", "value-a"),
        ("headera", "value-a-b"),
        ("headerb", "value-b"),
        ("headerc", "value-c"),
    )


@pytest.mark.asyncio
async def test_http_headers_multiple_values() -> None:
    s = Suite(
        name="test",
    )

    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        headers={"HeaderA": ["value-a", "value-a2"], "HeaderB": "value-b"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert_that(params["headers"]).is_equal_to(
        [
            ("headera", "value-a"),
            ("headera", "value-a2"),
            ("headerb", "value-b"),
        ]
    )


@pytest.mark.asyncio
async def test_query_from_endpoint_mixed_with_other_query_args() -> None:
    s = Suite(
        name="test",
    )

    t = HttpTestBase(
        name="test",
        endpoint="/?a=1&b=2",
        method="GET",
        query={"b": "3", "c": "4"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert_that(params["params"]).is_equal_to(
        [
            ("a", "1"),
            ("b", "3"),
            ("c", "4"),
        ]
    )


@pytest.mark.asyncio
async def test_removal_when_None() -> None:
    s = Suite(
        name="test",
        defaults=SuiteDefaults(
            headers={"headera": "value-a", "HeaderB": "value-b"},
        ),
    )

    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        headers={"HeaderA": None, "HeaderB": "value-b"},
        query={"a": None, "b": "2"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert_that(params["headers"]).is_equal_to([("headerb", "value-b")])
    assert_that(params["params"]).is_equal_to([("b", "2")])
