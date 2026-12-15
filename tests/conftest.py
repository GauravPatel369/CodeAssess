"""Repo-level tests: they look at every service at once.

Each service's own tests live in services/<name>/tests and run in isolation.
These check the system's boundaries instead, so they need every service on
the import path. Their package names are distinct (auth_service, ...), so
importing all of them into one process is safe.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "libs" / "common"))
for service in sorted((ROOT / "services").iterdir()):
    if service.is_dir():
        sys.path.insert(0, str(service))

from codeassess_common.testing import prepare_test_env  # noqa: E402

prepare_test_env(AI_PROVIDER="fake", SANDBOX_BACKEND="subprocess")
