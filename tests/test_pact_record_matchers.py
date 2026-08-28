"""Unit tests for Pact matcher selection during recording."""

from __future__ import annotations

import re
from typing import Any

import pytest

from pytest_resttest.test_types.pact.record import IDEMPOTENT_METHODS, select_matchers

TYPE_RULE: dict[str, Any] = {"matchers": [{"match": "type"}]}

# Values the recorder must classify as a date or datetime and emit a regex matcher for.
DATETIME_VALUES = [
    "2026-08-28T04:58:41",  # whole-second datetime
    "2026-08-28T04:58:41.547191",  # fractional seconds
    "2026-08-28T04:58:41.547191Z",  # fractional seconds + Z -- the bug report's exact case
    "2026-08-28T04:58:41Z",  # whole seconds + Z
    "2026-08-28T04:58:41+02:00",  # offset timezone
    "2026-08-28 04:58:41",  # space separator instead of T
    "2026-08-28",  # plain date
]

# Values that must NOT be classified as a date/datetime and so stay plain equality.
NON_DATETIME_VALUES = [
    "20260828045841",
    "not a date",
]


def test_plain_values_get_no_rules() -> None:
    """A body of stable non-id, non-date scalars records as pure equality."""
    assert select_matchers({"display": "badge", "count": 3}, None, []) == {}


def test_explicit_volatile_path_wins() -> None:
    """A path in volatile_paths is type-matched even when nothing else would flag it."""
    assert select_matchers({"rank": "a0z"}, None, ["$.rank"]) == {"$.rank": TYPE_RULE}


def test_probe_difference_marks_leaf_volatile() -> None:
    """A leaf whose value differs between the two probe bodies is type-matched."""
    rules = select_matchers({"id": 1, "name": "x"}, {"id": 2, "name": "x"}, [])
    assert rules == {"$.id": TYPE_RULE}


def test_probe_stable_leaf_stays_equality() -> None:
    """A leaf identical across both probe bodies keeps equality, even if id-named."""
    assert select_matchers({"id": 7}, {"id": 7}, []) == {}


def test_id_heuristic_applies_without_probe() -> None:
    """Without a probe body, integer id-like keys fall back to the name heuristic."""
    rules = select_matchers({"id": 1, "product_id": 2, "name": "x"}, None, [])
    assert rules == {"$.id": TYPE_RULE, "$.product_id": TYPE_RULE}


def test_id_heuristic_ignores_non_integer_ids() -> None:
    """A string id is not assumed volatile — subject ids are stable identifiers."""
    assert select_matchers({"subject_id": "user-42"}, None, []) == {}


def test_datetime_string_gets_regex_matcher() -> None:
    """An ISO-8601 datetime records a regex matcher rather than equality."""
    rules = select_matchers({"created_at": "2026-08-26T09:44:37"}, None, [])
    assert rules["$.created_at"]["matchers"][0]["match"] == "regex"


def test_date_string_gets_regex_matcher() -> None:
    """An ISO-8601 date records a regex matcher distinct from the datetime one."""
    rules = select_matchers({"planned_date": "2026-08-26"}, None, [])
    assert rules["$.planned_date"]["matchers"][0]["match"] == "regex"


def test_non_date_string_stays_equality() -> None:
    """A string that merely contains digits is not treated as a date."""
    assert select_matchers({"code": "20260826000010"}, None, []) == {}


def test_nested_paths_are_emitted_fully() -> None:
    """Rules for nested objects carry their whole dotted path."""
    rules = select_matchers({"product": {"id": 5, "name": "x"}}, None, [])
    assert rules == {"$.product.id": TYPE_RULE}


def test_array_leaves_collapse_to_wildcard() -> None:
    """One [*] rule covers a leaf across every element, so the contract survives growth."""
    body = {"fields": [{"id": 1, "label": "A"}, {"id": 2, "label": "B"}]}
    assert select_matchers(body, None, []) == {"$.fields[*].id": TYPE_RULE}


def test_wildcard_emitted_when_any_element_qualifies() -> None:
    """A leaf volatile in only one element still yields a single wildcard rule."""
    body = {"rows": [{"v": 1}, {"v": 2}]}
    probe = {"rows": [{"v": 1}, {"v": 99}]}
    assert select_matchers(body, probe, []) == {"$.rows[*].v": TYPE_RULE}


def test_top_level_array_body() -> None:
    """A list response body is walked the same way as an object body."""
    assert select_matchers([{"id": 1}], None, []) == {"$[*].id": TYPE_RULE}


def test_null_and_empty_containers_are_safe() -> None:
    """Nulls and empty containers produce no rules and do not raise."""
    assert select_matchers({"a": None, "b": [], "c": {}}, None, []) == {}


def test_probe_shape_mismatch_falls_back_to_heuristics() -> None:
    """If the probe body has a different shape, comparison is skipped for missing leaves."""
    rules = select_matchers({"id": 1, "extra": "x"}, {"id": 1}, [])
    assert rules == {}


def test_idempotent_methods_constant() -> None:
    """Only GET and HEAD are treated as safe to issue twice."""
    assert IDEMPOTENT_METHODS == frozenset({"GET", "HEAD"})


@pytest.mark.parametrize("value", DATETIME_VALUES)
def test_datetime_variants_get_regex_matcher(value: str) -> None:
    """Every ISO-8601 date/datetime shape -- fractional seconds, Z, offset, space separator --
    is classified and records a regex matcher, not equality."""
    rules = select_matchers({"created_at": value}, None, [])
    assert rules["$.created_at"]["matchers"][0]["match"] == "regex"


@pytest.mark.parametrize("value", NON_DATETIME_VALUES)
def test_non_datetime_strings_stay_equality(value: str) -> None:
    """A digit string with no date-like separators, or an unrelated string, is not a date."""
    assert select_matchers({"code": value}, None, []) == {}


@pytest.mark.parametrize("value", DATETIME_VALUES)
def test_emitted_regex_matches_the_recorded_value(value: str) -> None:
    """
    The binding invariant: any value the recorder classifies as a date/datetime must itself
    satisfy the regex it emits, under the same ``fullmatch`` semantics verification uses.

    This is the test that would have caught the original bug -- the recorder classified a
    fractional-second, Z-suffixed timestamp as a datetime (via a prefix ``re.match``) while
    emitting a pattern with no fractional-seconds or timezone support, so the very value just
    recorded failed verification (``re.fullmatch``) on the next run.
    """
    rules = select_matchers({"created_at": value}, None, [])
    matcher = rules["$.created_at"]["matchers"][0]
    assert matcher["match"] == "regex"
    assert re.fullmatch(matcher["regex"], value), f"{value!r} does not fullmatch its own emitted regex {matcher['regex']!r}"
