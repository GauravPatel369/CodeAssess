"""RabbitMQ client used by service workers.

Synchronous (pika's BlockingConnection) because the workers are synchronous
loops, the same reasoning as the sync database engine in docs/adr/0003.

Topology:

    codeassess.events   topic exchange, durable. Routing key = event type.
    <service>.events    one durable quorum queue per consuming service,
                        bound to the event types that service handles.
    codeassess.dead     topic exchange for messages that keep failing.
    <service>.events.dead
                        where a message lands after ``event_max_deliveries``
                        failed attempts, for a human to look at.

Quorum queues track the delivery count themselves, so a poison message is
dead-lettered after N attempts instead of cycling forever. That is the same
idea as the submission ``attempt`` column, applied to the bus.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any

import pika
from pika.adapters.blocking_connection import BlockingChannel
from pika.spec import Basic, BasicProperties

from codeassess_common.config import get_settings
from codeassess_common.logging import get_logger

log = get_logger(__name__)

DEAD_LETTER_EXCHANGE = "codeassess.dead"

MessageCallback = Callable[[BlockingChannel, Basic.Deliver, BasicProperties, bytes], None]


class Broker:
    def __init__(self, url: str | None = None, exchange: str | None = None) -> None:
        settings = get_settings()
        self.url = url or settings.rabbitmq_url
        self.exchange = exchange or settings.events_exchange
        self._connection: pika.BlockingConnection | None = None
        self._publish_channel: BlockingChannel | None = None
        self._consume_channel: BlockingChannel | None = None

    # ------------------------------------------------------------ lifecycle --

    def connect(self) -> None:
        params = pika.URLParameters(self.url)
        # AI reviews can hold a consumer callback for a minute; a short
        # heartbeat would let the broker drop the connection mid-handler.
        params.heartbeat = 600
        params.blocked_connection_timeout = 300
        self._connection = pika.BlockingConnection(params)

        channel = self._connection.channel()
        channel.exchange_declare(self.exchange, exchange_type="topic", durable=True)
        channel.exchange_declare(DEAD_LETTER_EXCHANGE, exchange_type="topic", durable=True)
        # Publisher confirms: basic_publish raises if the broker refuses the
        # message, so the outbox never marks an event the broker did not take.
        channel.confirm_delivery()
        self._publish_channel = channel
        log.info("broker.connected", exchange=self.exchange)

    def close(self) -> None:
        if self._connection is not None and self._connection.is_open:
            try:
                self._connection.close()
            except Exception as exc:  # already broken; nothing useful to do
                log.debug("broker.close_failed", error=str(exc))
        self._connection = None
        self._publish_channel = None
        self._consume_channel = None

    @property
    def is_open(self) -> bool:
        return self._connection is not None and self._connection.is_open

    # ------------------------------------------------------------- publish ---

    def publish(self, routing_key: str, body: dict[str, Any]) -> None:
        if self._publish_channel is None:
            raise RuntimeError("broker is not connected")
        self._publish_channel.basic_publish(
            exchange=self.exchange,
            routing_key=routing_key,
            body=json.dumps(body, default=str).encode(),
            properties=BasicProperties(
                content_type="application/json",
                delivery_mode=pika.DeliveryMode.Persistent,
                message_id=str(body.get("id", "")),
                type=routing_key,
            ),
        )

    # ------------------------------------------------------------- consume ---

    def subscribe(
        self,
        queue: str,
        routing_keys: Iterable[str],
        callback: MessageCallback,
        *,
        prefetch: int = 1,
    ) -> None:
        if self._connection is None:
            raise RuntimeError("broker is not connected")
        settings = get_settings()
        channel = self._connection.channel()

        dead_queue = f"{queue}.dead"
        channel.queue_declare(dead_queue, durable=True)
        channel.queue_bind(dead_queue, DEAD_LETTER_EXCHANGE, routing_key=dead_queue)

        channel.queue_declare(
            queue,
            durable=True,
            arguments={
                "x-queue-type": "quorum",
                "x-delivery-limit": settings.event_max_deliveries,
                "x-dead-letter-exchange": DEAD_LETTER_EXCHANGE,
                "x-dead-letter-routing-key": dead_queue,
            },
        )
        for key in routing_keys:
            channel.queue_bind(queue, self.exchange, routing_key=key)

        # Prefetch 1 by default: a worker holds one unacked message at a time,
        # so a slow handler cannot hoard work an idle peer could take.
        channel.basic_qos(prefetch_count=prefetch)
        channel.basic_consume(queue, on_message_callback=callback, auto_ack=False)
        self._consume_channel = channel
        log.info("broker.subscribed", queue=queue, routing_keys=list(routing_keys))

    def process(self, time_limit: float) -> None:
        """Deliver pending messages to callbacks for up to ``time_limit`` seconds."""
        if self._connection is None:
            raise RuntimeError("broker is not connected")
        self._connection.process_data_events(time_limit=time_limit)
