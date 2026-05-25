from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from assertpy import assert_that

from pytest_resttest.jinja.env import JINJA_ENV
from pytest_resttest.lib.stored_result import ItemNotStoredError, StoredResult


@pytest.mark.parametrize(
    ("template", "context", "expected_rendered"),
    (
        # --- Global functions ---
            (
                    "{{ datetime(year=2000, month=3, day=8, hour=2, minute=16, second=33) }}",
                    {},
                    datetime(year=2000, month=3, day=8, hour=2, minute=16, second=33),
            ),
            ("{{ date(year=2000, month=3, day=8) }}", {}, date(year=2000, month=3, day=8)),
            (
                    "{{ time(hour=2, minute=16, second=33) }}",
                    {},
                    time(hour=2, minute=16, second=33),
            ),
            (
                    "{{ timedelta(hours=3, seconds=11.5) }}",
                    {},
                    timedelta(hours=3, seconds=11.5),
            ),
            # --- Filters ---
            (
                    "{{ '2000-03-08T02:16:33Z' | datetime }}",
                    {},
                    datetime(
                        year=2000,
                        month=3,
                        day=8,
                        hour=2,
                        minute=16,
                        second=33,
                        tzinfo=UTC,
                    ),
            ),
            ("{{ '2000-03-08' | date }}", {}, date(year=2000, month=3, day=8)),
            ("{{ '02:16:33' | time }}", {}, time(hour=2, minute=16, second=33)),
            ("{{ 'PT3H11.5S' | timedelta }}", {}, timedelta(hours=3, seconds=11.5)),
            ("{{ 'abc' | regex_match('a.*') }}", {}, True),
            ("{{ 'abc' | regex_match('d.*') }}", {}, False),
            ("{{ 'abc' | regex_search('b') }}", {}, True),
            ("{{ 'abc' | regex_search('d') }}", {}, False),
            # --- Tests ---
            ("{{ 'abc' is datetime }}", {}, False),
            ("{{ '2000-03-08T02:16:33Z' | datetime is datetime }}", {}, True),
            ("{{ 'abc' is date }}", {}, False),
            ("{{ '2000-03-08' | date is date }}", {}, True),
            ("{{ 'abc' is time }}", {}, False),
            ("{{ '02:16:33' | time is time }}", {}, True),
            ("{{ 'abc' is timedelta }}", {}, False),
            ("{{ 'PT3H11.5S' | timedelta is timedelta }}", {}, True),
            (
                    "{{ (datetime.now(tz=timezone.utc) - timedelta(days=1)) is in_last(days=1, seconds=5) }}",
                    {},
                    True,
            ),
            # --- Not escaping ---
            (
                    "{{ '<script>alert(\"XSS\")</script>' }}",
                    {},
                    '<script>alert("XSS")</script>',
            ),
            ("<>&", {}, "<>&"),
            ("{{ '<>&' }}", {}, "<>&"),
            ("{{ 'a=b&c=d&a=e' | qs }}", {}, {"a": ["b", "e"], "c": ["d"]}),
            ("{{ ('a=b&c=d&a=e' | qs).a }}", {}, ["b", "e"]),
            ("{{ ('a=b&c=d&a=e' | qs(list=False)).a }}", {}, "b"),
    ),
)
@pytest.mark.asyncio
async def test_jinja_environment(template: str, context: dict[str, Any], expected_rendered: Any) -> None:
    """
    Test that the Jinja environment is correctly set up and can render templates.
    """
    assert_that(await JINJA_ENV.from_string(template).render_async(**context)).is_equal_to(expected_rendered)


@pytest.mark.asyncio
async def test_jinja_store() -> None:
    store = StoredResult()
    assert_that(await JINJA_ENV.from_string("{{ '123' | int | store('my_var') }}").render_async(storedResult=store)).is_equal_to(
        123
    )
    assert_that(await JINJA_ENV.from_string("{{ storedResult.my_var }}").render_async(storedResult=store)).is_equal_to(123)

    with pytest.raises(ItemNotStoredError):
        await JINJA_ENV.from_string("{{ storedResult.non_existent }}").render_async(storedResult=store)
