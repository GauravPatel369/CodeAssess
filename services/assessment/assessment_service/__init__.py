"""Assessment service: timed, proctored tests.

Owns ``test_sessions``, ``session_items`` and ``violations``. The server still
owns the clock. What is new: the question set is SNAPSHOTTED into the session
at start (answer key already stripped), so a test in progress never depends on
the question service, and scores arrive as ``submission.graded`` events
instead of being read from a submissions table this service cannot see.
"""
