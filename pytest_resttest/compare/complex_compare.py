from typing import Any, Sequence

from assertpy import assert_that

from pytest_resttest.compare.partial import PartialList, Unsorted
from pytest_resttest.jinja.evaluate import evaluate_jinja, is_template_string


def prefix_from_path(path: str) -> str:
    """Generate a prefix for error messages based on the path."""

    return f"{path}: " if path else ""


def compare_dicts(
    expected: dict[str, Any], actual: Any, partial_content: bool, context: dict[str, Any], path: str = ""
) -> list[str]:
    """Compare two dictionaries, recursively."""

    errors: list[str] = []
    prefix = prefix_from_path(path)

    if not isinstance(actual, dict):
        errors.append(f"{prefix}Expected dict, got {type(actual)}")
        return errors

    for key, value in expected.items():
        if key not in actual:
            errors.append(f"{prefix}Key {key} not found in actual dict")
            continue

        errors.extend(
            complex_compare(
                value,
                actual[key],
                partial_content,
                context,
                f"{path}.{key}" if path else key,
            )
        )

    if not partial_content:
        for key in actual:
            if key not in expected:
                errors.append(f"{prefix}Key {key} was not expected.")

    return errors


def compare_unsorted_lists(
    expected: Unsorted,
    actual: Sequence[Any],
    partial_content: bool,
    context: dict[str, Any],
    path: str = "",
) -> list[str]:
    """Compare two lists, without considering the order of items. Tries to find minimal differences."""

    errors: list[str] = []
    prefix = prefix_from_path(path)

    actual = list(actual)
    for i, value in enumerate(expected):
        min_errors = None
        min_idx = None

        if not actual:
            # If actual is empty, we cannot find a match.
            errors.append(f"{prefix}Expected item {value!r} not found in actual list.")
            continue

        for j, actual_value in enumerate(actual):
            err = complex_compare(value, actual_value, partial_content, context, f"{path}[{i}]")
            if min_errors is None or len(err) < len(min_errors):
                min_errors = err
                min_idx = j

            if not err:
                # "consume" item that matches expected.
                actual.pop(j)
                break
        else:
            if min_idx is not None:
                actual.pop(min_idx)

        if min_errors:
            errors.extend(min_errors)

    if not isinstance(expected, PartialList):
        if actual:
            errors.append(f"{prefix}Actual list contains unexpected items: {actual}")

    return errors


def compare_lists(
    expected: Sequence[Any],
    actual: Any,
    partial_content: bool,
    context: dict[str, Any],
    path: str = "",
) -> list[str]:
    """Compare two lists, recursively."""

    errors: list[str] = []
    prefix = prefix_from_path(path)

    if not isinstance(actual, Sequence) and not isinstance(expected, (str, bytes)):
        errors.append(f"{prefix}Expected list, got {type(actual)}")
        return errors

    if len(expected) != len(actual) and not isinstance(expected, PartialList):
        errors.append(f"{prefix}Expected list of length {len(expected)}, got {len(actual)}")
        return errors

    if isinstance(expected, Unsorted):
        errors.extend(compare_unsorted_lists(expected, actual, partial_content, context, path))

    else:
        for i, value in enumerate(expected):
            errors.extend(complex_compare(value, actual[i], partial_content, context, f"{path}[{i}]"))

    return errors


def complex_compare(
    expected: Any,
    actual: Any,
    partial_content: bool,
    context: dict[str, Any],
    path: str = "",
) -> list[str]:
    """
    Compare two structures, recursively. Supports comparing all the special data types from the models submodule.
    :param expected: Expected response with optional advanced validation models.
    :param actual: Actual response received from the REST API.
    :param partial_content: Validate only partial content for dicts. That means, only keys that are present in the expected
      response are validated, the rest is ignored.
    :param context: Context for Jinja evaluation. Used to evaluate Jinja expressions in the expected response.
    :param path: Path to the currently compared item. Used to construct meaningful error messages. You don't need to pass
      this, it's used internally.
    :return:  List of error messages, if comparison was not successful. Empty list if expected equals actual.
    """
    errors: list[str] = []

    prefix = prefix_from_path(path)

    if isinstance(expected, str) and is_template_string(expected):
        original_expected = expected
        try:
            expected = evaluate_jinja(
                expected,
                {
                    **context,
                    "value": actual,
                },
            )

            if expected is False:
                return [f"{prefix}Template {original_expected!r} evaluated as False, with actual value {actual!r}"]

            if expected is True:
                return []
        except AssertionError:
            raise
        except Exception as exc:  # pylint: disable=broad-except
            return [f"{prefix}Error evaluating template {original_expected!r}: {exc!s}"]

    if isinstance(expected, dict):
        errors.extend(compare_dicts(expected, actual, partial_content, context, path))

    elif isinstance(expected, Sequence) and not isinstance(expected, (str, bytes)):
        errors.extend(compare_lists(expected, actual, partial_content, context, path))

    else:
        try:
            assert_that(actual).is_equal_to(expected)
        except AssertionError as exc:
            errors.append(f"{prefix}{exc!s}")

    return errors


def assert_complex(
    expected: Any,
    actual: Any,
    partial_content: bool,
    context: dict[str, Any],
    path: str = "",
) -> None:
    """
    Assert that two structures are equal, using complex comparison.
    :param expected: Expected response with optional advanced validation models.
    :param actual: Actual response received from the REST API.
    :param partial_content: Validate only partial content for dicts. That means, only keys that are present in the expected
      response are validated, the rest is ignored.
    :param context: Context for Jinja evaluation. Used to evaluate Jinja expressions in the expected response.
    :param path: Path to the currently compared item. Used to construct meaningful error messages. You don't need to pass
      this, it's used internally.
    """
    errors = complex_compare(expected, actual, partial_content, context, path)
    if errors:
        raise AssertionError("\n".join(errors))
