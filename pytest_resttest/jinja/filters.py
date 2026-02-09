import re
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from typing import Any, Literal, overload
from urllib.parse import SplitResult, parse_qs, parse_qsl, urlencode, urlsplit

import isodate
from jinja2.exceptions import TemplateRuntimeError
from jinja2.runtime import Context
from jinja2.utils import pass_context  # type: ignore[attr-defined]

from pytest_resttest.compare.partial import PartialList, Unsorted
from pytest_resttest.jinja.env import JINJA_ENV


def filter_datetime(value: Any) -> datetime:
    """
    Jinja2 filter to convert a value to a datetime object.

    Args:
        value: The value to convert.

    Returns:
        A datetime object.

    Raises:
        TypeError: If the value cannot be converted to a datetime.
    """
    if isinstance(value, datetime):
        return value

    if not isinstance(value, str):
        raise TypeError(f"Invalid value for datetime: {value}")

    return isodate.isodatetime.parse_datetime(value)


def filter_date(value: Any) -> date:
    """
    Jinja2 filter to convert a value to a date object.

    Args:
        value: The value to convert.

    Returns:
        A date object.

    Raises:
        TypeError: If the value cannot be converted to a date.
    """
    if isinstance(value, date):
        return value

    if not isinstance(value, str):
        raise TypeError(f"Invalid value for date: {value}")

    return isodate.isodates.parse_date(value)


def filter_time(value: Any) -> time:
    """
    Jinja2 filter to convert a value to a time object.

    Args:
        value: The value to convert.

    Returns:
        A time object.

    Raises:
        TypeError: If the value cannot be converted to a time.
    """
    if isinstance(value, time):
        return value

    if not isinstance(value, str):
        raise TypeError(f"Invalid value for time: {value}")

    return isodate.isotime.parse_time(value)


def filter_timedelta(value: Any) -> timedelta:
    """
    Jinja2 filter to convert a value to a timedelta object.

    Args:
        value: The value to convert.

    Returns:
        A timedelta object.

    Raises:
        TypeError: If the value cannot be converted to a timedelta.
    """
    if isinstance(value, timedelta):
        return value

    if isinstance(value, (int, float)):
        return timedelta(seconds=value)

    if not isinstance(value, str):
        raise TypeError(f"Invalid value for timedelta: {value}")

    duration = isodate.parse_duration(value, as_timedelta_if_possible=True)
    if not isinstance(duration, timedelta):
        raise TypeError(f"Invalid value for timedelta: {value}")

    return duration


def filter_regex_match(value: Any, pattern: str) -> bool:
    """
    Jinja2 filter to check if a value matches a regex pattern.

    Args:
        value: The value to check.
        pattern: The regex pattern to match against.

    Returns:
        True if the value matches the pattern, False otherwise.
    """
    return bool(re.match(pattern, str(value)))


def filter_regex_search(value: Any, pattern: str) -> bool:
    """
    Jinja2 filter to check if a value contains a regex pattern.

    Args:
        value: The value to check.
        pattern: The regex pattern to search for.

    Returns:
        True if the pattern is found in the value, False otherwise.
    """
    return bool(re.search(pattern, str(value)))


@pass_context
def filter_store(context: Context, value: Any, name: str) -> Any:
    """
    Jinja2 filter to store a value in the context's storedResult dictionary.

    Args:
        context: The Jinja2 context.
        value: The value to store.
        name: The name under which to store the value.

    Returns:
        Value without modification.

    Raises:
        TemplateRuntimeError: If storedResult is not available in the context.
    """
    if "storedResult" not in context:
        raise TemplateRuntimeError("No storedResult available in the context.")

    context["storedResult"][name] = value
    return value


def filter_unsorted(value: Any) -> Any:
    """
    Jinja2 filter to return the value without modification.
    This is used to ensure that the value is not sorted.

    Args:
        value: The value to process.

    Returns:
        Unsorted wrapper around the value.

    Raises:
        TypeError: If the value is not iterable.
    """
    if not isinstance(value, Iterable):
        raise TypeError(f"Value {value} is not iterable and cannot be marked as unsorted.")

    return Unsorted(list(value))


