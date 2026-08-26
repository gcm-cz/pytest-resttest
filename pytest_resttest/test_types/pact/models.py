from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field

from pytest_resttest.models.base import BaseModel
from pytest_resttest.models.http_types import Cookies, Headers, HttpTarget, Query


class PactParty(BaseModel):
    """Consumer or provider party in a Pact contract."""

    model_config = ConfigDict(extra="allow")

    name: str


class PactProviderState(BaseModel):
    """Named provider state with optional params (v3 format)."""

    model_config = ConfigDict(extra="allow")

    name: str
    params: dict[str, Any] = Field(default_factory=dict)


class PactRequest(BaseModel):
    """HTTP request definition from a Pact interaction."""

    model_config = ConfigDict(extra="allow")

    method: str
    path: str
    headers: dict[str, str] | None = None
    query: dict[str, list[str]] | str | None = None
    body: Any | None = None


class PactResponse(BaseModel):
    """Expected HTTP response from a Pact interaction."""

    model_config = ConfigDict(extra="allow")

    status: int
    headers: dict[str, str] | None = None
    body: Any | None = None
    matchingRules: dict[str, Any] | None = None  # noqa: N815


class PactInteraction(BaseModel):
    """Single interaction (request/response pair) in a Pact contract."""

    model_config = ConfigDict(extra="allow")

    description: str
    providerState: str | None = None  # noqa: N815
    providerStates: list[PactProviderState] | None = None  # noqa: N815
    request: PactRequest
    response: PactResponse

    def get_provider_states(self) -> list[PactProviderState]:
        """Return provider states, normalizing v2 string to v3 list format."""
        if self.providerStates:
            return self.providerStates
        if self.providerState:
            return [PactProviderState(name=self.providerState)]
        return []


class PactContract(BaseModel):
    """Full Pact contract document with consumer, provider, and interactions."""

    model_config = ConfigDict(extra="allow")

    consumer: PactParty
    provider: PactParty
    interactions: list[PactInteraction]
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def pact_version(self) -> str:
        """Pact specification version from metadata, defaulting to 2.0.0."""
        return self.metadata.get("pactSpecification", {}).get("version", "2.0.0")


class PactStateSetup(BaseModel):
    """Config for the provider state setup/teardown endpoint."""

    target: HttpTarget | None = None
    endpoint: str


class PactContractsParams(BaseModel):
    """Parameters for the pact_contracts test type."""

    contracts: str | list[str]
    target: HttpTarget | None = None
    headers: Headers | None = None
    cookies: Cookies | None = None
    query: Query | None = None
    partial: bool = True
    state_setup: PactStateSetup | None = None


class PactMeta(BaseModel):
    """Consumer and provider names written into a recorded contract file."""

    consumer: str
    provider: str
