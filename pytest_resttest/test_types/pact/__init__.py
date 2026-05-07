from pytest_resttest.models.suite import Suite
from pytest_resttest.test_types.pact.contract import PactContractsTest, PactInteractionTest

Suite.register_test_type(PactContractsTest)

__all__ = ["PactContractsTest", "PactInteractionTest"]
