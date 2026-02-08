from __future__ import annotations


class MissingType:
    """Type representing missing value in comparison."""

    def __bool__(self) -> bool:
        return False


Missing = MissingType()
