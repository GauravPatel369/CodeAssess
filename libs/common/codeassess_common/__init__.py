"""Shared building blocks for CodeAssess microservices.

What lives here is deliberately *infrastructure*, not business logic: settings,
logging, the error envelope, token verification, database plumbing, the event
envelope with its outbox/inbox tables, the RabbitMQ client, the background
worker loop and the internal HTTP client.

The rule that keeps this honest: nothing in this package knows what a
submission, a question or a room is. If a change here needs domain knowledge,
it belongs in a service instead. A shared library that grows business rules
quietly re-couples the services it was meant to separate.
"""

__version__ = "0.2.0"
