from __future__ import annotations

import os

# Must be set before execution_service.config is imported anywhere.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("LOG_LEVEL", "CRITICAL")
os.environ.setdefault("SANDBOX_BACKEND", "subprocess")

import pytest


@pytest.fixture(scope="session")
def sandbox():
    # The subprocess backend applies rlimits through the POSIX-only `resource`
    # module. On Windows these tests skip (with this reason) rather than error;
    # they run on Linux/macOS and in CI.
    pytest.importorskip("resource", reason="subprocess sandbox needs POSIX (Linux/macOS)")
    from execution_service.sandbox import build_sandbox

    sb = build_sandbox("subprocess")
    yield sb
    sb.shutdown()
