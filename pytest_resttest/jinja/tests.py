from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from typing import Any

from pytest_resttest.jinja.env import JINJA_ENV
from pytest_resttest.jinja.filters import (
    filter_date,
    filter_datetime,
    filter_regex_match,
    filter_regex_search,
    filter_time,
    filter_timedelta,
)


def test_is_datetime(value: Any) -> bool:
    """
    Jinja2 test to check if a value is a datetime object.

    Args:
        value: The value to check.

    Returns:
        True if the value is a datetime object, False otherwise.

    """
    if isinstance(value, str):
        try:
            value = filter_datetime(value)
        except (ValueError, TypeError):
            return False

    return isinstance(value, datetime)


def test_is_date(value: Any) -> bool:
    """
    Jinja2 test to check if a value is a date object.

    Args:
        value: The value to check.

    Returns:
        True if the value is a date object, False otherwise.

    """
    if isinstance(value, str):
        try:
            value = filter_date(value)
        except (ValueError, TypeError):
            return False

    return isinstance(value, date)


def test_is_time(value: Any) -> bool:
    """
    Jinja2 test to check if a value is a time object.

    Args:
        value: The value to check.

    Returns:
        True if the value is a time object, False otherwise.

    """
    if isinstance(value, str):
        try:
            value = filter_time(value)
        except (ValueError, TypeError):
            return False

    return isinstance(value, time)


def test_is_timedelta(value: Any) -> bool:
    """
    Jinja2 test to check if a value is a timedelta object.

    Args:
        value: The value to check.

    Returns:
        True if the value is a timedelta object, False otherwise.

    """
    if isinstance(value, str):
        try:
            value = filter_timedelta(value)
        except (ValueError, TypeError):
            return False

    return isinstance(value, timedelta)


def test_in_last(
    value: datetime | str,
    *,
    days: int = 0,
    seconds: int = 0,
    microseconds: int = 0,
    milliseconds: int = 0,
    minutes: int = 0,
    hours: int = 0,
    weeks: int = 0,
) -> bool:
    """
    Jinja2 test to check if a datetime value is within given timedelta

    Args:
        value: The datetime value or string to check.
        days: Number of days for the timedelta.
        seconds: Number of seconds for the timedelta.
        microseconds: Number of microseconds for the timedelta.
        milliseconds: Number of milliseconds for the timedelta.
        minutes: Number of minutes for the timedelta.
        hours: Number of hours for the timedelta.
        weeks: Number of weeks for the timedelta.

    Returns:
        True if the datetime value is within the given timedelta from now, False otherwise.

    Raises:
        TypeError: If the value is not a datetime object or a valid datetime string.
    """
    if isinstance(value, str):
        value = filter_datetime(value)

    if not isinstance(value, datetime):
        raise TypeError("value must be a datetime object")

    diff = (datetime.now(tz=value.tzinfo) - value).total_seconds()
    return (
        diff
        <= timedelta(
            days=days,
            seconds=seconds,
            microseconds=microseconds,
            milliseconds=milliseconds,
            minutes=minutes,
            hours=hours,
            weeks=weeks,
        ).total_seconds()
    )


def test_tzaware(value: Any) -> bool:
    """
    Jinja2 test to check if a value is timezone-aware datetime.

    Args:
        value: The value to check.

    Returns:
        True if the value is a timezone-aware datetime, False otherwise.

    """
    if not isinstance(value, datetime):
        value = filter_datetime(value)

    return value.tzinfo is not None


def test_is_array(value: Any) -> bool:
    """
    Jinja2 test to check if a value is an array (list).

    Args:
        value: The value to check.

    Returns:
        True if the value is an array, False otherwise.

    """
    return isinstance(value, Iterable) and not isinstance(value, (str, bytes))


JINJA_ENV.tests.update({
    "datetime": test_is_datetime,
    "date": test_is_date,
    "time": test_is_time,
    "timedelta": test_is_timedelta,
    "in_last": test_in_last,
    "tzaware": test_tzaware,
    "array": test_is_array,
    "regex_match": filter_regex_match,
    "regex_search": filter_regex_search,
})