def filter_partial_list(value: Any) -> Any:
    """
    Jinja2 filter to return the value as a partial list.
    This is used to ensure that the value can contain additional items.

    Args:
        value: The value to process.

    Returns:
        PartialList wrapper around the value.

    Raises:
        TypeError: If the value is not iterable.
    """
    if not isinstance(value, Iterable):
        raise TypeError(f"Value {value} is not iterable and cannot be marked as partial list.")

    return PartialList(list(value))


def filter_isoformat(value: Any) -> str:
    """
    Jinja2 filter to convert a value to an ISO 8601 formatted string.

    Args:
        value: The value to convert.

    Returns:
        An ISO 8601 formatted string.

    Raises:
        TypeError: If the value cannot be converted to ISO format.
    """
    if not isinstance(value, (datetime, date, time)):
        raise TypeError(f"Value {value} cannot be converted to ISO format.")

    return value.isoformat()


def filter_url(value: Any) -> SplitResult:
    """
    Jinja2 filter to parse a URL and return its components.

    Args:
        value: The URL string to parse.

    Returns:
        A object containing the following URL components:
            - scheme
            - netloc
            - path
            - query
            - fragment
            - username
            - password
            - hostname
            - port

    """
    return urlsplit(value)


@overload
def filter_qs(value: dict[str, Any]) -> str: ...


@overload
def filter_qs(value: str | SplitResult, *, list: Literal[True]) -> dict[str, list[Any]]: ...


@overload
def filter_qs(value: str | SplitResult, *, list: bool = True) -> dict[str, Any]: ...


def filter_qs(
    value: dict[str, Any] | SplitResult | str,
    *,
    list: bool = True,  # noqa: A002
) -> str | dict[str, Any]:
    """
    Jinja2 filter to convert a dictionary to a query string and vice-versa.

    Args:
        value: The value to convert.
            If the values is dict, it will be converted to a query string.
            If the value is a string, it will be parsed as a query string.
            If the value is a SplitResult returned by `url` filter, its `query` attribute will be used for parsing (as string),
                so the result is a parsed query string.
        list: If True, the filter will accept multiple values for the same key and return them as lists. If False, only the
            first value for each key will be returned.

    Returns:
        A query string or a dictionary of query parameters, depending on input.

    Raises:
        ValueError: If the value cannot be converted to a query string.
    """
    if isinstance(value, dict):
        return urlencode(value)

    if isinstance(value, SplitResult):
        value = value.query

    if isinstance(value, str):
        # If the value is a string, we assume it's already a query string.
        parsed = parse_qs(value, strict_parsing=True, errors="strict")
        if not list:
            # If multiple values are not accepted, we take the first value for each key.
            return {k: v[0] for k, v in parsed.items()}

        return parsed

    raise ValueError(f"Value {value} cannot be converted to query string.")


@overload
def filter_qsl(value: Iterable[tuple[str, Any]]) -> str: ...


@overload
def filter_qsl(value: str | SplitResult) -> list[tuple[str, Any]]: ...


def filter_qsl(value: Iterable[tuple[str, Any]] | str | SplitResult) -> str | list[tuple[str, Any]]:
    """
    Jinja2 filter to convert a list of key-value pairs to a query string.

    Args:
        value: The value to convert.
            If the value is an iterable of key-value pairs, it will be converted to a query string.
            If the value is a string, it will be parsed as a query string.
            If the value is a SplitResult returned by `url` filter, its `query`
                attribute will be used for parsing (as string), so the result is a parsed query string.

    Returns:
        A query string or a list of key-value pairs, depending on input.

    Raises:
        ValueError: If the value cannot be converted to a query string.
    """
    if isinstance(value, SplitResult):
        value = value.query

    if isinstance(value, str):
        # If the value is a string, we assume it's already a query string.
        return parse_qsl(value, strict_parsing=True, errors="strict")

    if isinstance(value, Iterable):
        return urlencode(list(value))

    raise ValueError(f"Value {value} cannot be converted to query string.")


JINJA_ENV.filters.update({
    "datetime": filter_datetime,
    "date": filter_date,
    "time": filter_time,
    "timedelta": filter_timedelta,
    "isoformat": filter_isoformat,
    "regex_match": filter_regex_match,
    "regex_search": filter_regex_search,
    "store": filter_store,
    "unsorted": filter_unsorted,
    "partial_list": filter_partial_list,
    "url": filter_url,
    "qs": filter_qs,
    "qsl": filter_qsl,
})
