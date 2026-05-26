from contextlib import AsyncExitStack
from http.cookies import SimpleCookie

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
async def test_removal_when_none() -> None:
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


# --- cookie regression tests (httpx DeprecationWarning fix) ---


@pytest.mark.asyncio
async def test_cookies_produce_cookie_header_not_cookies_kwarg() -> None:
    """YAML cookies: must produce a Cookie header, not a cookies= kwarg to httpx."""
    s = Suite(name="test")
    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        cookies={"x": "1", "y": "2"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    # No deprecated cookies= kwarg
    assert "cookies" not in params
    # Cookie header present
    headers_dict = dict(params.get("headers", []))
    assert "cookie" in headers_dict
    cookie_header = headers_dict["cookie"]
    assert "x=1" in cookie_header
    assert "y=2" in cookie_header


@pytest.mark.asyncio
async def test_no_cookie_header_when_cookies_absent() -> None:
    """Absent cookies: in YAML → no Cookie header in request params at all."""
    s = Suite(name="test")
    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert "cookies" not in params
    headers = params.get("headers", [])
    assert not any(k == "cookie" for k, _ in headers)


@pytest.mark.asyncio
async def test_cookie_value_with_semicolon_is_encoded() -> None:
    """Cookie value containing ';' must be encoded so it doesn't break header parsing."""
    s = Suite(name="test")
    t = HttpTestBase(
        name="test",
        endpoint="/",
        method="GET",
        cookies={"token": "a;b"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {})

    assert "cookies" not in params
    headers_dict = dict(params.get("headers", []))
    assert "cookie" in headers_dict
    cookie_header = headers_dict["cookie"]

    # Round-trip: parse the header back with SimpleCookie and verify the value
    jar = SimpleCookie()
    jar.load(cookie_header)
    assert "token" in jar
    assert jar["token"].value == "a;b"


# --- X-Grid header tests ---


@pytest.mark.asyncio
async def test_x_grid_header_injected_from_context() -> None:
    """x_grid_id in context → x-grid header prepended before user headers."""
    s = Suite(name="test_suite")
    t = HttpTestBase(
        name="my_test",
        endpoint="/",
        method="GET",
        headers={"Authorization": "Bearer token"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {"x_grid_id": "test_suite/0/my_test"})

    headers = params["headers"]
    # x-grid must be present
    assert ("x-grid", "test_suite/0/my_test") in headers
    # user header must also be present
    assert ("authorization", "Bearer token") in headers
    # x-grid must appear before user headers (first entry)
    x_grid_pos = next(i for i, (k, _) in enumerate(headers) if k == "x-grid")
    auth_pos = next(i for i, (k, _) in enumerate(headers) if k == "authorization")
    assert x_grid_pos < auth_pos


@pytest.mark.asyncio
async def test_x_grid_header_with_attempt_suffix() -> None:
    """x_grid_attempt in context → header value gets /{attempt} suffix."""
    s = Suite(name="test_suite")
    t = HttpTestBase(name="my_test", endpoint="/", method="GET")

    params = await t.build_request_args(
        s, AsyncExitStack(), {"x_grid_id": "test_suite/0/my_test", "x_grid_attempt": 2}
    )

    assert ("x-grid", "test_suite/0/my_test/2") in params["headers"]


@pytest.mark.asyncio
async def test_x_grid_header_absent_when_no_context_key() -> None:
    """No x_grid_id in context → no x-grid header injected."""
    s = Suite(name="test_suite")
    t = HttpTestBase(name="my_test", endpoint="/", method="GET")

    params = await t.build_request_args(s, AsyncExitStack(), {})

    headers = params.get("headers", [])
    assert not any(k == "x-grid" for k, _ in headers)


@pytest.mark.asyncio
async def test_x_grid_header_user_dict_overrides_auto() -> None:
    """User dict header x-grid overrides auto-injected value (dict-merge semantics)."""
    s = Suite(name="test_suite")
    t = HttpTestBase(
        name="my_test",
        endpoint="/",
        method="GET",
        headers={"x-grid": "custom-value"},
    )

    params = await t.build_request_args(s, AsyncExitStack(), {"x_grid_id": "test_suite/0/my_test"})

    x_grid_values = [v for k, v in params["headers"] if k == "x-grid"]
    assert x_grid_values == ["custom-value"]
