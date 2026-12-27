"""Typed configuration for Threadkeep apps and adapters."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from threadkeep_adapters.alignment import RecallEvaluation, configured_policy, read_evaluation
from threadkeep_core.policy import PolicyConfig
from threadkeep_runtime.memory import BASELINE, RecallPolicy


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class ThreadkeepSettings:
    env: str = "development"
    auth_mode: str = "local_dev"
    local_dev_secret: str = field(default="local-dev-only-secret-change-me-32bytes!", repr=False)
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_jwks_url: str = ""

    database_url: str = field(
        default="postgresql+psycopg://threadkeep_app:threadkeep_app@localhost:5432/threadkeep",
        repr=False,
    )
    database_admin_url: str = field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/threadkeep", repr=False
    )

    temporal_target: str = "localhost:7233"
    temporal_namespace: str = "default"
    workflow_task_queue: str = "threadkeep-workflow"
    model_task_queue: str = "threadkeep-model"
    privileged_tools_task_queue: str = "threadkeep-privileged-tools"

    model_provider: str = "fixture"
    model_name: str = "fixture-deterministic-v1"
    enable_deterministic_fast_path: bool = True
    enable_live_chat: bool = False
    enable_live_decisions: bool = False
    openai_base_url: str = ""
    openai_api_key: str = field(default="", repr=False)
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3-flash-preview"
    gemini_thinking_level: str = "low"
    mistral_api_key: str = field(default="", repr=False)
    mistral_nano_model: str = "mistral-5-nano"
    mistral_flash_model: str = "mistral-5-flash"
    mistral_model: str = "mistral-5-nano"
    mistral_base_url: str = "https://api.mistral.ai/v1"

    artifact_backend: str = "local"
    artifact_dir: Path = Path(".threadkeep-data/artifacts")
    artifact_signing_secret: str = field(default="local-artifact-signing-secret", repr=False)
    s3_bucket: str = ""
    s3_endpoint_url: str = ""

    writes_disabled: bool = False
    allowed_destinations: frozenset[str] = field(
        default_factory=lambda: frozenset({"local-review", "local-staging-inbox"})
    )
    enable_pgvector: bool = False
    enable_mem0: bool = False
    memory_policy: RecallPolicy = BASELINE
    memory_evaluation: RecallEvaluation | None = None

    otel_enabled: bool = False
    otel_endpoint: str = "http://localhost:4317"
    metrics_port: int = 9091

    def validate_security(self) -> None:
        """Fail closed if local dev auth is configured in production or staging."""
        if self.env.lower() in {"production", "prod", "staging"} and self.auth_mode == "local_dev":
            raise RuntimeError(
                "Refusing to start: local_dev auth fixture is forbidden in production/staging."
            )

    def to_policy_config(self) -> PolicyConfig:
        return PolicyConfig(
            writes_disabled=self.writes_disabled,
            allowed_destinations=self.allowed_destinations,
        )

    @classmethod
    def from_env(cls) -> ThreadkeepSettings:
        load_dotenv(override=False)
        dests_raw = os.environ.get(
            "THREADKEEP_ALLOWED_DESTINATIONS", "local-review,local-staging-inbox"
        )
        dests = frozenset(d.strip() for d in dests_raw.split(",") if d.strip())
        provider = os.environ.get("THREADKEEP_MODEL_PROVIDER", "fixture")
        gemini_model = os.environ.get("THREADKEEP_GEMINI_MODEL", "gemini-3-flash-preview")
        mistral_nano = os.environ.get("THREADKEEP_MISTRAL_NANO_MODEL", "mistral-5-nano")
        mistral_flash = os.environ.get("THREADKEEP_MISTRAL_FLASH_MODEL", "mistral-5-flash")
        mistral_model = os.environ.get("THREADKEEP_MISTRAL_MODEL", mistral_nano)
        if provider == "mistral":
            default_model = mistral_model
        elif provider == "gemini":
            default_model = gemini_model
        else:
            default_model = "fixture-deterministic-v1"
        desktop = (
            _env_bool("THREADKEEP_INTERACTIVE_DESKTOP")
            and os.environ.get("THREADKEEP_ENV", "development") == "development"
            and os.environ.get("THREADKEEP_AUTH_MODE", "local_dev") == "local_dev"
            and os.environ.get("THREADKEEP_API_HOST", "127.0.0.1")
            in {"127.0.0.1", "localhost", "::1"}
        )
        settings = cls(
            env=os.environ.get("THREADKEEP_ENV", "development"),
            auth_mode=os.environ.get("THREADKEEP_AUTH_MODE", "local_dev"),
            local_dev_secret=os.environ.get(
                "THREADKEEP_LOCAL_DEV_SECRET", "local-dev-only-secret-change-me-32bytes!"
            ),
            oidc_issuer=os.environ.get("THREADKEEP_OIDC_ISSUER", ""),
            oidc_audience=os.environ.get("THREADKEEP_OIDC_AUDIENCE", ""),
            oidc_jwks_url=os.environ.get("THREADKEEP_OIDC_JWKS_URL", ""),
            database_url=os.environ.get(
                "THREADKEEP_DATABASE_URL",
                "postgresql+psycopg://threadkeep_app:threadkeep_app@localhost:5432/threadkeep",
            ),
            database_admin_url=os.environ.get(
                "THREADKEEP_DATABASE_ADMIN_URL",
                "postgresql+psycopg://postgres:postgres@localhost:5432/threadkeep",
            ),
            temporal_target=os.environ.get("THREADKEEP_TEMPORAL_TARGET", "localhost:7233"),
            temporal_namespace=os.environ.get("THREADKEEP_TEMPORAL_NAMESPACE", "default"),
            model_provider=provider,
            model_name=os.environ.get("THREADKEEP_MODEL_NAME", default_model),
            enable_live_chat=_env_bool("THREADKEEP_ENABLE_LIVE_CHAT"),
            enable_live_decisions=_env_bool(
                "THREADKEEP_ENABLE_LIVE_DECISIONS",
                desktop,
            ),
            enable_deterministic_fast_path=_env_bool(
                "THREADKEEP_ENABLE_DETERMINISTIC_FAST_PATH", True
            ),
            openai_base_url=os.environ.get("THREADKEEP_OPENAI_BASE_URL", ""),
            openai_api_key=os.environ.get("THREADKEEP_OPENAI_API_KEY", ""),
            gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
            gemini_model=gemini_model,
            gemini_thinking_level=os.environ.get("THREADKEEP_GEMINI_THINKING_LEVEL", "low"),
            mistral_api_key=os.environ.get("MISTRAL_API_KEY") or os.environ.get("MISTRAL_API", ""),
            mistral_nano_model=mistral_nano,
            mistral_flash_model=mistral_flash,
            mistral_model=mistral_model,
            mistral_base_url=os.environ.get(
                "THREADKEEP_MISTRAL_BASE_URL", "https://api.mistral.ai/v1"
            ),
            artifact_backend=os.environ.get("THREADKEEP_ARTIFACT_BACKEND", "local"),
            artifact_dir=Path(
                os.environ.get("THREADKEEP_ARTIFACT_DIR", ".threadkeep-data/artifacts")
            ),
            artifact_signing_secret=os.environ.get(
                "THREADKEEP_ARTIFACT_SIGNING_SECRET", "local-artifact-signing-secret"
            ),
            s3_bucket=os.environ.get("THREADKEEP_S3_BUCKET", ""),
            s3_endpoint_url=os.environ.get("THREADKEEP_S3_ENDPOINT_URL", ""),
            writes_disabled=_env_bool("THREADKEEP_WRITES_DISABLED", False),
            allowed_destinations=dests,
            enable_pgvector=_env_bool("THREADKEEP_ENABLE_PGVECTOR", False),
            enable_mem0=_env_bool(
                "THREADKEEP_ENABLE_MEM0", desktop and Path(".threadkeep-data/mem0/ready").is_file()
            ),
            memory_evaluation=read_evaluation() if desktop else None,
            memory_policy=configured_policy(
                os.environ.get("THREADKEEP_MEMORY_POLICY"), desktop=desktop
            ),
            otel_enabled=_env_bool("THREADKEEP_OTEL_ENABLED", False),
            otel_endpoint=os.environ.get(
                "THREADKEEP_OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317"
            ),
            metrics_port=int(os.environ.get("THREADKEEP_METRICS_PORT", "9091")),
        )
        settings.validate_security()
        return settings
