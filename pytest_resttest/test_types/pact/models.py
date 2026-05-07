from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field

from pytest_resttest.models.base import BaseModel
from pytest_resttest.models.http_types import Cookies, Headers, HttpTarget, Query


class PactParty(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str


class PactProviderState(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str
    params: dict[str, Any] = Field(default_factory=dict)


class PactRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    method: str
    path: str
    headers: dict[str, str] | None = None
    query: dict[str, list[str]] | str | None = None
    body: Any | None = None


class PactResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: int
    headers: dict[str, str] | None = None
    body: Any | None = None
    matchingRules: dict[str, Any] | None = None  # noqa: N815


class PactInteraction(BaseModel):
    model_config = ConfigDict(extra="allow")

    description: str
    providerState: str | None = None  # noqa: N815
    providerStates: list[PactProviderState] | None = None  # noqa: N815
    request: PactRequest
    response: PactResponse

    def get_provider_states(self) -> list[PactProviderState]:
        if self.providerStates:
            return self.providerStates
        if self.providerState:
            return [PactProviderState(name=self.providerState)]
        return []


class PactContract(BaseModel):
    model_config = ConfigDict(extra="allow")

    consumer: PactParty
    provider: PactParty
    interactions: list[PactInteraction]
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def pact_version(self) -> str:
        return self.metadata.get("pactSpecification", {}).get("version", "2.0.0")


class PactStateSetup(BaseModel):
    target: HttpTarget | None = None
    endpoint: str


class PactContractsParams(BaseModel):
    contracts: str | list[str]
    target: HttpTarget | None = None
    headers: Headers | None = None
    cookies: Cookies | None = None
    query: Query | None = None
    partial: bool = True
    state_setup: PactStateSetup | None = None
