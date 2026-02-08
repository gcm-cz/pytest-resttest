from http import HTTPStatus
from io import StringIO
from typing import Any

import pytest

from pytest_resttest import Unsorted, PartialList
from pytest_resttest.lib.yaml import YAML


@pytest.mark.parametrize(
    "yaml,expected_class",
    [
        ("!unsorted [1, 2, 3]", Unsorted),
        ("!partial [1, 2, 3]", PartialList),
    ],
)
def test_load_types(yaml: str, expected_class: type[object]) -> None:
    io = StringIO(yaml)
    assert YAML().load(io).__class__ is expected_class


@pytest.mark.parametrize(
    "yaml,expected_data",
    [
        ("null", None),
        ("true", True),
        ("false", False),
        ("123", 123),
        ("12.34", 12.34),
        ("some string", "some string"),
        ("[1, 2, 3]", [1, 2, 3]),
        ("{a: 1, b: 2}", {"a": 1, "b": 2}),
    ],
)
def test_load(yaml: str, expected_data: Any) -> None:
    io = StringIO(yaml)
    assert YAML().load(io) == expected_data


@pytest.mark.parametrize(
    "data,expected_yaml",
    [
        (
                Unsorted([1, 2, 3]),
                """!unsorted
- 1
- 2
- 3
""",
        ),
        (
                PartialList([1, 2, 3]),
                """!partial
- 1
- 2
- 3
""",
        ),
        (
                None,
                """null
...
""",
        ),
        (
                HTTPStatus.OK,
                """200
...
""",
        ),
    ],
)
def test_dump(data: Any, expected_yaml: str) -> None:
    io = StringIO()
    YAML().dump(data, io)
    assert io.getvalue() == expected_yaml
