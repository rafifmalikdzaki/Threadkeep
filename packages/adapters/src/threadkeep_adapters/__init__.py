"""Threadkeep infrastructure adapters."""

from threadkeep_adapters.artifacts import LocalArtifactStore, S3ArtifactStore
from threadkeep_adapters.auth import Authenticator, AuthError
from threadkeep_adapters.config import ThreadkeepSettings
from threadkeep_adapters.db import Database
from threadkeep_adapters.model import (
    DeterministicFixtureModelAdapter,
    MalformedModelOutputError,
    PydanticAIGeminiModelAdapter,
    PydanticAIMistralModelAdapter,
    PydanticAIOpenAIModelAdapter,
    validate_or_repair_raw_decision,
)
from threadkeep_adapters.providers import (
    MockIdempotentInboxProvider,
    MockNonIdempotentInboxProvider,
    ProviderFaultConfig,
    SimulatedLostResponseError,
    SimulatedRateLimitError,
)
from threadkeep_adapters.repositories import (
    ApprovalConflictError,
    ClaimedOutboxRow,
    IdempotencyConflictError,
    IngressResult,
    OptimisticConcurrencyError,
    ThreadkeepRepository,
)
from threadkeep_adapters.telemetry import configure_telemetry

__all__ = [
    "ApprovalConflictError",
    "AuthError",
    "Authenticator",
    "ClaimedOutboxRow",
    "Database",
    "DeterministicFixtureModelAdapter",
    "IdempotencyConflictError",
    "IngressResult",
    "LocalArtifactStore",
    "MalformedModelOutputError",
    "MockIdempotentInboxProvider",
    "MockNonIdempotentInboxProvider",
    "OptimisticConcurrencyError",
    "ProviderFaultConfig",
    "PydanticAIGeminiModelAdapter",
    "PydanticAIMistralModelAdapter",
    "PydanticAIOpenAIModelAdapter",
    "S3ArtifactStore",
    "SimulatedLostResponseError",
    "SimulatedRateLimitError",
    "ThreadkeepRepository",
    "ThreadkeepSettings",
    "configure_telemetry",
    "validate_or_repair_raw_decision",
]
