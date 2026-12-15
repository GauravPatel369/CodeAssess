"""Question service: the question bank and the answer key.

Owns ``questions`` and ``test_cases``. The public API strips the answer key on
every path (``to_detail``). The full question, hidden cases included, is served
only on an internal route that the gateway never exposes.
"""
