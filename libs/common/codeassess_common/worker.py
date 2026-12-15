"""The background process every service runs beside its API.

One loop does up to four things, depending on what the service needs:

1. ``loop_hook``  -- service-specific work, e.g. the grader claiming a job.
2. Outbox relay   -- publish this service's pending events.
3. Consumer       -- handle events from other services, idempotently.
4. Sweeps         -- periodic maintenance, run by exactly one worker at a time
                     thanks to a Postgres advisory lock.

Run it as many times as you want capacity. Workers coordinate only through
their service's database (SKIP LOCKED, advisory locks) and the broker's queue
semantics, so there is no leader election and no shared memory.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import FrameType
from typing import Any

from pika.adapters.blocking_connection import BlockingChannel
from pika.spec import Basic, BasicProperties
from sqlalchemy import text

from codeassess_common.broker import Broker
from codeassess_common.db import Database
from codeassess_common.events import Event
from codeassess_common.logging import configure_logging, get_logger, request_id_ctx
from codeassess_common.outbox import (
    Handler,
    OutboxEventMixin,
    ProcessedEventMixin,
    claim_event,
    relay_outbox,
)

log = get_logger(__name__)

POLL_INTERVAL_SECONDS = 1.0
RECONNECT_BACKOFF_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class Sweep:
    name: str
    fn: Callable[[], Any]
    every_seconds: float


class ServiceWorker:
    def __init__(
        self,
        *,
        name: str,
        db: Database,
        handlers: dict[str, Handler] | None = None,
        inbox_model: type[ProcessedEventMixin] | None = None,
        outbox_model: type[OutboxEventMixin] | None = None,
        sweeps: Sequence[Sweep] = (),
        sweep_lock_key: int | None = None,
        loop_hook: Callable[[str], bool] | None = None,
        on_start: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        if handlers and inbox_model is None:
            raise ValueError("a consuming worker needs an inbox table for idempotency")
        self.name = name
        self.db = db
        self.handlers = handlers or {}
        self.inbox_model = inbox_model
        self.outbox_model = outbox_model
        self.sweeps = tuple(sweeps)
        self.sweep_lock_key = sweep_lock_key
        self.loop_hook = loop_hook
        self.on_start = on_start
        self.on_stop = on_stop

        self.id = f"{socket.gethostname()}:{os.getpid()}"
        self._stopping = False
        self._last_swept: dict[str, float] = {}
        self._broker: Broker | None = None
        self._needs_broker = bool(self.handlers) or self.outbox_model is not None

    # ------------------------------------------------------------ lifecycle --

    def request_stop(self, signum: int, _frame: FrameType | None) -> None:
        """Finish the work in hand, then exit. A second signal forces it."""
        if self._stopping:
            log.warning("worker.force_quit", signal=signum)
            sys.exit(1)
        self._stopping = True
        log.info("worker.stopping", worker=self.name, signal=signum)

    def run(self) -> None:
        configure_logging()
        signal.signal(signal.SIGINT, self.request_stop)
        signal.signal(signal.SIGTERM, self.request_stop)
        if self.on_start:
            self.on_start()
        log.info(
            "worker.started",
            worker=self.name,
            worker_id=self.id,
            consumes=sorted(self.handlers),
            relays_outbox=self.outbox_model is not None,
            sweeps=[s.name for s in self.sweeps],
        )
        try:
            while not self._stopping:
                self._tick()
        finally:
            if self._broker is not None:
                self._broker.close()
            if self.on_stop:
                self.on_stop()
            log.info("worker.stopped", worker=self.name)

    def _tick(self) -> None:
        worked = False
        if self.loop_hook is not None:
            try:
                worked = self.loop_hook(self.id)
            except Exception as exc:
                log.exception("worker.loop_hook_failed", error=str(exc))
                time.sleep(POLL_INTERVAL_SECONDS)

        if self._needs_broker and not self._ensure_broker():
            time.sleep(RECONNECT_BACKOFF_SECONDS)
            return

        if self.outbox_model is not None:
            worked = self._relay() or worked

        self._run_due_sweeps()

        if self._broker is not None:
            try:
                # Wait for messages only when there was nothing else to do.
                self._broker.process(time_limit=0 if worked else POLL_INTERVAL_SECONDS)
            except Exception as exc:
                log.warning("broker.connection_lost", error=str(exc))
                self._broker.close()
                self._broker = None
        elif not worked:
            time.sleep(POLL_INTERVAL_SECONDS)

    # --------------------------------------------------------------- broker --

    def _ensure_broker(self) -> bool:
        if self._broker is not None and self._broker.is_open:
            return True
        broker = Broker()
        try:
            broker.connect()
            if self.handlers:
                queue = f"{self.db.settings.service_name}.events"
                broker.subscribe(queue, self.handlers.keys(), self._on_message)
        except Exception as exc:
            log.warning("broker.unavailable", error=str(exc), retry_in=RECONNECT_BACKOFF_SECONDS)
            broker.close()
            return False
        self._broker = broker
        return True

    def _relay(self) -> bool:
        assert self.outbox_model is not None and self._broker is not None
        try:
            with self.db.sync_scope() as session:
                return relay_outbox(session, self.outbox_model, self._broker) > 0
        except Exception as exc:
            # Rows stay unpublished and go out on a later tick.
            log.warning("outbox.relay_failed", error=str(exc))
            if self._broker is not None:
                self._broker.close()
                self._broker = None
            return False

    def _on_message(
        self,
        channel: BlockingChannel,
        method: Basic.Deliver,
        _props: BasicProperties,
        body: bytes,
    ) -> None:
        try:
            event = Event.model_validate(json.loads(body))
        except Exception as exc:
            # Unparseable: retrying will never help, so dead-letter it now.
            log.error("event.malformed", error=str(exc)[:200])
            channel.basic_reject(method.delivery_tag, requeue=False)
            return

        handler = self.handlers.get(event.type)
        token = request_id_ctx.set(event.correlation_id or event.id.hex)
        try:
            if handler is not None:
                assert self.inbox_model is not None
                with self.db.sync_scope() as session:
                    # Claim and effect commit together, or neither does.
                    if claim_event(session, self.inbox_model, event):
                        handler(session, event)
                    else:
                        log.info("event.duplicate_skipped", event_id=str(event.id), type=event.type)
            channel.basic_ack(method.delivery_tag)
        except Exception as exc:
            # Requeue; the quorum queue counts deliveries and dead-letters the
            # message once it exceeds the limit.
            log.exception(
                "event.handler_failed", event_id=str(event.id), type=event.type, error=str(exc)
            )
            channel.basic_nack(method.delivery_tag, requeue=True)
        finally:
            request_id_ctx.reset(token)

    # --------------------------------------------------------------- sweeps --

    def _run_due_sweeps(self) -> None:
        now = time.monotonic()
        due = [s for s in self.sweeps if now - self._last_swept.get(s.name, 0.0) >= s.every_seconds]
        if not due:
            return
        for sweep in due:
            self._last_swept[sweep.name] = now

        # With N workers, a sweep should run once, not N times. The advisory
        # lock is session-level and released explicitly, so a worker that dies
        # mid-sweep frees it when its connection closes.
        if self.sweep_lock_key is not None:
            with self.db.sync_engine.connect() as conn:
                got = conn.execute(
                    text("SELECT pg_try_advisory_lock(:k)"), {"k": self.sweep_lock_key}
                ).scalar_one()
                if not got:
                    return
                try:
                    self._run_sweeps(due)
                finally:
                    conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": self.sweep_lock_key})
                    conn.commit()
        else:
            self._run_sweeps(due)

    def _run_sweeps(self, due: list[Sweep]) -> None:
        for sweep in due:
            try:
                result = sweep.fn()
                if result:
                    log.info("sweep.done", sweep=sweep.name, result=result)
            except Exception as exc:
                log.exception("sweep.failed", sweep=sweep.name, error=str(exc))
