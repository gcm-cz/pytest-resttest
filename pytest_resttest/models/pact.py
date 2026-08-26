"""Suite-level Pact models.

``PactMeta`` lives here rather than in ``test_types/pact/models.py`` because ``Suite`` declares it
as a field. Importing anything under ``test_types`` from ``models.suite`` executes
``test_types/__init__.py``, which imports ``db.database_query``, which imports ``Suite`` back — a
circular import. ``test_types/pact/models.py`` re-exports it so the pact package remains the
natural place to import it from.
"""

from __future__ import annotations

from pytest_resttest.models.base import BaseModel


class PactMeta(BaseModel):
    """Consumer and provider names written into a recorded contract file."""

    consumer: str
    provider: str
