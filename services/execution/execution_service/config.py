from __future__ import annotations

from typing import Literal

from pydantic import Field

from codeassess_common.config import ServiceSettings, use_settings

SandboxBackendName = Literal["docker", "subprocess"]


class ExecutionSettings(ServiceSettings):
    service_name: str = "execution-service"

    sandbox_backend: SandboxBackendName = "docker"
    sandbox_timeout_seconds: int = 10
    sandbox_compile_timeout_seconds: int = 20
    sandbox_memory_mb: int = 256
    sandbox_cpu_quota: float = 1.0
    sandbox_pids_limit: int = 64
    sandbox_tmpfs_mb: int = 32
    sandbox_max_output_bytes: int = 64 * 1024
    sandbox_pool_enabled: bool = True
    sandbox_pool_size_per_language: int = 2
    sandbox_pool_max_reuses: int = 50
    sandbox_enabled_languages: list[str] = Field(
        default_factory=lambda: ["python", "javascript", "cpp"]
    )

    # How many evaluations one replica runs at once. Beyond this, requests
    # wait for a slot rather than piling containers onto the host. Scale out
    # by adding replicas, not by raising this.
    execution_max_concurrency: int = 4


settings = use_settings(ExecutionSettings())
