"""Room service: live interview rooms.

Owns ``interview_rooms``, ``room_participants`` and ``room_events``, and the
WebSocket endpoint. Concurrency control is still the UNIQUE(room_id, version)
constraint on the operation log. "Run" now calls the execution service instead
of a local sandbox, so this service needs no Docker access.

Live fan-out is in-process (realtime/hub.py): everyone in one room must be
connected to the same instance. The gateway guarantees that by hashing the
WebSocket path, so each room sticks to one replica. Correctness never depends
on fan-out: the log in Postgres is the truth, and a client that misses a frame
reconnects and gets a snapshot.
"""
