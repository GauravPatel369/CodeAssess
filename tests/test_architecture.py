"""The rules that make this a set of microservices, checked mechanically.

A split like this decays quietly: one convenient import of another service's
module, one foreign key "just for this report", and the services are coupled
again while still looking separate. These tests fail the build instead.
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

import pytest
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

ROOT = Path(__file__).resolve().parent.parent
SERVICES = sorted(p.name for p in (ROOT / "services").iterdir() if p.is_dir())
WITH_DB = [s for s in SERVICES if (ROOT / "services" / s / f"{s}_service" / "models.py").exists()]
DIALECT = postgresql.dialect()


def py_files(service: str) -> list[Path]:
    return [p for p in (ROOT / "services" / service).rglob("*.py") if "alembic" not in p.parts]


def tables(service: str) -> list:
    models = importlib.import_module(f"{service}_service.models")
    return list(models.Base.metadata.sorted_tables)


# ------------------------------------------------------------- boundaries ---


@pytest.mark.parametrize("service", SERVICES)
def test_no_service_imports_another_service(service: str) -> None:
    """Services share code only through libs/common, and talk over HTTP or events."""
    others = {f"{s}_service" for s in SERVICES} - {f"{service}_service"}
    offences = []
    for path in py_files(service):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                if name.split(".")[0] in others:
                    offences.append(f"{path.relative_to(ROOT)}: imports {name}")
    assert not offences, "\n".join(offences)


@pytest.mark.parametrize("service", WITH_DB)
def test_foreign_keys_stay_inside_the_service(service: str) -> None:
    """A foreign key cannot cross databases; ids from other services are plain columns."""
    own = {t.name for t in tables(service)}
    crossing = [
        f"{t.name}.{fk.parent.name} -> {fk.target_fullname}"
        for t in tables(service)
        for fk in t.foreign_keys
        if fk.column.table.name not in own
    ]
    assert not crossing, crossing


def test_each_service_has_its_own_database() -> None:
    names = {}
    for service in WITH_DB:
        config = importlib.import_module(f"{service}_service.config")
        names[service] = config.settings.postgres_db
    assert len(set(names.values())) == len(names), names


@pytest.mark.parametrize("service", WITH_DB)
def test_each_service_has_a_baseline_migration(service: str) -> None:
    versions = ROOT / "services" / service / "alembic" / "versions"
    assert list(versions.glob("*.py")), f"{service} has no migrations"


# -------------------------------------------------------- schema invariants ---


@pytest.mark.parametrize("service", WITH_DB)
def test_schema_compiles_and_follows_the_house_rules(service: str) -> None:
    problems: list[str] = []
    for table in tables(service):
        str(CreateTable(table).compile(dialect=DIALECT))
        col_types = {c.name: c.type for c in table.columns}

        for column in table.columns:
            # Enum VALUES, not names: see docs/14-bugs-found.md #1.
            if isinstance(column.type, SAEnum) and any(v != v.lower() for v in column.type.enums):
                problems.append(f"{table.name}.{column.name} stores uppercase enum names")

        for constraint in table.constraints:
            if constraint.name is None:
                problems.append(f"{table.name}: unnamed {type(constraint).__name__}")

        for fk in table.foreign_keys:
            if fk.ondelete is None:
                problems.append(f"{table.name}.{fk.parent.name}: FK without ON DELETE")

        for index in table.indexes:
            sql = str(CreateIndex(index).compile(dialect=DIALECT))
            if "WHERE" not in sql:
                continue
            predicate = sql.split("WHERE", 1)[1]
            pairs = re.findall(r"(\w+)\s*(?:=|<>)\s*'([^']+)'", predicate)
            for col, group in re.findall(r"(\w+) IN \(([^)]*)\)", predicate):
                pairs += [(col, lit) for lit in re.findall(r"'([^']+)'", group)]
            for col, literal in pairs:
                col_type = col_types.get(col)
                if isinstance(col_type, SAEnum) and literal not in col_type.enums:
                    problems.append(f"{index.name}: '{literal}' can never match {col}")
    assert not problems, "\n".join(problems)


# ------------------------------------------------------------------ events ---


def consumers() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for service in SERVICES:
        try:
            worker = importlib.import_module(f"{service}_service.worker")
        except ModuleNotFoundError:
            continue
        for event_type in worker.build_worker().handlers:
            found.setdefault(str(event_type), []).append(service)
    return found


STAGED = re.compile(r"add_event\([^)]*?EventType\.(\w+)", re.S)


def producers() -> dict[str, list[str]]:
    from codeassess_common.events import EventType

    found: dict[str, list[str]] = {}
    for service in SERVICES:
        for path in py_files(service):
            for name in STAGED.findall(path.read_text("utf-8")):
                found.setdefault(str(EventType[name]), []).append(service)
    return found


def test_every_event_has_a_producer_and_a_consumer() -> None:
    from codeassess_common.events import EventType

    made, used = producers(), consumers()
    for event_type in EventType:
        assert made.get(str(event_type)), f"nobody publishes {event_type}"
        assert used.get(str(event_type)), f"nobody consumes {event_type}"


def test_nobody_consumes_their_own_events() -> None:
    """A service reacting to itself through the broker should be a function call."""
    made, used = producers(), consumers()
    for event_type, services in used.items():
        assert not set(services) & set(made.get(event_type, [])), event_type


def test_every_consuming_worker_has_an_inbox() -> None:
    for service in SERVICES:
        try:
            worker = importlib.import_module(f"{service}_service.worker").build_worker()
        except ModuleNotFoundError:
            continue
        if worker.handlers:
            assert worker.inbox_model is not None, service


# --------------------------------------------------------------- contracts ---


def test_the_grader_speaks_the_execution_services_language() -> None:
    """The submission service builds this JSON; the execution service parses it."""
    import uuid

    from execution_service.schemas import EvaluateRequest
    from submission_service.grader import _evaluation_request

    body = _evaluation_request(
        {
            "submission_id": str(uuid.uuid4()),
            "question_id": str(uuid.uuid4()),
            "language": "python",
            "source_code": "print(1)",
            "answer": {},
            "is_dry_run": False,
        },
        {
            "type": "code",
            "payload": {},
            "test_cases": [
                {
                    "id": str(uuid.uuid4()),
                    "ordinal": 0,
                    "stdin": "",
                    "expected_stdout": "1",
                    "is_sample": True,
                    "weight": 1.0,
                }
            ],
            "time_limit_ms": 5000,
            "memory_limit_mb": 256,
        },
    )
    parsed = EvaluateRequest.model_validate(body)
    assert parsed.test_cases[0].expected_stdout == "1"


# ----------------------------------------------------------------- gateway ---


def test_every_public_route_is_reachable_through_the_gateway() -> None:
    conf = (ROOT / "gateway" / "nginx.conf").read_text(encoding="utf-8")
    locations = re.findall(r"location\s+(?:=\s+)?(/[^\s{]+)", conf)
    unrouted = []
    for service in SERVICES:
        app = importlib.import_module(f"{service}_service.main").app
        for route in app.routes:
            path = getattr(route, "path", "")
            if not (path.startswith("/api/") or path.startswith("/ws/")):
                continue
            if not any(path.startswith(loc.rstrip("/")) for loc in locations):
                unrouted.append(f"{service}: {path}")
    assert not unrouted, unrouted


def test_no_internal_route_is_public() -> None:
    for service in SERVICES:
        app = importlib.import_module(f"{service}_service.main").app
        for route in app.routes:
            path = getattr(route, "path", "")
            assert not (path.startswith("/api/") and "internal" in path), f"{service}: {path}"
